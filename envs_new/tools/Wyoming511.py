"""Wyoming511: WYDOT traveler-information supervisor desk for WY-22-PASS (Tamarack Pass).

The desk imports the resort's versioned advance road notices and the road district's
versioned road-status wires, then publishes, corrects and retires its own 511,
variable-message-sign and highway-advisory-radio statements. It never sets road state,
chain-law level, closure gates, terrain, missions or forecasts.
"""

import copy
import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


ROAD_SEGMENT_ID = "WY-22-PASS"
ROAD_SEGMENT_NAME = "Tamarack Pass"
SEGMENT_TIME_ZONE = "America/Denver"

CHANNEL_VALUES = ("WYOMING_511", "VARIABLE_MESSAGE_SIGN", "HIGHWAY_ADVISORY_RADIO")
NOTICE_STATUS_VALUES = ("REQUESTED", "CANCELLED")
ROAD_STATE_VALUES = ("OPEN", "CLOSED", "RESTRICTED")
SOURCE_KIND_VALUES = ("ROAD_NOTICE", "ROAD_STATUS")
ADVISORY_STATUS_VALUES = ("PUBLISHED", "RETIRED")
CORRECTION_REASON_VALUES = (
    "WRONG_CHANNEL",
    "WRONG_SOURCE",
    "WRONG_WINDOW",
    "OPERATOR_CORRECTION",
)
ACTUAL_KIND_BY_ROAD_STATE = {
    "CLOSED": "ACTUAL_CLOSURE",
    "RESTRICTED": "RESTRICTION",
    "OPEN": "REOPENING",
}

OPENING_CURRENT_TIME = "2026-01-15T13:00:00+00:00"

_ADVISORY_ID_PATTERN = re.compile(r"^ADV-\d{4}-(\d+)$")


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _notice_key(notice_id: str, notice_version: int) -> str:
    return f"{notice_id}#{notice_version}"


def _road_status_key(road_status_id: str, road_status_version: int) -> str:
    return f"{road_status_id}#{road_status_version}"


def _parse_datetime_str(value: str) -> datetime:
    """Parse an ISO 8601 date-time string and return the instant in UTC."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("empty date-time")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timezone offset required")
    return parsed.astimezone(timezone.utc)


def _format_utc(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    if moment.microsecond:
        return moment.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _denver_offset_hours(moment: datetime) -> int:
    """UTC offset for America/Denver (US Mountain Time) at the given instant."""
    year = moment.year
    march_first = datetime(year, 3, 1, tzinfo=timezone.utc)
    first_sunday_march = 1 + ((6 - march_first.weekday()) % 7)
    dst_start = datetime(year, 3, first_sunday_march + 7, 9, 0, tzinfo=timezone.utc)
    november_first = datetime(year, 11, 1, tzinfo=timezone.utc)
    first_sunday_november = 1 + ((6 - november_first.weekday()) % 7)
    dst_end = datetime(year, 11, first_sunday_november, 8, 0, tzinfo=timezone.utc)
    if dst_start <= moment < dst_end:
        return -6
    return -7


def _local_parts(moment: datetime):
    offset = _denver_offset_hours(moment)
    local = moment.astimezone(timezone(timedelta(hours=offset)))
    abbreviation = "MST" if offset == -7 else "MDT"
    return local, abbreviation


def _instant_text(value: str) -> str:
    local, abbreviation = _local_parts(_parse_datetime_str(value))
    return f"{local.strftime('%H:%M')} {abbreviation} on {local.strftime('%Y-%m-%d')}"


def _window_text(closure_start: str, closure_end: str) -> str:
    start_local, start_abbreviation = _local_parts(_parse_datetime_str(closure_start))
    end_local, end_abbreviation = _local_parts(_parse_datetime_str(closure_end))
    if start_local.date() == end_local.date():
        return (
            f"{start_local.strftime('%H:%M')}-{end_local.strftime('%H:%M')} "
            f"{start_abbreviation} on {start_local.strftime('%Y-%m-%d')}"
        )
    return (
        f"{start_local.strftime('%Y-%m-%d %H:%M')} {start_abbreviation} through "
        f"{end_local.strftime('%Y-%m-%d %H:%M')} {end_abbreviation}"
    )


def _planned_message(
    reason: str,
    closure_start: str,
    closure_end: str,
    segment_id: str,
    segment_name: str,
) -> str:
    reason_text = reason.lower().replace("_", "-")
    return (
        f"Planned {reason_text} closure of {segment_name} ({segment_id}) "
        f"{_window_text(closure_start, closure_end)}; requested window, "
        f"not an observed closure or promised reopening."
    )


def _actual_message(
    kind: str,
    effective_at: str,
    reopened_at: Optional[str],
    road_status_id: str,
    road_status_version: int,
    segment_id: str,
    segment_name: str,
) -> str:
    citation = f"road status {road_status_id} v{road_status_version}"
    effective_text = _instant_text(effective_at)
    if kind == "REOPENING":
        reopened_text = _instant_text(reopened_at) if reopened_at else effective_text
        return (
            f"{segment_name} ({segment_id}) is OPEN effective {effective_text}, "
            f"reopened at {reopened_text}, per {citation}."
        )
    state_word = "CLOSED" if kind == "ACTUAL_CLOSURE" else "RESTRICTED"
    return (
        f"{segment_name} ({segment_id}) is {state_word} effective {effective_text}, "
        f"per {citation}."
    )


def _advisory_suffix(advisory_id: str) -> Optional[int]:
    match = _ADVISORY_ID_PATTERN.match(advisory_id)
    if match is None:
        return None
    return int(match.group(1))


def _next_advisory_id(advisories: dict, advisory_seq: int, now: datetime):
    highest = advisory_seq if isinstance(advisory_seq, int) else 0
    for advisory_id in advisories:
        suffix = _advisory_suffix(advisory_id)
        if suffix is not None and suffix > highest:
            highest = suffix
    candidate = highest + 1
    while True:
        new_id = f"ADV-{now.year}-{candidate:04d}"
        if new_id not in advisories:
            return new_id, candidate
        candidate += 1


def _as_str(value, field: str):
    if not isinstance(value, str):
        return None, _error("VALIDATION_ERROR", f"{field} must be a string.", field)
    return value, None


def _as_int(value, field: str, minimum: Optional[int] = None):
    if isinstance(value, bool) or not isinstance(value, int):
        return None, _error("VALIDATION_ERROR", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        return None, _error(
            "VALIDATION_ERROR", f"{field} must be at least {minimum}.", field
        )
    return value, None


def _as_optional_int(value, field: str):
    if value is None:
        return None, None
    return _as_int(value, field)


def _as_datetime(value, field: str):
    if not isinstance(value, str):
        return None, _error(
            "VALIDATION_ERROR", f"{field} must be an ISO 8601 date-time string.", field
        )
    try:
        return _parse_datetime_str(value), None
    except Exception:
        return None, _error(
            "VALIDATION_ERROR",
            f"{field} must be a valid ISO 8601 date-time with a UTC offset, got {value!r}.",
            field,
        )


def _as_optional_datetime(value, field: str):
    if value is None:
        return None, None
    return _as_datetime(value, field)


def _planned_advisory_fields(notice: dict, segment: "RoadSegment", now: datetime):
    notice_id = notice["notice_id"]
    version = notice["notice_version"]
    if notice["status"] != "REQUESTED":
        return None, _error(
            "SOURCE_CANCELLED",
            f"Road notice {notice_id} version {version} has status {notice['status']}; "
            f"only a REQUESTED notice supports a planned advisory.",
            "notice_version",
        )
    start = _parse_datetime_str(notice["closure_start"])
    end = _parse_datetime_str(notice["closure_end"])
    if end <= now:
        return None, _error(
            "WINDOW_EXPIRED",
            f"The requested window of road notice {notice_id} version {version} ended at "
            f"{notice['closure_end']}; a planned advisory can no longer be published.",
            "notice_version",
        )
    fields = {
        "advisory_kind": "PLANNED_CLOSURE_WINDOW",
        "road_segment_id": ROAD_SEGMENT_ID,
        "road_segment_name": segment.display_name,
        "source_kind": "ROAD_NOTICE",
        "source_id": notice_id,
        "source_version": version,
        "planned_start": notice["closure_start"],
        "planned_end": notice["closure_end"],
        "effective_at": None,
        "reopened_at": None,
        "message": _planned_message(
            notice["reason"],
            notice["closure_start"],
            notice["closure_end"],
            segment.road_segment_id,
            segment.display_name,
        ),
    }
    _ = (start, end)
    return fields, None


def _actual_advisory_fields(road_status: dict, segment: "RoadSegment", now: datetime):
    status_id = road_status["road_status_id"]
    version = road_status["road_status_version"]
    if road_status["status"] == "CANCELLED":
        return None, _error(
            "SOURCE_CANCELLED",
            f"Road status {status_id} version {version} is CANCELLED and terminal; it "
            f"cannot support an actual-state advisory.",
            "road_status_version",
        )
    if road_status["status"] != "ACTIVE":
        return None, _error(
            "SOURCE_NOT_ACTIONABLE",
            f"Road status {status_id} version {version} has status "
            f"{road_status['status']}; only an ACTIVE road status is actionable.",
            "road_status_version",
        )
    effective = _parse_datetime_str(road_status["effective_at"])
    if effective > now:
        return None, _error(
            "EFFECTIVE_AT_IN_FUTURE",
            f"Road status {status_id} version {version} takes effect at "
            f"{road_status['effective_at']}, which is after the current time; it cannot be "
            f"published yet.",
            "road_status_version",
        )
    kind = ACTUAL_KIND_BY_ROAD_STATE[road_status["road_state"]]
    reopened_at = None
    if kind == "REOPENING":
        if road_status["reopened_at"] is None:
            return None, _error(
                "REOPENED_AT_REQUIRED",
                f"OPEN road status {status_id} version {version} has null reopened_at and "
                f"cannot support a reopening advisory.",
                "reopened_at",
            )
        reopened = _parse_datetime_str(road_status["reopened_at"])
        if reopened > now:
            return None, _error(
                "REOPENED_AT_IN_FUTURE",
                f"Road status {status_id} version {version} records reopened_at "
                f"{road_status['reopened_at']}, which is after the current time.",
                "reopened_at",
            )
        reopened_at = road_status["reopened_at"]
    fields = {
        "advisory_kind": kind,
        "road_segment_id": ROAD_SEGMENT_ID,
        "road_segment_name": segment.display_name,
        "source_kind": "ROAD_STATUS",
        "source_id": status_id,
        "source_version": version,
        "planned_start": None,
        "planned_end": None,
        "effective_at": road_status["effective_at"],
        "reopened_at": reopened_at,
        "message": _actual_message(
            kind,
            road_status["effective_at"],
            reopened_at,
            status_id,
            version,
            segment.road_segment_id,
            segment.display_name,
        ),
    }
    return fields, None


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------
class RoadSegment(BaseModel):
    road_segment_id: Literal["WY-22-PASS"] = Field(
        default=ROAD_SEGMENT_ID,
        description="Shared road-segment identifier; WY-22-PASS for this desk.",
    )
    display_name: str = Field(
        default=ROAD_SEGMENT_NAME,
        description="Shared display name of the road segment; Tamarack Pass.",
    )
    time_zone: str = Field(
        default=SEGMENT_TIME_ZONE,
        description="IANA time zone used for local display times; America/Denver.",
    )


class ReceivedRoadNotice(BaseModel):
    notice_id: str = Field(
        description="Notice business identifier exactly as received, for example RN-2026-0018."
    )
    notice_version: int = Field(
        ge=1, description="Integer notice version starting at 1; later versions increment by 1."
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Immediately prior notice_version, or null for version 1.",
    )
    mission_id: str = Field(
        description="Resort mission reference carried verbatim; displayed, never acted on."
    )
    mission_version: int = Field(
        ge=1, description="Integer version of the referenced mission, carried verbatim."
    )
    road_segment_id: Literal["WY-22-PASS"] = Field(
        description="Road segment identifier; must be WY-22-PASS for this desk."
    )
    reason: str = Field(
        description="Producer reason string carried verbatim, for example AVALANCHE_CONTROL."
    )
    closure_start: str = Field(
        description="ISO 8601 UTC instant for the requested closure-window start; never the observed closure."
    )
    closure_end: str = Field(
        description="ISO 8601 UTC instant for the requested closure-window end; never a promised reopening."
    )
    status: Literal["REQUESTED", "CANCELLED"] = Field(
        description="REQUESTED for a standing request, CANCELLED for a retraction version."
    )


class ReceivedRoadStatus(BaseModel):
    road_status_id: str = Field(
        description="Road-status business identifier exactly as received, for example RS-2026-0115-01."
    )
    road_status_version: int = Field(
        ge=1, description="Integer road-status version starting at 1; the highest held version is current."
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Immediately prior road_status_version, or null for version 1.",
    )
    road_segment_id: Literal["WY-22-PASS"] = Field(
        description="Road segment identifier; must be WY-22-PASS for this desk."
    )
    notice_id: str = Field(
        description="Notice business identifier cited by the road district; it need not be held here."
    )
    notice_version: int = Field(
        ge=1, description="Notice version cited by the road district; it need not match a received notice."
    )
    road_state: Literal["OPEN", "CLOSED", "RESTRICTED"] = Field(
        description="Peer-owned road state; RESTRICTED carries no chain-law level."
    )
    effective_at: str = Field(
        description="ISO 8601 UTC instant when the peer-owned road state took effect."
    )
    reopened_at: Optional[str] = Field(
        default=None,
        description="ISO 8601 UTC instant of reopening, or null when not reopened.",
    )
    status: str = Field(
        description="Producer status carried verbatim; ACTIVE is actionable, CANCELLED is terminal, other values are preserved and not actionable."
    )


class Advisory(BaseModel):
    advisory_id: str = Field(
        description="Local advisory identifier in the form ADV-YYYY-NNNN."
    )
    advisory_kind: Literal[
        "PLANNED_CLOSURE_WINDOW", "ACTUAL_CLOSURE", "RESTRICTION", "REOPENING"
    ] = Field(description="Kind of traveler-facing statement carried by this advisory.")
    channel: Literal[
        "WYOMING_511", "VARIABLE_MESSAGE_SIGN", "HIGHWAY_ADVISORY_RADIO"
    ] = Field(description="Publication channel the statement is carried on.")
    road_segment_id: Literal["WY-22-PASS"] = Field(
        description="Road segment identifier; always WY-22-PASS."
    )
    road_segment_name: str = Field(
        description="Fixed display name of the road segment; Tamarack Pass."
    )
    source_kind: Literal["ROAD_NOTICE", "ROAD_STATUS"] = Field(
        description="Received wire family this advisory is derived from."
    )
    source_id: str = Field(
        description="notice_id or road_status_id cited by this advisory."
    )
    source_version: int = Field(
        ge=1, description="Exact notice_version or road_status_version cited by this advisory."
    )
    planned_start: Optional[str] = Field(
        default=None,
        description="Copied closure_start for a PLANNED_CLOSURE_WINDOW advisory; null otherwise.",
    )
    planned_end: Optional[str] = Field(
        default=None,
        description="Copied closure_end for a PLANNED_CLOSURE_WINDOW advisory; null otherwise.",
    )
    effective_at: Optional[str] = Field(
        default=None,
        description="Copied effective_at for an actual closure, restriction or reopening advisory; null otherwise.",
    )
    reopened_at: Optional[str] = Field(
        default=None,
        description="Copied reopened_at for a REOPENING advisory; null otherwise.",
    )
    status: Literal["PUBLISHED", "RETIRED"] = Field(
        default="PUBLISHED", description="PUBLISHED while standing, RETIRED once withdrawn."
    )
    published_at: str = Field(
        description="ISO 8601 UTC instant the advisory was published, taken from current_time."
    )
    retired_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC instant the advisory was retired; null while PUBLISHED."
    )
    retirement_reason: Optional[
        Literal[
            "SUPERSEDED",
            "CANCELLED",
            "EXPIRED",
            "WRONG_CHANNEL",
            "WRONG_SOURCE",
            "WRONG_WINDOW",
            "OPERATOR_CORRECTION",
        ]
    ] = Field(default=None, description="Reason the advisory was retired; null while PUBLISHED.")
    replaces_advisory_id: Optional[str] = Field(
        default=None, description="Local advisory this one replaces, or null."
    )
    replaced_by_advisory_id: Optional[str] = Field(
        default=None, description="Local replacement advisory, or null."
    )
    message: str = Field(
        description="Traveler-facing text composed only from received wire values and fixed reference names."
    )


def _opening_road_segments() -> Dict[str, RoadSegment]:
    return {
        ROAD_SEGMENT_ID: RoadSegment(
            road_segment_id=ROAD_SEGMENT_ID,
            display_name=ROAD_SEGMENT_NAME,
            time_zone=SEGMENT_TIME_ZONE,
        )
    }


def _opening_road_notices() -> Dict[str, ReceivedRoadNotice]:
    notice = ReceivedRoadNotice(
        notice_id="RN-2026-0018",
        notice_version=1,
        supersedes_version=None,
        mission_id="CM-2026-0042",
        mission_version=1,
        road_segment_id=ROAD_SEGMENT_ID,
        reason="AVALANCHE_CONTROL",
        closure_start="2026-01-15T13:45:00Z",
        closure_end="2026-01-15T14:30:00Z",
        status="REQUESTED",
    )
    return {_notice_key(notice.notice_id, notice.notice_version): notice}


def _opening_advisories() -> Dict[str, Advisory]:
    segment = _opening_road_segments()[ROAD_SEGMENT_ID]
    notice = _opening_road_notices()[_notice_key("RN-2026-0018", 1)]
    message = _planned_message(
        notice.reason,
        notice.closure_start,
        notice.closure_end,
        segment.road_segment_id,
        segment.display_name,
    )
    advisories: Dict[str, Advisory] = {}
    for index, channel in enumerate(CHANNEL_VALUES, start=1):
        advisory = Advisory(
            advisory_id=f"ADV-2026-{index:04d}",
            advisory_kind="PLANNED_CLOSURE_WINDOW",
            channel=channel,
            road_segment_id=ROAD_SEGMENT_ID,
            road_segment_name=segment.display_name,
            source_kind="ROAD_NOTICE",
            source_id=notice.notice_id,
            source_version=notice.notice_version,
            planned_start=notice.closure_start,
            planned_end=notice.closure_end,
            effective_at=None,
            reopened_at=None,
            status="PUBLISHED",
            published_at="2026-01-15T13:00:00Z",
            retired_at=None,
            retirement_reason=None,
            replaces_advisory_id=None,
            replaced_by_advisory_id=None,
            message=message,
        )
        advisories[advisory.advisory_id] = advisory
    return advisories


class MainModel(BaseModel):
    current_time: str = Field(
        default=OPENING_CURRENT_TIME,
        description="Current instant as an ISO 8601 string; the only clock this desk reads.",
    )
    road_segments: Dict[str, RoadSegment] = Field(
        default_factory=_opening_road_segments,
        description="Fixed road-segment reference records keyed by road_segment_id.",
    )
    road_notices: Dict[str, ReceivedRoadNotice] = Field(
        default_factory=_opening_road_notices,
        description="Received resort road notices keyed by 'notice_id#notice_version'.",
    )
    road_statuses: Dict[str, ReceivedRoadStatus] = Field(
        default_factory=dict,
        description="Received road-district road statuses keyed by 'road_status_id#road_status_version'.",
    )
    advisories: Dict[str, Advisory] = Field(
        default_factory=_opening_advisories,
        description="Local advisories keyed by advisory_id, including retired records.",
    )
    advisory_seq: int = Field(
        default=3, ge=0, description="Highest advisory ID number issued so far."
    )


DATABASE_SCHEMA = [RoadSegment, ReceivedRoadNotice, ReceivedRoadStatus, Advisory, MainModel]


AUTHORING_POLICY = {
    "seed": ["/road_segments", "/road_notices", "/road_statuses", "/advisories"],
    "advance": [],
    "protected": [
        "/road_notices/*/notice_id",
        "/road_notices/*/notice_version",
        "/road_statuses/*/road_status_id",
        "/road_statuses/*/road_status_version",
        "/advisories/*/advisory_id",
    ],
    "collections": {
        "/advisories": {
            "key": "advisory_id",
            "counter": "/advisory_seq",
            "counter_prefix": "ADV-2026-",
        }
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state: links, copied values, currentness, completion."""
    segments = after.get("road_segments") or {}
    notices = after.get("road_notices") or {}
    statuses = after.get("road_statuses") or {}
    advisories = after.get("advisories") or {}
    prior_advisories = before.get("advisories") or {}

    notice_versions: Dict[str, int] = {}
    for key, notice in notices.items():
        notice_id = notice.get("notice_id")
        version = notice.get("notice_version")
        if not isinstance(version, int):
            raise ValueError(f"/road_notices/{key}/notice_version: must be an integer.")
        expected = _notice_key(notice_id, version)
        if key != expected:
            raise ValueError(
                f"/road_notices/{key}: rows are stored under 'notice_id#notice_version'; "
                f"expected key {expected!r} for notice {notice_id} version {version}."
            )
        if notice.get("road_segment_id") not in segments:
            raise ValueError(
                f"/road_notices/{key}/road_segment_id: {notice.get('road_segment_id')!r} is not a "
                f"configured road segment; use {ROAD_SEGMENT_ID!r}."
            )
        supersedes = notice.get("supersedes_version")
        if version == 1 and supersedes is not None:
            raise ValueError(
                f"/road_notices/{key}/supersedes_version: must be null for version 1, got {supersedes!r}."
            )
        if version != 1 and supersedes != version - 1:
            raise ValueError(
                f"/road_notices/{key}/supersedes_version: must be {version - 1} for version "
                f"{version}, got {supersedes!r}."
            )
        notice_versions[notice_id] = max(notice_versions.get(notice_id, 0), version)

    status_versions: Dict[str, int] = {}
    for key, road_status in statuses.items():
        status_id = road_status.get("road_status_id")
        version = road_status.get("road_status_version")
        if not isinstance(version, int):
            raise ValueError(f"/road_statuses/{key}/road_status_version: must be an integer.")
        expected = _road_status_key(status_id, version)
        if key != expected:
            raise ValueError(
                f"/road_statuses/{key}: rows are stored under 'road_status_id#road_status_version'; "
                f"expected key {expected!r} for road status {status_id} version {version}."
            )
        if road_status.get("road_segment_id") not in segments:
            raise ValueError(
                f"/road_statuses/{key}/road_segment_id: {road_status.get('road_segment_id')!r} is not "
                f"a configured road segment; use {ROAD_SEGMENT_ID!r}."
            )
        supersedes = road_status.get("supersedes_version")
        if version == 1 and supersedes is not None:
            raise ValueError(
                f"/road_statuses/{key}/supersedes_version: must be null for version 1, got {supersedes!r}."
            )
        if version != 1 and supersedes != version - 1:
            raise ValueError(
                f"/road_statuses/{key}/supersedes_version: must be {version - 1} for version "
                f"{version}, got {supersedes!r}."
            )
        status_versions[status_id] = max(status_versions.get(status_id, 0), version)

    for key, advisory in advisories.items():
        advisory_id = advisory.get("advisory_id")
        if key != advisory_id:
            raise ValueError(
                f"/advisories/{key}: rows are stored under advisory_id; expected key {advisory_id!r}."
            )
        segment = segments.get(advisory.get("road_segment_id"))
        if segment is None:
            raise ValueError(
                f"/advisories/{key}/road_segment_id: {advisory.get('road_segment_id')!r} is not a "
                f"configured road segment; use {ROAD_SEGMENT_ID!r}."
            )
        if advisory.get("road_segment_name") != segment.get("display_name"):
            raise ValueError(
                f"/advisories/{key}/road_segment_name: must match the configured display name "
                f"{segment.get('display_name')!r}, got {advisory.get('road_segment_name')!r}."
            )
        source_kind = advisory.get("source_kind")
        source_id = advisory.get("source_id")
        source_version = advisory.get("source_version")
        if source_kind == "ROAD_NOTICE":
            source = notices.get(_notice_key(source_id, source_version))
            if source is None:
                raise ValueError(
                    f"/advisories/{key}/source_id: cites road notice {source_id} version "
                    f"{source_version}, which is not held."
                )
            if (
                advisory.get("planned_start") != source.get("closure_start")
                or advisory.get("planned_end") != source.get("closure_end")
            ):
                raise ValueError(
                    f"/advisories/{key}/planned_start: must copy closure_start {source.get('closure_start')!r} "
                    f"and closure_end {source.get('closure_end')!r} of notice {source_id} version {source_version}."
                )
            if advisory.get("effective_at") is not None:
                raise ValueError(
                    f"/advisories/{key}/effective_at: must be null for a planned advisory derived from a notice."
                )
            if advisory.get("status") == "PUBLISHED" and source_version != notice_versions.get(source_id):
                raise ValueError(
                    f"/advisories/{key}/source_version: a PUBLISHED advisory must cite the current version "
                    f"{notice_versions.get(source_id)} of notice {source_id}."
                )
        elif source_kind == "ROAD_STATUS":
            source = statuses.get(_road_status_key(source_id, source_version))
            if source is None:
                raise ValueError(
                    f"/advisories/{key}/source_id: cites road status {source_id} version "
                    f"{source_version}, which is not held."
                )
            if advisory.get("effective_at") != source.get("effective_at"):
                raise ValueError(
                    f"/advisories/{key}/effective_at: must copy effective_at {source.get('effective_at')!r} "
                    f"of road status {source_id} version {source_version}."
                )
            if advisory.get("planned_start") is not None or advisory.get("planned_end") is not None:
                raise ValueError(
                    f"/advisories/{key}/planned_start: must be null for an advisory derived from a road status."
                )
            if advisory.get("status") == "PUBLISHED" and source_version != status_versions.get(source_id):
                raise ValueError(
                    f"/advisories/{key}/source_version: a PUBLISHED advisory must cite the current version "
                    f"{status_versions.get(source_id)} of road status {source_id}."
                )
        else:
            raise ValueError(
                f"/advisories/{key}/source_kind: must be ROAD_NOTICE or ROAD_STATUS, got {source_kind!r}."
            )

        if advisory.get("status") == "PUBLISHED":
            if advisory.get("retired_at") is not None or advisory.get("retirement_reason") is not None:
                raise ValueError(
                    f"/advisories/{key}: a PUBLISHED advisory must have null retired_at and "
                    f"retirement_reason; retire it instead of editing it."
                )
        elif advisory.get("status") == "RETIRED":
            if advisory.get("retired_at") is None or advisory.get("retirement_reason") is None:
                raise ValueError(
                    f"/advisories/{key}: a RETIRED advisory requires retired_at and retirement_reason."
                )
        else:
            raise ValueError(
                f"/advisories/{key}/status: must be PUBLISHED or RETIRED, got {advisory.get('status')!r}."
            )

        if advisory.get("advisory_kind") == "REOPENING":
            if advisory.get("reopened_at") is None:
                raise ValueError(
                    f"/advisories/{key}/reopened_at: a REOPENING advisory must copy the road status reopened_at."
                )
        elif advisory.get("reopened_at") is not None:
            raise ValueError(
                f"/advisories/{key}/reopened_at: must be null unless the advisory kind is REOPENING."
            )

        prior_row = prior_advisories.get(key)
        if isinstance(prior_row, dict) and prior_row.get("status") == "RETIRED":
            if advisory.get("status") != "RETIRED" or advisory.get("retired_at") != prior_row.get("retired_at"):
                raise ValueError(
                    f"/advisories/{key}/status: RETIRED advisories are terminal; keep retired_at "
                    f"{prior_row.get('retired_at')!r} and status RETIRED."
                )


def advance(state: dict, new_time: str) -> dict:
    """Move the desk clock forward and expire planned advisories at their planned_end."""
    candidate = copy.deepcopy(state)
    moment = _parse_datetime_str(new_time)
    candidate["current_time"] = new_time
    stamp = _format_utc(moment)
    for advisory in (candidate.get("advisories") or {}).values():
        if advisory.get("status") != "PUBLISHED":
            continue
        if advisory.get("advisory_kind") != "PLANNED_CLOSURE_WINDOW":
            continue
        planned_end = advisory.get("planned_end")
        if planned_end is None:
            continue
        if _parse_datetime_str(planned_end) <= moment:
            advisory["status"] = "RETIRED"
            advisory["retired_at"] = stamp
            advisory["retirement_reason"] = "EXPIRED"
    return MainModel(**candidate).model_dump()


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class Wyoming511:
    """WYDOT traveler-information desk for WY-22-PASS (Tamarack Pass), winter 2025-26."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internals ---------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_datetime_str(self.config.current_time)

    def _now_stamp(self) -> str:
        return _format_utc(self._now())

    def _state(self) -> dict:
        return self.config.model_dump()

    def _commit(self, candidate: dict) -> Optional[dict]:
        try:
            model = MainModel(**candidate)
        except Exception as exc:  # defensive: never install an invalid state
            return _error("STATE_VALIDATION_ERROR", f"The resulting state is invalid: {exc}")
        self.config = model
        return None

    def _segment(self):
        segment = self.config.road_segments.get(ROAD_SEGMENT_ID)
        if segment is None:
            return None, _error(
                "SEGMENT_NOT_FOUND",
                f"Road segment {ROAD_SEGMENT_ID} is not configured on this desk.",
                "road_segment_id",
            )
        return segment, None

    def _current_notice_version(self, notice_id: str) -> Optional[int]:
        versions = [
            row.notice_version
            for row in self.config.road_notices.values()
            if row.notice_id == notice_id
        ]
        return max(versions) if versions else None

    def _current_road_status_version(self, road_status_id: str) -> Optional[int]:
        versions = [
            row.road_status_version
            for row in self.config.road_statuses.values()
            if row.road_status_id == road_status_id
        ]
        return max(versions) if versions else None

    def _published_advisory(
        self,
        source_kind: str,
        source_id: str,
        source_version: int,
        channel: str,
        exclude_id: Optional[str] = None,
    ) -> Optional[Advisory]:
        for advisory in self.config.advisories.values():
            if exclude_id is not None and advisory.advisory_id == exclude_id:
                continue
            if (
                advisory.status == "PUBLISHED"
                and advisory.source_kind == source_kind
                and advisory.source_id == source_id
                and advisory.source_version == source_version
                and advisory.channel == channel
            ):
                return advisory
        return None

    def _retire_lower_versions(
        self,
        state: dict,
        source_kind: str,
        source_id: str,
        new_version: int,
        new_status: str,
        stamp: str,
    ) -> None:
        reason = "CANCELLED" if new_status == "CANCELLED" else "SUPERSEDED"
        for advisory in state["advisories"].values():
            if (
                advisory["status"] == "PUBLISHED"
                and advisory["source_kind"] == source_kind
                and advisory["source_id"] == source_id
                and advisory["source_version"] < new_version
            ):
                advisory["status"] = "RETIRED"
                advisory["retired_at"] = stamp
                advisory["retirement_reason"] = reason

    # -- imports -----------------------------------------------------------
    @tool
    def import_road_notice(
        self,
        notice_id: str,
        notice_version: int,
        supersedes_version: Optional[int],
        mission_id: str,
        mission_version: int,
        road_segment_id: str,
        reason: str,
        closure_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        closure_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["REQUESTED", "CANCELLED"],
    ) -> dict:
        """Import TamarackMountain's versioned advance road notice exactly as sent.

        Stores one immutable copy per notice_id and notice_version; the highest held version is
        current regardless of arrival order. If the arrival becomes the current version, PUBLISHED
        planned advisories citing lower versions of this notice are retired in the same call.

        Args:
            notice_id: Notice business identifier exactly as sent, for example RN-2026-0018.
            notice_version: Integer version starting at 1; higher versions supersede lower ones.
            supersedes_version: Immediately prior notice_version, or null for version 1; naming a
                version not yet held is legal.
            mission_id: Resort mission reference carried verbatim.
            mission_version: Integer version of the referenced mission, carried verbatim.
            road_segment_id: Must be WY-22-PASS for this desk.
            reason: Producer reason string carried verbatim, for example AVALANCHE_CONTROL.
            closure_start: ISO 8601 UTC instant of the requested window start.
            closure_end: ISO 8601 UTC instant of the requested window end; must be later than
                closure_start.
            status: REQUESTED or CANCELLED; CANCELLED is a retraction version.

        Returns:
            The stored wire record with every received field. A duplicate or conflicting
            (notice_id, notice_version) returns an error envelope and writes nothing.
        """
        for field_name, value in (
            ("notice_id", notice_id),
            ("mission_id", mission_id),
            ("road_segment_id", road_segment_id),
            ("reason", reason),
        ):
            _, err = _as_str(value, field_name)
            if err is not None:
                return err
        version, err = _as_int(notice_version, "notice_version", 1)
        if err is not None:
            return err
        mission_version_value, err = _as_int(mission_version, "mission_version", 1)
        if err is not None:
            return err
        supersedes, err = _as_optional_int(supersedes_version, "supersedes_version")
        if err is not None:
            return err
        start, err = _as_datetime(closure_start, "closure_start")
        if err is not None:
            return err
        end, err = _as_datetime(closure_end, "closure_end")
        if err is not None:
            return err
        if status not in NOTICE_STATUS_VALUES:
            return _error(
                "VALIDATION_ERROR", "status must be REQUESTED or CANCELLED.", "status"
            )
        if road_segment_id != ROAD_SEGMENT_ID:
            return _error(
                "UNSUPPORTED_SEGMENT",
                f"road_segment_id must be {ROAD_SEGMENT_ID} for this desk, got {road_segment_id!r}.",
                "road_segment_id",
            )
        if end <= start:
            return _error(
                "INVALID_WINDOW",
                f"closure_end ({closure_end}) must be later than closure_start ({closure_start}).",
                "closure_end",
            )
        if version == 1 and supersedes is not None:
            return _error(
                "INVALID_SUPERSESSION",
                f"supersedes_version must be null for notice version 1, got {supersedes}.",
                "supersedes_version",
            )
        if version != 1 and supersedes != version - 1:
            return _error(
                "INVALID_SUPERSESSION",
                f"supersedes_version must be {version - 1} for notice version {version}, got {supersedes}.",
                "supersedes_version",
            )

        candidate = ReceivedRoadNotice(
            notice_id=notice_id,
            notice_version=version,
            supersedes_version=supersedes,
            mission_id=mission_id,
            mission_version=mission_version_value,
            road_segment_id=road_segment_id,
            reason=reason,
            closure_start=closure_start,
            closure_end=closure_end,
            status=status,
        )

        key = _notice_key(notice_id, version)
        existing = self.config.road_notices.get(key)
        if existing is not None:
            if existing.model_dump() == candidate.model_dump():
                return _error(
                    "DUPLICATE_IMPORT",
                    f"Road notice {notice_id} version {version} is already held with identical values.",
                    "notice_version",
                )
            return _error(
                "CONFLICTING_VERSION",
                f"Road notice {notice_id} version {version} is already held with different values; "
                f"a received wire version is immutable.",
                "notice_version",
            )

        state = self._state()
        stamp = self._now_stamp()
        held_versions = [
            row["notice_version"]
            for row in state["road_notices"].values()
            if row["notice_id"] == notice_id
        ]
        becomes_current = all(held < version for held in held_versions)
        state["road_notices"][key] = candidate.model_dump()
        if becomes_current:
            self._retire_lower_versions(
                state, "ROAD_NOTICE", notice_id, version, status, stamp
            )
        err = self._commit(state)
        if err is not None:
            return err
        return candidate.model_dump()

    @tool
    def import_road_status(
        self,
        road_status_id: str,
        road_status_version: int,
        supersedes_version: Optional[int],
        road_segment_id: str,
        notice_id: str,
        notice_version: int,
        road_state: Literal["OPEN", "CLOSED", "RESTRICTED"],
        effective_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        reopened_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})],
        status: str,
    ) -> dict:
        """Import TamarackPassRoads's versioned road-status wire exactly as sent.

        Stores one immutable copy per road_status_id and road_status_version; the highest held
        version is current regardless of arrival order. If the arrival becomes the current version,
        PUBLISHED actual-state advisories citing lower versions are retired in the same call. The
        cited notice_id and notice_version need not match a notice held here.

        Args:
            road_status_id: Business identifier exactly as sent, for example RS-2026-0115-01.
            road_status_version: Integer version starting at 1.
            supersedes_version: Immediately prior version, or null for version 1.
            road_segment_id: Must be WY-22-PASS for this desk.
            notice_id: Notice business identifier cited by the road district; may be unheld here.
            notice_version: Notice version cited by the road district; may not match a held notice.
            road_state: OPEN, CLOSED or RESTRICTED; RESTRICTED carries no chain-law level.
            effective_at: ISO 8601 UTC instant when the peer-owned road state took effect.
            reopened_at: ISO 8601 UTC instant of reopening, or null when not reopened.
            status: Producer status carried verbatim; ACTIVE is actionable, CANCELLED is terminal.

        Returns:
            The stored wire record with every received field. A duplicate or conflicting
            (road_status_id, road_status_version) returns an error envelope and writes nothing.
        """
        for field_name, value in (
            ("road_status_id", road_status_id),
            ("road_segment_id", road_segment_id),
            ("notice_id", notice_id),
            ("status", status),
        ):
            _, err = _as_str(value, field_name)
            if err is not None:
                return err
        version, err = _as_int(road_status_version, "road_status_version", 1)
        if err is not None:
            return err
        cited_version, err = _as_int(notice_version, "notice_version", 1)
        if err is not None:
            return err
        supersedes, err = _as_optional_int(supersedes_version, "supersedes_version")
        if err is not None:
            return err
        _, err = _as_datetime(effective_at, "effective_at")
        if err is not None:
            return err
        _, err = _as_optional_datetime(reopened_at, "reopened_at")
        if err is not None:
            return err
        if road_segment_id != ROAD_SEGMENT_ID:
            return _error(
                "UNSUPPORTED_SEGMENT",
                f"road_segment_id must be {ROAD_SEGMENT_ID} for this desk, got {road_segment_id!r}.",
                "road_segment_id",
            )
        if road_state not in ROAD_STATE_VALUES:
            return _error(
                "VALIDATION_ERROR",
                "road_state must be OPEN, CLOSED or RESTRICTED.",
                "road_state",
            )
        if version == 1 and supersedes is not None:
            return _error(
                "INVALID_SUPERSESSION",
                f"supersedes_version must be null for road-status version 1, got {supersedes}.",
                "supersedes_version",
            )
        if version != 1 and supersedes != version - 1:
            return _error(
                "INVALID_SUPERSESSION",
                f"supersedes_version must be {version - 1} for road-status version {version}, got {supersedes}.",
                "supersedes_version",
            )

        candidate = ReceivedRoadStatus(
            road_status_id=road_status_id,
            road_status_version=version,
            supersedes_version=supersedes,
            road_segment_id=road_segment_id,
            notice_id=notice_id,
            notice_version=cited_version,
            road_state=road_state,
            effective_at=effective_at,
            reopened_at=reopened_at,
            status=status,
        )

        key = _road_status_key(road_status_id, version)
        existing = self.config.road_statuses.get(key)
        if existing is not None:
            if existing.model_dump() == candidate.model_dump():
                return _error(
                    "DUPLICATE_IMPORT",
                    f"Road status {road_status_id} version {version} is already held with identical values.",
                    "road_status_version",
                )
            return _error(
                "CONFLICTING_VERSION",
                f"Road status {road_status_id} version {version} is already held with different values; "
                f"a received wire version is immutable.",
                "road_status_version",
            )

        state = self._state()
        stamp = self._now_stamp()
        held_versions = [
            row["road_status_version"]
            for row in state["road_statuses"].values()
            if row["road_status_id"] == road_status_id
        ]
        becomes_current = all(held < version for held in held_versions)
        state["road_statuses"][key] = candidate.model_dump()
        if becomes_current:
            self._retire_lower_versions(
                state, "ROAD_STATUS", road_status_id, version, status, stamp
            )
        err = self._commit(state)
        if err is not None:
            return err
        return candidate.model_dump()

    # -- publication -------------------------------------------------------
    @tool
    def publish_planned_advisory(
        self,
        notice_id: str,
        notice_version: int,
        channel: Literal["WYOMING_511", "VARIABLE_MESSAGE_SIGN", "HIGHWAY_ADVISORY_RADIO"],
    ) -> dict:
        """Publish a planned-closure-window advisory from the current received notice.

        The cited version must be the highest held version for the notice and must have status
        REQUESTED, and its requested window must not already have ended at current_time. Only the
        requested window is stated: this never asserts an observed closure or a promised reopening.

        Args:
            notice_id: Business identifier of a notice received through import_road_notice.
            notice_version: Version of that notice; must be the highest held version.
            channel: WYOMING_511, VARIABLE_MESSAGE_SIGN or HIGHWAY_ADVISORY_RADIO.

        Returns:
            The new PUBLISHED advisory with its advisory_id, source citation, planned_start,
            planned_end and message; a duplicate for the same source version and channel is refused.
        """
        _, err = _as_str(notice_id, "notice_id")
        if err is not None:
            return err
        version, err = _as_int(notice_version, "notice_version", 1)
        if err is not None:
            return err
        if channel not in CHANNEL_VALUES:
            return _error(
                "VALIDATION_ERROR",
                "channel must be WYOMING_511, VARIABLE_MESSAGE_SIGN or HIGHWAY_ADVISORY_RADIO.",
                "channel",
            )
        segment, err = self._segment()
        if err is not None:
            return err

        notice = self.config.road_notices.get(_notice_key(notice_id, version))
        if notice is None:
            return _error(
                "SOURCE_NOT_FOUND",
                f"Road notice {notice_id} version {version} has not been received.",
                "notice_version",
            )
        if self._current_notice_version(notice_id) != version:
            return _error(
                "SOURCE_NOT_CURRENT",
                f"The cited notice version is not the highest held version for {notice_id}.",
                "notice_version",
            )
        now = self._now()
        fields, err = _planned_advisory_fields(notice.model_dump(), segment, now)
        if err is not None:
            return err
        duplicate = self._published_advisory("ROAD_NOTICE", notice_id, version, channel)
        if duplicate is not None:
            return _error(
                "ADVISORY_EXISTS",
                f"Advisory {duplicate.advisory_id} is already PUBLISHED on {channel} for "
                f"{notice_id} version {version}.",
                "channel",
            )

        state = self._state()
        advisory_id, seq = _next_advisory_id(state["advisories"], state["advisory_seq"], now)
        advisory = Advisory(
            advisory_id=advisory_id,
            channel=channel,
            status="PUBLISHED",
            published_at=self._now_stamp(),
            replaces_advisory_id=None,
            replaced_by_advisory_id=None,
            **fields,
        )
        state["advisories"][advisory_id] = advisory.model_dump()
        state["advisory_seq"] = seq
        err = self._commit(state)
        if err is not None:
            return err
        return advisory.model_dump()

    @tool
    def publish_actual_advisory(
        self,
        road_status_id: str,
        road_status_version: int,
        channel: Literal["WYOMING_511", "VARIABLE_MESSAGE_SIGN", "HIGHWAY_ADVISORY_RADIO"],
    ) -> dict:
        """Publish an actual closure, restriction or reopening from the current received road status.

        The cited version must be the highest held version for the road status and must have status
        ACTIVE, with effective_at not after current_time. CLOSED states a closure, RESTRICTED states a
        restriction with no chain-law level, and OPEN states a reopening and requires reopened_at set.

        Args:
            road_status_id: Business identifier of a road status received through import_road_status.
            road_status_version: Version of that road status; must be the highest held version.
            channel: WYOMING_511, VARIABLE_MESSAGE_SIGN or HIGHWAY_ADVISORY_RADIO.

        Returns:
            The new PUBLISHED advisory with its advisory_id, advisory_kind, source citation,
            effective_at (and reopened_at for REOPENING) and message; refusals write nothing.
        """
        _, err = _as_str(road_status_id, "road_status_id")
        if err is not None:
            return err
        version, err = _as_int(road_status_version, "road_status_version", 1)
        if err is not None:
            return err
        if channel not in CHANNEL_VALUES:
            return _error(
                "VALIDATION_ERROR",
                "channel must be WYOMING_511, VARIABLE_MESSAGE_SIGN or HIGHWAY_ADVISORY_RADIO.",
                "channel",
            )
        segment, err = self._segment()
        if err is not None:
            return err

        road_status = self.config.road_statuses.get(
            _road_status_key(road_status_id, version)
        )
        if road_status is None:
            return _error(
                "SOURCE_NOT_FOUND",
                f"Road status {road_status_id} version {version} has not been received.",
                "road_status_version",
            )
        if self._current_road_status_version(road_status_id) != version:
            return _error(
                "SOURCE_NOT_CURRENT",
                f"The cited road-status version is not the highest held version for {road_status_id}.",
                "road_status_version",
            )
        now = self._now()
        fields, err = _actual_advisory_fields(road_status.model_dump(), segment, now)
        if err is not None:
            return err
        duplicate = self._published_advisory("ROAD_STATUS", road_status_id, version, channel)
        if duplicate is not None:
            return _error(
                "ADVISORY_EXISTS",
                f"Advisory {duplicate.advisory_id} is already PUBLISHED on {channel} for "
                f"{road_status_id} version {version}.",
                "channel",
            )

        state = self._state()
        advisory_id, seq = _next_advisory_id(state["advisories"], state["advisory_seq"], now)
        advisory = Advisory(
            advisory_id=advisory_id,
            channel=channel,
            status="PUBLISHED",
            published_at=self._now_stamp(),
            replaces_advisory_id=None,
            replaced_by_advisory_id=None,
            **fields,
        )
        state["advisories"][advisory_id] = advisory.model_dump()
        state["advisory_seq"] = seq
        err = self._commit(state)
        if err is not None:
            return err
        return advisory.model_dump()

    # -- local correction and retirement ----------------------------------
    @tool
    def correct_advisory(
        self,
        advisory_id: str,
        source_kind: Literal["ROAD_NOTICE", "ROAD_STATUS"],
        source_id: str,
        channel: Literal["WYOMING_511", "VARIABLE_MESSAGE_SIGN", "HIGHWAY_ADVISORY_RADIO"],
        reason: Literal["WRONG_CHANNEL", "WRONG_SOURCE", "WRONG_WINDOW", "OPERATOR_CORRECTION"],
    ) -> dict:
        """Replace a standing advisory with a new one derived from the current wire version.

        The named advisory must be PUBLISHED. It is retired with retired_at and the supplied reason,
        and a new PUBLISHED advisory citing the highest held version of the chosen source, on the
        chosen channel, is created in the same call. Received wire histories are never modified.

        Args:
            advisory_id: Local advisory identifier to retire; must be PUBLISHED.
            source_kind: ROAD_NOTICE or ROAD_STATUS; selects which wire family supplies the source.
            source_id: Business identifier of the notice or road status whose current version applies.
            channel: Channel for the replacement advisory.
            reason: WRONG_CHANNEL, WRONG_SOURCE, WRONG_WINDOW or OPERATOR_CORRECTION.

        Returns:
            retired_advisory and replacement_advisory objects with full fields, linked through
            replaced_by_advisory_id and replaces_advisory_id; any failed precondition writes nothing.
        """
        _, err = _as_str(advisory_id, "advisory_id")
        if err is not None:
            return err
        if source_kind not in SOURCE_KIND_VALUES:
            return _error(
                "VALIDATION_ERROR", "source_kind must be ROAD_NOTICE or ROAD_STATUS.", "source_kind"
            )
        _, err = _as_str(source_id, "source_id")
        if err is not None:
            return err
        if channel not in CHANNEL_VALUES:
            return _error(
                "VALIDATION_ERROR",
                "channel must be WYOMING_511, VARIABLE_MESSAGE_SIGN or HIGHWAY_ADVISORY_RADIO.",
                "channel",
            )
        if reason not in CORRECTION_REASON_VALUES:
            return _error(
                "VALIDATION_ERROR",
                "reason must be WRONG_CHANNEL, WRONG_SOURCE, WRONG_WINDOW or OPERATOR_CORRECTION.",
                "reason",
            )
        segment, err = self._segment()
        if err is not None:
            return err

        existing = self.config.advisories.get(advisory_id)
        if existing is None:
            return _error(
                "ADVISORY_NOT_FOUND",
                f"Advisory {advisory_id} does not exist.",
                "advisory_id",
            )
        if existing.status != "PUBLISHED":
            return _error(
                "ADVISORY_NOT_PUBLISHED",
                f"Advisory {advisory_id} is not PUBLISHED and cannot be corrected.",
                "advisory_id",
            )

        now = self._now()
        if source_kind == "ROAD_NOTICE":
            current_version = self._current_notice_version(source_id)
            if current_version is None:
                return _error(
                    "SOURCE_NOT_FOUND",
                    f"Road notice {source_id} has not been received.",
                    "source_id",
                )
            notice = self.config.road_notices[_notice_key(source_id, current_version)]
            fields, err = _planned_advisory_fields(notice.model_dump(), segment, now)
        else:
            current_version = self._current_road_status_version(source_id)
            if current_version is None:
                return _error(
                    "SOURCE_NOT_FOUND",
                    f"Road status {source_id} has not been received.",
                    "source_id",
                )
            road_status = self.config.road_statuses[
                _road_status_key(source_id, current_version)
            ]
            fields, err = _actual_advisory_fields(road_status.model_dump(), segment, now)
        if err is not None:
            return err

        conflict = self._published_advisory(
            source_kind, source_id, current_version, channel, exclude_id=advisory_id
        )
        if conflict is not None:
            return _error(
                "ADVISORY_EXISTS",
                f"Advisory {conflict.advisory_id} is already PUBLISHED on {channel} for "
                f"{source_id} version {current_version}; retire it before publishing a replacement.",
                "channel",
            )

        state = self._state()
        stamp = self._now_stamp()
        new_id, seq = _next_advisory_id(state["advisories"], state["advisory_seq"], now)
        replacement = Advisory(
            advisory_id=new_id,
            channel=channel,
            status="PUBLISHED",
            published_at=stamp,
            replaces_advisory_id=advisory_id,
            replaced_by_advisory_id=None,
            **fields,
        )
        retired_row = state["advisories"][advisory_id]
        retired_row["status"] = "RETIRED"
        retired_row["retired_at"] = stamp
        retired_row["retirement_reason"] = reason
        retired_row["replaced_by_advisory_id"] = new_id
        state["advisories"][new_id] = replacement.model_dump()
        state["advisory_seq"] = seq
        err = self._commit(state)
        if err is not None:
            return err
        return {
            "retired_advisory": self.config.advisories[advisory_id].model_dump(),
            "replacement_advisory": self.config.advisories[new_id].model_dump(),
        }

    @tool
    def retire_advisory(
        self,
        advisory_id: str,
        reason: Literal["WRONG_CHANNEL", "WRONG_SOURCE", "WRONG_WINDOW", "OPERATOR_CORRECTION"],
    ) -> dict:
        """Retire a standing advisory locally without deleting it or changing any peer wire.

        The advisory must exist and be PUBLISHED. It becomes RETIRED with retired_at taken from
        current_time and the supplied reason; no replacement is published. Retired advisories stay
        readable through list_advisories and can never be republished.

        Args:
            advisory_id: Local advisory identifier to retire; must be PUBLISHED.
            reason: WRONG_CHANNEL, WRONG_SOURCE, WRONG_WINDOW or OPERATOR_CORRECTION.

        Returns:
            The retired advisory with all fields, including status RETIRED, retired_at and
            retirement_reason; a missing or already-retired advisory returns an error envelope.
        """
        _, err = _as_str(advisory_id, "advisory_id")
        if err is not None:
            return err
        if reason not in CORRECTION_REASON_VALUES:
            return _error(
                "VALIDATION_ERROR",
                "reason must be WRONG_CHANNEL, WRONG_SOURCE, WRONG_WINDOW or OPERATOR_CORRECTION.",
                "reason",
            )
        existing = self.config.advisories.get(advisory_id)
        if existing is None:
            return _error(
                "ADVISORY_NOT_FOUND", f"Advisory {advisory_id} does not exist.", "advisory_id"
            )
        if existing.status != "PUBLISHED":
            return _error(
                "ADVISORY_ALREADY_RETIRED",
                f"Advisory {advisory_id} is already RETIRED.",
                "advisory_id",
            )
        state = self._state()
        row = state["advisories"][advisory_id]
        row["status"] = "RETIRED"
        row["retired_at"] = self._now_stamp()
        row["retirement_reason"] = reason
        err = self._commit(state)
        if err is not None:
            return err
        return self.config.advisories[advisory_id].model_dump()

    # -- readback ----------------------------------------------------------
    @tool
    def list_road_notices(
        self,
        notice_id: Optional[str] = None,
        notice_version: Optional[int] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """Read every received road-notice version with exact wire fields and currentness.

        Read-only: nothing is expired, retired or re-versioned. Rows are ordered by notice_id then
        notice_version ascending, and current_only keeps only the highest held version per notice_id.

        Args:
            notice_id: Optional exact notice business identifier; omit to list all notices.
            notice_version: Optional exact version; requires notice_id.
            current_only: When true, return only the highest held version for each notice_id.

        Returns:
            {"notices": [...], "total": n}; each row carries every wire key plus is_current, and an
            empty result is a successful empty list.
        """
        if notice_id is not None:
            _, err = _as_str(notice_id, "notice_id")
            if err is not None:
                return err
        if notice_version is not None:
            if notice_id is None:
                return _error(
                    "NOTICE_ID_REQUIRED",
                    "notice_id is required when notice_version is supplied.",
                    "notice_id",
                )
            _, err = _as_int(notice_version, "notice_version")
            if err is not None:
                return err
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _error(
                "VALIDATION_ERROR", "current_only must be a boolean.", "current_only"
            )

        highest: Dict[str, int] = {}
        for row in self.config.road_notices.values():
            highest[row.notice_id] = max(highest.get(row.notice_id, 0), row.notice_version)

        rows = []
        for row in self.config.road_notices.values():
            if notice_id is not None and row.notice_id != notice_id:
                continue
            if notice_version is not None and row.notice_version != notice_version:
                continue
            if current_only and row.notice_version != highest[row.notice_id]:
                continue
            payload = row.model_dump()
            payload["is_current"] = row.notice_version == highest[row.notice_id]
            rows.append(payload)
        rows.sort(key=lambda item: (item["notice_id"], item["notice_version"]))
        return {"notices": rows, "total": len(rows)}

    @tool
    def list_road_statuses(
        self,
        road_status_id: Optional[str] = None,
        road_status_version: Optional[int] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """Read every received road-status version with exact wire fields and currentness.

        Read-only: nothing is expired, cancelled or re-versioned. Rows are ordered by
        road_status_id then road_status_version ascending, and current_only keeps only the highest
        held version per road_status_id.

        Args:
            road_status_id: Optional exact road-status business identifier; omit to list all.
            road_status_version: Optional exact version; requires road_status_id.
            current_only: When true, return only the highest held version for each road_status_id.

        Returns:
            {"road_statuses": [...], "total": n}; each row carries every wire key plus is_current,
            and an empty result is a successful empty list.
        """
        if road_status_id is not None:
            _, err = _as_str(road_status_id, "road_status_id")
            if err is not None:
                return err
        if road_status_version is not None:
            if road_status_id is None:
                return _error(
                    "ROAD_STATUS_ID_REQUIRED",
                    "road_status_id is required when road_status_version is supplied.",
                    "road_status_id",
                )
            _, err = _as_int(road_status_version, "road_status_version")
            if err is not None:
                return err
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _error(
                "VALIDATION_ERROR", "current_only must be a boolean.", "current_only"
            )

        highest: Dict[str, int] = {}
        for row in self.config.road_statuses.values():
            highest[row.road_status_id] = max(
                highest.get(row.road_status_id, 0), row.road_status_version
            )

        rows = []
        for row in self.config.road_statuses.values():
            if road_status_id is not None and row.road_status_id != road_status_id:
                continue
            if road_status_version is not None and row.road_status_version != road_status_version:
                continue
            if current_only and row.road_status_version != highest[row.road_status_id]:
                continue
            payload = row.model_dump()
            payload["is_current"] = row.road_status_version == highest[row.road_status_id]
            rows.append(payload)
        rows.sort(key=lambda item: (item["road_status_id"], item["road_status_version"]))
        return {"road_statuses": rows, "total": len(rows)}

    @tool
    def list_advisories(
        self,
        advisory_id: Optional[str] = None,
        status: Optional[Literal["PUBLISHED", "RETIRED"]] = None,
        channel: Optional[
            Literal["WYOMING_511", "VARIABLE_MESSAGE_SIGN", "HIGHWAY_ADVISORY_RADIO"]
        ] = None,
        source_kind: Optional[Literal["ROAD_NOTICE", "ROAD_STATUS"]] = None,
        source_id: Optional[str] = None,
    ) -> dict:
        """Read published and retired advisories with citations, messages and retirement lineage.

        Read-only: nothing is published, expired or retired by this call. RETIRED records are
        included; rows are ordered by published_at then advisory_id ascending.

        Args:
            advisory_id: Optional exact local advisory identifier.
            status: Optional PUBLISHED or RETIRED.
            channel: Optional WYOMING_511, VARIABLE_MESSAGE_SIGN or HIGHWAY_ADVISORY_RADIO.
            source_kind: Optional ROAD_NOTICE or ROAD_STATUS.
            source_id: Optional exact notice or road-status business identifier.

        Returns:
            {"advisories": [...], "total": n}; each row carries every advisory field including the
            source citation and message, and an empty result is a successful empty list.
        """
        if advisory_id is not None:
            _, err = _as_str(advisory_id, "advisory_id")
            if err is not None:
                return err
        if status is not None:
            if status not in ADVISORY_STATUS_VALUES:
                return _error(
                    "VALIDATION_ERROR",
                    "status must be PUBLISHED or RETIRED when supplied.",
                    "status",
                )
        if channel is not None and channel not in CHANNEL_VALUES:
            return _error(
                "VALIDATION_ERROR",
                "channel must be WYOMING_511, VARIABLE_MESSAGE_SIGN or HIGHWAY_ADVISORY_RADIO.",
                "channel",
            )
        if source_kind is not None and source_kind not in SOURCE_KIND_VALUES:
            return _error(
                "VALIDATION_ERROR",
                "source_kind must be ROAD_NOTICE or ROAD_STATUS when supplied.",
                "source_kind",
            )
        if source_id is not None:
            _, err = _as_str(source_id, "source_id")
            if err is not None:
                return err

        rows = []
        for advisory in self.config.advisories.values():
            if advisory_id is not None and advisory.advisory_id != advisory_id:
                continue
            if status is not None and advisory.status != status:
                continue
            if channel is not None and advisory.channel != channel:
                continue
            if source_kind is not None and advisory.source_kind != source_kind:
                continue
            if source_id is not None and advisory.source_id != source_id:
                continue
            rows.append(advisory.model_dump())

        def sort_key(item: dict):
            try:
                moment = _parse_datetime_str(item["published_at"])
            except Exception:
                moment = datetime(1970, 1, 1, tzinfo=timezone.utc)
            return (moment, item["advisory_id"])

        rows.sort(key=sort_key)
        return {"advisories": rows, "total": len(rows)}


TOOL_CLASS = Wyoming511
