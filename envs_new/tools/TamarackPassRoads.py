"""TamarackPassRoads — the Tamarack Pass road district superintendent's workspace.

Database schema (Pydantic v2) plus the tool class for the road district side of the
avalanche-control closure workflow: importing Tamarack Mountain's versioned road
notices, recording physical gate/signing closures and verified reopenings, and
exporting immutable versioned road-status wires.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SEGMENT_ID = "WY-22-PASS"
OPENING_TIME = "2026-01-15T13:00:00+00:00"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
class _Refusal(Exception):
    """Internal control-flow signal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


def _parse_utc(value: object, field: str, whole_seconds: bool = False) -> datetime:
    """Parse an ISO 8601 UTC instant, refusing non-UTC or malformed values."""
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "{0} must be a non-empty ISO 8601 UTC timestamp such as 2026-01-15T13:45:00Z".format(field),
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        candidate = text[:-1] + "+00:00"
    else:
        candidate = text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "{0} '{1}' is not a valid ISO 8601 timestamp; supply a UTC value such as 2026-01-15T13:45:00Z".format(
                field, value
            ),
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "{0} '{1}' must carry a zero UTC offset; supply a UTC value such as 2026-01-15T13:45:00Z".format(
                field, value
            ),
            field,
        )
    if whole_seconds and parsed.microsecond != 0:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "{0} '{1}' must be a whole-second timestamp with no fractional part".format(field, value),
            field,
        )
    return parsed.astimezone(timezone.utc)


def _format_stamp(instant: datetime) -> str:
    """Render a UTC instant in the wire's Z-suffixed whole-second form."""
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _denver_local_date(instant: datetime) -> date:
    """America/Denver local calendar date for a UTC instant (MST/MDT rules)."""
    year = instant.year
    march_first = datetime(year, 3, 1, tzinfo=timezone.utc)
    first_sunday_march = march_first + timedelta(days=(6 - march_first.weekday()) % 7)
    dst_start = first_sunday_march + timedelta(days=7, hours=9)
    nov_first = datetime(year, 11, 1, tzinfo=timezone.utc)
    first_sunday_nov = nov_first + timedelta(days=(6 - nov_first.weekday()) % 7)
    dst_end = first_sunday_nov + timedelta(hours=8)
    offset_hours = -6 if dst_start <= instant < dst_end else -7
    return (instant + timedelta(hours=offset_hours)).date()


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_ARGUMENT", "{0} must be a non-empty string".format(field), field)
    return value


def _require_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "INVALID_ARGUMENT",
            "{0} must be an integer, received {1}".format(field, type(value).__name__),
            field,
        )
    if minimum is not None and value < minimum:
        raise _Refusal(
            "INVALID_ARGUMENT", "{0} must be at least {1}, received {2}".format(field, minimum, value), field
        )
    return value


def _require_optional_int(value: object, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _require_int(value, field, minimum)


def _require_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", "{0} must be a boolean true/false".format(field), field)
    return value


def _require_literal(value: object, field: str, allowed: tuple) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "INVALID_ARGUMENT",
            "{0} must be one of {1}, received {2!r}".format(field, ", ".join(allowed), value),
            field,
        )
    return value


def _pagination(limit: object, offset: object) -> tuple:
    return _require_int(limit, "limit", 1), _require_int(offset, "offset", 0)


# ---------------------------------------------------------------------------
# Reference records
# ---------------------------------------------------------------------------
class RoadSegment(BaseModel):
    road_segment_id: str = Field(description="Shared highway segment identifier, WY-22-PASS.")
    display_name: str = Field(description="Human readable segment name, Tamarack Pass.")


class AccessPoint(BaseModel):
    access_point_id: str = Field(description="Closure gate identifier, for example WY22-E-GATE.")
    road_segment_id: str = Field(description="Segment the gate belongs to; must be WY-22-PASS.")
    name: str = Field(description="Display name such as East Closure Gate.")


class RestrictionType(BaseModel):
    restriction_type_id: str = Field(description="Local chain-law restriction identifier.")
    label: str = Field(description="Display label such as Chain Law Level 1.")
    requirements: str = Field(description="What the restriction requires of drivers.")


# ---------------------------------------------------------------------------
# Imported peer wire: road notices
# ---------------------------------------------------------------------------
class RoadNotice(BaseModel):
    record_id: str = Field(
        description="Local record key, '{notice_id}#{notice_version}'; one row per imported version."
    )
    notice_id: str = Field(description="Peer business identifier, for example RN-2026-0018.")
    notice_version: int = Field(ge=1, description="Version number starting at 1 and increasing by 1 per revision.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null for v1, otherwise the immediately prior notice_version."
    )
    mission_id: str = Field(description="Tamarack Mountain mission identifier, preserved verbatim.")
    mission_version: int = Field(ge=1, description="Mission version, preserved verbatim.")
    road_segment_id: str = Field(description="Must be the shared segment WY-22-PASS.")
    reason: Literal["AVALANCHE_CONTROL"] = Field(
        default="AVALANCHE_CONTROL", description="AVALANCHE_CONTROL for every notice in this scope."
    )
    closure_start: str = Field(description="ISO 8601 UTC requested closure start.")
    closure_end: str = Field(
        description="ISO 8601 UTC estimated closure end; it is not an automatic reopen time."
    )
    status: Literal["REQUESTED", "CANCELLED"] = Field(
        default="REQUESTED", description="REQUESTED, or CANCELLED for a version that withdraws the request."
    )
    received_at: str = Field(description="Local receipt timestamp in ISO 8601 UTC; not part of the peer wire.")


# ---------------------------------------------------------------------------
# Exported wire: road statuses
# ---------------------------------------------------------------------------
class RoadStatus(BaseModel):
    record_id: str = Field(
        description="Local record key, '{road_status_id}#{road_status_version}'; one row per exported version."
    )
    road_status_id: str = Field(description="Business identifier allocated at first export, RS-YYYY-MMDD-NN.")
    road_status_version: int = Field(ge=1, description="Starts at 1 and increments by 1 per exported revision.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null for v1, otherwise the immediately prior road_status_version."
    )
    road_segment_id: str = Field(description="Must be WY-22-PASS.")
    notice_id: str = Field(description="Authorizing imported notice business identifier.")
    notice_version: int = Field(ge=1, description="Authorizing notice version carried unchanged.")
    road_state: Literal["OPEN", "CLOSED", "RESTRICTED"] = Field(description="OPEN, CLOSED, or RESTRICTED.")
    effective_at: str = Field(description="ISO 8601 UTC observed closure or restriction start.")
    reopened_at: Optional[str] = Field(
        default=None, description="Null means not reopened; OPEN and RESTRICTED versions set it."
    )
    status: Literal["ACTIVE", "CANCELLED"] = Field(
        default="ACTIVE", description="ACTIVE, or CANCELLED on a terminal cancelling version."
    )


# ---------------------------------------------------------------------------
# Local working records: drafts
# ---------------------------------------------------------------------------
class RoadStatusDraft(BaseModel):
    draft_id: str = Field(description="Local draft identifier, DRF-0001 upward.")
    draft_kind: Literal["CLOSURE", "REOPENING", "AMENDMENT", "CANCELLATION"] = Field(
        description="What the draft would publish."
    )
    draft_status: Literal["PENDING", "EXPORTED", "DISCARDED"] = Field(
        default="PENDING", description="PENDING until exported or discarded."
    )
    wire_status: Literal["ACTIVE", "CANCELLED"] = Field(
        default="ACTIVE", description="Copied to the road-status wire status at export."
    )
    road_status_id: Optional[str] = Field(
        default=None, description="Null on an initial closure draft until export assigns it."
    )
    road_status_version: Optional[int] = Field(
        default=None, ge=1, description="Assigned at export; null before."
    )
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior current version this draft will supersede; null for an initial closure."
    )
    road_segment_id: str = Field(description="Must be WY-22-PASS.")
    notice_id: str = Field(description="Imported notice authorizing or linked to the draft.")
    notice_version: int = Field(ge=1, description="Selected notice version carried to the wire if exported.")
    road_state: Literal["OPEN", "CLOSED", "RESTRICTED"] = Field(description="OPEN, CLOSED, or RESTRICTED.")
    effective_at: str = Field(description="ISO 8601 UTC observed closure or restriction start.")
    reopened_at: Optional[str] = Field(default=None, description="Null for CLOSED; set for OPEN or RESTRICTED.")
    access_point_ids: List[str] = Field(
        default_factory=list, description="Closure gates observed for a CLOSURE draft; empty for other kinds."
    )
    gates_lowered: Optional[bool] = Field(
        default=None, description="CLOSURE evidence; null for other draft kinds."
    )
    signing_displayed: Optional[bool] = Field(
        default=None, description="CLOSURE evidence; null for other draft kinds."
    )
    restriction_type_id: Optional[str] = Field(
        default=None, description="Local chain-law restriction for RESTRICTED; null otherwise and never on the wire."
    )


# ---------------------------------------------------------------------------
# Shipped reference data and opening fixtures
# ---------------------------------------------------------------------------
def _default_segments() -> Dict[str, RoadSegment]:
    row = RoadSegment(road_segment_id=SEGMENT_ID, display_name="Tamarack Pass")
    return {row.road_segment_id: row}


def _default_access_points() -> Dict[str, AccessPoint]:
    rows = [
        AccessPoint(access_point_id="WY22-E-GATE", road_segment_id=SEGMENT_ID, name="East Closure Gate"),
        AccessPoint(access_point_id="WY22-W-GATE", road_segment_id=SEGMENT_ID, name="West Closure Gate"),
    ]
    return {row.access_point_id: row for row in rows}


def _default_restriction_types() -> Dict[str, RestrictionType]:
    rows = [
        RestrictionType(
            restriction_type_id="CHAIN_LAW_L1",
            label="Chain Law Level 1",
            requirements="Chains, adequate snow tires, or all-wheel drive",
        ),
        RestrictionType(
            restriction_type_id="CHAIN_LAW_L2",
            label="Chain Law Level 2",
            requirements=(
                "Chains, or AWD with adequate mud-and-snow or all-weather tires; commercial vehicles "
                "chain at least two drive wheels on the same axle"
            ),
        ),
    ]
    return {row.restriction_type_id: row for row in rows}


def _default_notices() -> Dict[str, RoadNotice]:
    notice = RoadNotice(
        record_id="RN-2026-0018#1",
        notice_id="RN-2026-0018",
        notice_version=1,
        supersedes_version=None,
        mission_id="CM-2026-0042",
        mission_version=1,
        road_segment_id=SEGMENT_ID,
        reason="AVALANCHE_CONTROL",
        closure_start="2026-01-15T13:45:00Z",
        closure_end="2026-01-15T14:30:00Z",
        status="REQUESTED",
        received_at="2026-01-15T13:00:00Z",
    )
    return {notice.record_id: notice}


class TamarackPassRoadsState(BaseModel):
    current_time: str = Field(
        default=OPENING_TIME, description="Authoritative ISO 8601 UTC workspace clock; tools stamp receipts with it."
    )
    draft_seq: int = Field(default=0, ge=0, description="Last issued local draft sequence number.")
    road_notices: Dict[str, RoadNotice] = Field(
        default_factory=_default_notices,
        description="Imported road-notice versions keyed by '{notice_id}#{notice_version}'.",
    )
    road_statuses: Dict[str, RoadStatus] = Field(
        default_factory=dict,
        description="Exported road-status versions keyed by '{road_status_id}#{road_status_version}'.",
    )
    road_status_drafts: Dict[str, RoadStatusDraft] = Field(
        default_factory=dict, description="Local unsent and historical drafts keyed by draft_id."
    )
    road_segments: Dict[str, RoadSegment] = Field(
        default_factory=_default_segments, description="Shared road segment reference rows."
    )
    access_points: Dict[str, AccessPoint] = Field(
        default_factory=_default_access_points, description="Local closure-gate reference rows."
    )
    restriction_types: Dict[str, RestrictionType] = Field(
        default_factory=_default_restriction_types, description="Local chain-law restriction catalog."
    )


DATABASE_SCHEMA = [
    RoadSegment,
    AccessPoint,
    RestrictionType,
    RoadNotice,
    RoadStatus,
    RoadStatusDraft,
    TamarackPassRoadsState,
]


AUTHORING_POLICY = {
    "seed": ["/road_notices", "/road_statuses", "/road_status_drafts"],
    "advance": ["/road_notices"],
    "protected": [
        "/road_segments",
        "/access_points",
        "/restriction_types",
        "/road_notices/*/notice_id",
        "/road_notices/*/notice_version",
        "/road_notices/*/mission_id",
        "/road_statuses/*/road_status_id",
        "/road_statuses/*/road_status_version",
    ],
    "collections": {
        "/road_notices": {"key": "record_id"},
        "/road_statuses": {"key": "record_id"},
        "/road_status_drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": "DRF-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain links and copies a Seed or Advance edit could break."""
    segments = after.get("road_segments", {}) or {}
    notices = after.get("road_notices", {}) or {}
    statuses = after.get("road_statuses", {}) or {}
    drafts = after.get("road_status_drafts", {}) or {}
    restrictions = after.get("restriction_types", {}) or {}

    for key in sorted(notices):
        notice = notices[key]
        if notice.get("record_id") != key:
            raise ValueError(
                "road_notices[{0}].record_id is '{1}'; the record must be stored under its own "
                "'notice_id#notice_version' key".format(key, notice.get("record_id"))
            )
        segment = notice.get("road_segment_id")
        if segment not in segments:
            raise ValueError(
                "road_notices[{0}].road_segment_id '{1}' is not a known segment; accepted values: {2}".format(
                    key, segment, sorted(segments)
                )
            )
        version = notice.get("notice_version")
        expected = None if version == 1 else version - 1
        if notice.get("supersedes_version") != expected:
            raise ValueError(
                "road_notices[{0}].supersedes_version must be {1} for notice_version {2}, got {3}".format(
                    key, expected, version, notice.get("supersedes_version")
                )
            )

    for key in sorted(statuses):
        status = statuses[key]
        if status.get("record_id") != key:
            raise ValueError(
                "road_statuses[{0}].record_id is '{1}'; the record must be stored under its own "
                "'road_status_id#road_status_version' key".format(key, status.get("record_id"))
            )
        if status.get("road_segment_id") not in segments:
            raise ValueError(
                "road_statuses[{0}].road_segment_id '{1}' is not a known segment; accepted values: {2}".format(
                    key, status.get("road_segment_id"), sorted(segments)
                )
            )
        notice_key = "{0}#{1}".format(status.get("notice_id"), status.get("notice_version"))
        if notice_key not in notices:
            raise ValueError(
                "road_statuses[{0}] carries notice {1} v{2} which is not stored in road_notices; import that "
                "wire first".format(key, status.get("notice_id"), status.get("notice_version"))
            )
        version = status.get("road_status_version")
        expected = None if version == 1 else version - 1
        if status.get("supersedes_version") != expected:
            raise ValueError(
                "road_statuses[{0}].supersedes_version must be {1} for road_status_version {2}, got {3}".format(
                    key, expected, version, status.get("supersedes_version")
                )
            )
        state = status.get("road_state")
        if state == "CLOSED" and status.get("reopened_at") is not None:
            raise ValueError(
                "road_statuses[{0}].reopened_at must be null for road_state CLOSED, got '{1}'".format(
                    key, status.get("reopened_at")
                )
            )
        if state in ("OPEN", "RESTRICTED") and status.get("reopened_at") is None:
            raise ValueError(
                "road_statuses[{0}].reopened_at must be set for road_state {1}".format(key, state)
            )

    known_status_ids = {}
    for status in statuses.values():
        known_status_ids[status.get("road_status_id")] = True

    for key in sorted(drafts):
        draft = drafts[key]
        if draft.get("draft_id") != key:
            raise ValueError(
                "road_status_drafts[{0}].draft_id is '{1}'; the record must be stored under its own draft_id".format(
                    key, draft.get("draft_id")
                )
            )
        if draft.get("road_segment_id") not in segments:
            raise ValueError(
                "road_status_drafts[{0}].road_segment_id '{1}' is not a known segment; accepted values: {2}".format(
                    key, draft.get("road_segment_id"), sorted(segments)
                )
            )
        notice_key = "{0}#{1}".format(draft.get("notice_id"), draft.get("notice_version"))
        if notice_key not in notices:
            raise ValueError(
                "road_status_drafts[{0}] references notice {1} v{2} which is not stored in road_notices".format(
                    key, draft.get("notice_id"), draft.get("notice_version")
                )
            )
        status_id = draft.get("road_status_id")
        if status_id is not None and status_id not in known_status_ids:
            raise ValueError(
                "road_status_drafts[{0}].road_status_id '{1}' has no exported road status".format(key, status_id)
            )
        if draft.get("draft_status") == "EXPORTED" and (
            status_id is None or draft.get("road_status_version") is None
        ):
            raise ValueError(
                "road_status_drafts[{0}] is EXPORTED and must carry the allocated road_status_id and "
                "road_status_version".format(key)
            )
        if draft.get("road_state") == "RESTRICTED":
            if draft.get("restriction_type_id") not in restrictions:
                raise ValueError(
                    "road_status_drafts[{0}].restriction_type_id '{1}' is not in restriction_types; accepted "
                    "values: {2}".format(key, draft.get("restriction_type_id"), sorted(restrictions))
                )
        elif draft.get("restriction_type_id") is not None:
            raise ValueError(
                "road_status_drafts[{0}].restriction_type_id must be null for road_state {1}, got '{2}'".format(
                    key, draft.get("road_state"), draft.get("restriction_type_id")
                )
            )


# ---------------------------------------------------------------------------
# Public wire serializers (only the documented contracts)
# ---------------------------------------------------------------------------
def _notice_payload(notice: RoadNotice, is_current: bool) -> dict:
    return {
        "notice_id": notice.notice_id,
        "notice_version": notice.notice_version,
        "supersedes_version": notice.supersedes_version,
        "mission_id": notice.mission_id,
        "mission_version": notice.mission_version,
        "road_segment_id": notice.road_segment_id,
        "reason": notice.reason,
        "closure_start": notice.closure_start,
        "closure_end": notice.closure_end,
        "status": notice.status,
        "received_at": notice.received_at,
        "is_current": is_current,
    }


def _notice_wire(notice: RoadNotice) -> dict:
    payload = _notice_payload(notice, False)
    payload.pop("received_at")
    payload.pop("is_current")
    return payload


def _status_wire(status: RoadStatus) -> dict:
    return {
        "road_status_id": status.road_status_id,
        "road_status_version": status.road_status_version,
        "supersedes_version": status.supersedes_version,
        "road_segment_id": status.road_segment_id,
        "notice_id": status.notice_id,
        "notice_version": status.notice_version,
        "road_state": status.road_state,
        "effective_at": status.effective_at,
        "reopened_at": status.reopened_at,
        "status": status.status,
    }


def _draft_payload(draft: RoadStatusDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "draft_kind": draft.draft_kind,
        "draft_status": draft.draft_status,
        "wire_status": draft.wire_status,
        "road_status_id": draft.road_status_id,
        "road_status_version": draft.road_status_version,
        "supersedes_version": draft.supersedes_version,
        "road_segment_id": draft.road_segment_id,
        "notice_id": draft.notice_id,
        "notice_version": draft.notice_version,
        "road_state": draft.road_state,
        "effective_at": draft.effective_at,
        "reopened_at": draft.reopened_at,
        "access_point_ids": list(draft.access_point_ids),
        "gates_lowered": draft.gates_lowered,
        "signing_displayed": draft.signing_displayed,
        "restriction_type_id": draft.restriction_type_id,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class TamarackPassRoads:
    """The Tamarack Pass road district superintendent's workspace."""

    name = "TamarackPassRoads"

    def __init__(self, config: dict):
        self.config = TamarackPassRoadsState(**config)

    # -- internal lookups ---------------------------------------------------
    def _now(self) -> datetime:
        return _parse_utc(self.config.current_time, "current_time")

    def _notice(self, notice_id: str, notice_version: int) -> Optional[RoadNotice]:
        return self.config.road_notices.get("{0}#{1}".format(notice_id, notice_version))

    def _current_notice_version(self, notice_id: str) -> Optional[int]:
        versions = [
            notice.notice_version
            for notice in self.config.road_notices.values()
            if notice.notice_id == notice_id
        ]
        return max(versions) if versions else None

    def _current_notice(self, notice_id: str) -> Optional[RoadNotice]:
        version = self._current_notice_version(notice_id)
        if version is None:
            return None
        return self._notice(notice_id, version)

    def _status_current(self, road_status_id: str) -> Optional[RoadStatus]:
        rows = [
            status
            for status in self.config.road_statuses.values()
            if status.road_status_id == road_status_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda status: status.road_status_version)

    def _current_statuses_for_segment(self, road_segment_id: str) -> List[RoadStatus]:
        ids = sorted(
            {
                status.road_status_id
                for status in self.config.road_statuses.values()
                if status.road_segment_id == road_segment_id
            }
        )
        rows = []
        for status_id in ids:
            current = self._status_current(status_id)
            if current is not None:
                rows.append(current)
        return rows

    def _segment_pending_draft(self, road_segment_id: str) -> Optional[RoadStatusDraft]:
        pending = [
            draft
            for draft in self.config.road_status_drafts.values()
            if draft.draft_status == "PENDING" and draft.road_segment_id == road_segment_id
        ]
        if not pending:
            return None
        return sorted(pending, key=lambda draft: draft.draft_id)[0]

    def _allocate_draft_id(self) -> tuple:
        highest = self.config.draft_seq
        for draft in self.config.road_status_drafts.values():
            suffix = draft.draft_id.rsplit("-", 1)[-1]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
        candidate = highest + 1
        while "DRF-{0:04d}".format(candidate) in self.config.road_status_drafts:
            candidate += 1
        return "DRF-{0:04d}".format(candidate), candidate

    def _allocate_road_status_id(self, effective_at: str) -> str:
        local_date = _denver_local_date(_parse_utc(effective_at, "effective_at"))
        prefix = "RS-{0}".format(local_date.strftime("%Y-%m%d"))
        taken = {status.road_status_id for status in self.config.road_statuses.values()}
        highest = 0
        for status_id in taken:
            if status_id.startswith(prefix + "-"):
                suffix = status_id.rsplit("-", 1)[-1]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        sequence = highest + 1
        candidate = "{0}-{1:02d}".format(prefix, sequence)
        while candidate in taken:
            sequence += 1
            candidate = "{0}-{1:02d}".format(prefix, sequence)
        return candidate

    def _closed_status_for_segment(self, road_segment_id: str) -> Optional[RoadStatus]:
        for status in self._current_statuses_for_segment(road_segment_id):
            if status.status == "ACTIVE" and status.road_state == "CLOSED" and status.reopened_at is None:
                return status
        return None

    # -- peer wire import ---------------------------------------------------
    @tool
    def import_road_notice(
        self,
        notice_id: str,
        notice_version: int,
        supersedes_version: Optional[int],
        mission_id: str,
        mission_version: int,
        road_segment_id: str,
        reason: Literal["AVALANCHE_CONTROL"],
        closure_start: str,
        closure_end: str,
        status: Literal["REQUESTED", "CANCELLED"],
    ) -> dict:
        """Import exactly one version of a Tamarack Mountain avalanche-control road notice.

        Stores every wire value verbatim and makes the highest notice_version for the notice_id
        current regardless of arrival order. An identical notice_id and notice_version is refused
        as a duplicate and a different payload for an existing version as an immutability conflict;
        both leave state untouched.

        Args:
            notice_id: Peer notice business identifier, for example RN-2026-0018.
            notice_version: Version number starting at 1 and increasing by 1 per revision.
            supersedes_version: Null for v1; otherwise the immediately prior notice_version.
            mission_id: Tamarack Mountain mission identifier, preserved without local validation.
            mission_version: Mission version number, preserved without local validation.
            road_segment_id: Must be the shared segment WY-22-PASS.
            reason: Must be AVALANCHE_CONTROL.
            closure_start: Requested closure start as an ISO 8601 UTC instant.
            closure_end: Estimated closure end as an ISO 8601 UTC instant, after closure_start; never an auto-reopen.
            status: REQUESTED, or CANCELLED to withdraw the request.

        Returns:
            Dict with a notice object holding the ten wire fields plus received_at and derived
            is_current. Refusals return an error envelope with code DUPLICATE_NOTICE,
            IMMUTABLE_NOTICE_CONFLICT or a validation code.
        """
        try:
            nid = _require_str(notice_id, "notice_id")
            version = _require_int(notice_version, "notice_version", 1)
            supersedes = _require_optional_int(supersedes_version, "supersedes_version", 1)
            mid = _require_str(mission_id, "mission_id")
            mversion = _require_int(mission_version, "mission_version", 1)
            segment = _require_str(road_segment_id, "road_segment_id")
            rsn = _require_literal(reason, "reason", ("AVALANCHE_CONTROL",))
            start = _parse_utc(closure_start, "closure_start")
            end = _parse_utc(closure_end, "closure_end")
            st = _require_literal(status, "status", ("REQUESTED", "CANCELLED"))

            if segment not in self.config.road_segments:
                raise _Refusal(
                    "UNKNOWN_ROAD_SEGMENT",
                    "road_segment_id '{0}' is not a known segment; accepted values: {1}".format(
                        segment, sorted(self.config.road_segments)
                    ),
                    "road_segment_id",
                )
            if end <= start:
                raise _Refusal(
                    "INVALID_CLOSURE_WINDOW",
                    "closure_end '{0}' must be after closure_start '{1}'".format(closure_end, closure_start),
                    "closure_end",
                )
            expected_supersedes = None if version == 1 else version - 1
            if supersedes != expected_supersedes:
                raise _Refusal(
                    "INVALID_SUPERSEDES_VERSION",
                    "supersedes_version must be null for notice_version 1 and otherwise notice_version - 1 "
                    "({0}) for notice_version {1}, received {2}".format(expected_supersedes, version, supersedes),
                    "supersedes_version",
                )

            candidate = RoadNotice(
                record_id="{0}#{1}".format(nid, version),
                notice_id=nid,
                notice_version=version,
                supersedes_version=supersedes,
                mission_id=mid,
                mission_version=mversion,
                road_segment_id=segment,
                reason=rsn,
                closure_start=closure_start,
                closure_end=closure_end,
                status=st,
                received_at=_format_stamp(self._now()),
            )

            existing = self.config.road_notices.get(candidate.record_id)
            if existing is not None:
                if _notice_wire(existing) == _notice_wire(candidate):
                    raise _Refusal(
                        "DUPLICATE_NOTICE",
                        "Notice {0} v{1} has already been imported".format(nid, version),
                        "notice_version",
                    )
                raise _Refusal(
                    "IMMUTABLE_NOTICE_CONFLICT",
                    "Notice {0} v{1} is already stored with different wire values; a correction must arrive as a "
                    "new notice_version".format(nid, version),
                    "notice_version",
                )

            self.config.road_notices[candidate.record_id] = candidate
            return {
                "notice": _notice_payload(
                    candidate, candidate.notice_version == self._current_notice_version(nid)
                )
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_road_notices(
        self,
        notice_id: Optional[str] = None,
        notice_version: Optional[int] = None,
        status: Optional[Literal["REQUESTED", "CANCELLED"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List imported road-notice versions with derived currentness. Read-only.

        Args:
            notice_id: Optional exact notice business identifier filter.
            notice_version: Optional exact notice version filter.
            status: Optional filter, REQUESTED or CANCELLED.
            current_only: When true, return only the highest notice_version per notice_id.
            limit: Maximum rows to return; defaults to 50 and must be at least 1.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            Dict with data (notice objects carrying the ten wire fields plus received_at and
            is_current), total rows after filtering, limit and offset. Use is_current to pick
            the version a closure may act on.
        """
        try:
            nid = None if notice_id is None else _require_str(notice_id, "notice_id")
            version = _require_optional_int(notice_version, "notice_version", 1)
            st = None if status is None else _require_literal(status, "status", ("REQUESTED", "CANCELLED"))
            only_current = _require_bool(current_only, "current_only")
            lim, off = _pagination(limit, offset)
        except _Refusal as exc:
            return exc.payload

        rows = []
        for notice in self.config.road_notices.values():
            is_current = notice.notice_version == self._current_notice_version(notice.notice_id)
            if nid is not None and notice.notice_id != nid:
                continue
            if version is not None and notice.notice_version != version:
                continue
            if st is not None and notice.status != st:
                continue
            if only_current and not is_current:
                continue
            rows.append((notice, is_current))
        rows.sort(key=lambda pair: (pair[0].notice_id, pair[0].notice_version))
        page = rows[off:off + lim]
        return {
            "data": [_notice_payload(notice, is_current) for notice, is_current in page],
            "total": len(rows),
            "limit": lim,
            "offset": off,
        }

    # -- physical acts ------------------------------------------------------
    @tool
    def record_physical_closure(
        self,
        notice_id: str,
        notice_version: int,
        effective_at: str,
        access_point_ids: List[str],
        gates_lowered: bool,
        signing_displayed: bool,
    ) -> dict:
        """Record the observed gate/signing closure of WY-22-PASS and prepare an unsent CLOSED draft.

        The notice version must be the highest for its notice_id and still REQUESTED, no draft may be
        pending on the segment, and no active unreopened CLOSED status may exist. effective_at is the
        observed whole-second UTC instant traffic was actually stopped, at or after the notice
        closure_start and no later than the workspace current time; no peer clearance is required.

        Args:
            notice_id: Imported notice business identifier selected for the closure.
            notice_version: Notice version that must be current for the notice_id.
            effective_at: Observed whole-second ISO 8601 UTC closure time.
            access_point_ids: Non-empty list of closure-gate IDs on WY-22-PASS, for example WY22-E-GATE.
            gates_lowered: True when closure gates were physically lowered.
            signing_displayed: True when ROAD CLOSED signing or a message board was physically displayed.

        Returns:
            The PENDING CLOSURE draft object with draft_id, notice identifiers, road_state CLOSED,
            effective_at and the local gate evidence; export it with export_road_status. Nothing is
            exported and no peer record changes.
        """
        try:
            nid = _require_str(notice_id, "notice_id")
            version = _require_int(notice_version, "notice_version", 1)
            observed = _parse_utc(effective_at, "effective_at", whole_seconds=True)
            gates_lowered_value = _require_bool(gates_lowered, "gates_lowered")
            signing_value = _require_bool(signing_displayed, "signing_displayed")
            if not isinstance(access_point_ids, list):
                raise _Refusal(
                    "INVALID_ARGUMENT", "access_point_ids must be a list of gate identifiers", "access_point_ids"
                )
            if not access_point_ids:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "access_point_ids must name at least one closure gate, for example WY22-E-GATE",
                    "access_point_ids",
                )
            if not isinstance(gates_lowered, bool) or not isinstance(signing_displayed, bool):
                raise _Refusal("INVALID_ARGUMENT", "closure evidence flags must be booleans", "gates_lowered")

            notice = self._notice(nid, version)
            if notice is None:
                raise _Refusal(
                    "NOTICE_NOT_FOUND",
                    "Notice {0} v{1} has not been imported; import that notice version first".format(nid, version),
                    "notice_version",
                )
            if self._current_notice_version(nid) != version:
                raise _Refusal(
                    "STALE_NOTICE",
                    "Notice {0} v{1} is not the current version (current is v{2}); a closure must act on the "
                    "current notice version".format(nid, version, self._current_notice_version(nid)),
                    "notice_version",
                )
            if notice.status != "REQUESTED":
                raise _Refusal(
                    "NOTICE_CANCELLED",
                    "Notice {0} v{1} is {2}; no closure may be started against a withdrawn notice".format(
                        nid, version, notice.status
                    ),
                    "status",
                )
            pending = self._segment_pending_draft(notice.road_segment_id)
            if pending is not None:
                raise _Refusal(
                    "DRAFT_ALREADY_PENDING",
                    "Draft {0} is still PENDING for {1}; export or discard it before recording another physical "
                    "act".format(pending.draft_id, notice.road_segment_id),
                    "notice_id",
                )
            closed = self._closed_status_for_segment(notice.road_segment_id)
            if closed is not None:
                raise _Refusal(
                    "SEGMENT_ALREADY_CLOSED",
                    "Road status {0} v{1} is already CLOSED and not reopened; record the reopening before a new "
                    "closure".format(closed.road_status_id, closed.road_status_version),
                    "notice_id",
                )
            closure_start = _parse_utc(notice.closure_start, "closure_start")
            if observed < closure_start:
                raise _Refusal(
                    "INVALID_EFFECTIVE_AT",
                    "effective_at '{0}' is before the notice closure_start '{1}'".format(
                        effective_at, notice.closure_start
                    ),
                    "effective_at",
                )
            if observed > self._now():
                raise _Refusal(
                    "FUTURE_EFFECTIVE_AT",
                    "effective_at '{0}' is later than the workspace current time '{1}'; record only an observed "
                    "closure".format(effective_at, self.config.current_time),
                    "effective_at",
                )

            gate_ids: List[str] = []
            for gate_id in access_point_ids:
                if not isinstance(gate_id, str) or not gate_id.strip():
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "access_point_ids must contain non-empty gate identifier strings",
                        "access_point_ids",
                    )
                gate = self.config.access_points.get(gate_id)
                if gate is None or gate.road_segment_id != notice.road_segment_id:
                    raise _Refusal(
                        "UNKNOWN_ACCESS_POINT",
                        "access_point_ids entry '{0}' is not a closure gate on {1}; accepted values: {2}".format(
                            gate_id,
                            notice.road_segment_id,
                            sorted(
                                gate.access_point_id
                                for gate in self.config.access_points.values()
                                if gate.road_segment_id == notice.road_segment_id
                            ),
                        ),
                        "access_point_ids",
                    )
                if gate_id not in gate_ids:
                    gate_ids.append(gate_id)
            if not gates_lowered_value and not signing_value:
                raise _Refusal(
                    "NO_CLOSURE_EVIDENCE",
                    "A physical closure needs gates_lowered true or signing_displayed true",
                    "signing_displayed",
                )

            draft_id, sequence = self._allocate_draft_id()
            draft = RoadStatusDraft(
                draft_id=draft_id,
                draft_kind="CLOSURE",
                draft_status="PENDING",
                wire_status="ACTIVE",
                road_status_id=None,
                road_status_version=None,
                supersedes_version=None,
                road_segment_id=notice.road_segment_id,
                notice_id=nid,
                notice_version=version,
                road_state="CLOSED",
                effective_at=effective_at,
                reopened_at=None,
                access_point_ids=gate_ids,
                gates_lowered=gates_lowered_value,
                signing_displayed=signing_value,
                restriction_type_id=None,
            )
            self.config.road_status_drafts[draft.draft_id] = draft
            self.config.draft_seq = max(self.config.draft_seq, sequence)
            return _draft_payload(draft)
        except _Refusal as exc:
            return exc.payload

    @tool
    def record_physical_reopening(
        self,
        road_status_id: str,
        reopened_at: str,
        road_state: Literal["OPEN", "RESTRICTED"],
        restriction_type_id: Optional[str],
    ) -> dict:
        """Record a verified physical reopening and prepare the next-version OPEN or RESTRICTED draft.

        The road status's current version must be ACTIVE, CLOSED and not yet reopened, and no draft may
        be pending on the segment. The call itself is the operator's verification that the roadway is
        clear. The draft carries the notice version now current for the status's notice_id, which may be
        CANCELLED; nothing is exported and no peer record changes.

        Args:
            road_status_id: Exported road-status business identifier whose current version is CLOSED.
            reopened_at: Observed whole-second ISO 8601 UTC reopen time, at or after the status effective_at
                and no later than the workspace current time.
            road_state: OPEN, or RESTRICTED when traffic is admitted only under a chain-law restriction.
            restriction_type_id: Null for OPEN; CHAIN_LAW_L1 or CHAIN_LAW_L2 for RESTRICTED. It stays local
                and is never added to the road-status wire.

        Returns:
            The PENDING REOPENING draft object with supersedes_version set to the current version, the
            resolved notice_version, road_state, retained effective_at and the observed reopened_at.
        """
        try:
            status_id = _require_str(road_status_id, "road_status_id")
            observed = _parse_utc(reopened_at, "reopened_at", whole_seconds=True)
            state = _require_literal(road_state, "road_state", ("OPEN", "RESTRICTED"))
            restriction = None if restriction_type_id is None else _require_str(
                restriction_type_id, "restriction_type_id"
            )

            current = self._status_current(status_id)
            if current is None:
                raise _Refusal(
                    "ROAD_STATUS_NOT_FOUND",
                    "Road status '{0}' has not been exported; export an initial CLOSED status first".format(status_id),
                    "road_status_id",
                )
            if current.status != "ACTIVE":
                raise _Refusal(
                    "STATUS_CANCELLED",
                    "Road status {0} v{1} is {2} and terminal; no reopening can be recorded against it".format(
                        status_id, current.road_status_version, current.status
                    ),
                    "road_status_id",
                )
            if current.road_state != "CLOSED" or current.reopened_at is not None:
                raise _Refusal(
                    "NOT_CLOSED",
                    "Road status {0} v{1} is {2} with reopened_at {3}; only an unreopened CLOSED status can be "
                    "reopened".format(
                        status_id, current.road_status_version, current.road_state, current.reopened_at
                    ),
                    "road_status_id",
                )
            pending = self._segment_pending_draft(current.road_segment_id)
            if pending is not None:
                raise _Refusal(
                    "DRAFT_ALREADY_PENDING",
                    "Draft {0} is still PENDING for {1}; export or discard it first".format(
                        pending.draft_id, current.road_segment_id
                    ),
                    "road_status_id",
                )
            effective = _parse_utc(current.effective_at, "effective_at")
            if observed < effective:
                raise _Refusal(
                    "INVALID_REOPENED_AT",
                    "reopened_at '{0}' is before the closure effective_at '{1}'".format(
                        reopened_at, current.effective_at
                    ),
                    "reopened_at",
                )
            if observed > self._now():
                raise _Refusal(
                    "FUTURE_REOPENED_AT",
                    "reopened_at '{0}' is later than the workspace current time '{1}'; record only an observed "
                    "reopening".format(reopened_at, self.config.current_time),
                    "reopened_at",
                )
            if state == "RESTRICTED":
                if restriction is None or restriction not in self.config.restriction_types:
                    raise _Refusal(
                        "UNKNOWN_RESTRICTION_TYPE",
                        "restriction_type_id must be one of {0} for road_state RESTRICTED".format(
                            sorted(self.config.restriction_types)
                        ),
                        "restriction_type_id",
                    )
            elif restriction is not None:
                raise _Refusal(
                    "INVALID_RESTRICTION_TYPE",
                    "restriction_type_id must be null for road_state OPEN, received '{0}'".format(restriction),
                    "restriction_type_id",
                )
            notice = self._current_notice(current.notice_id)
            if notice is None:
                raise _Refusal(
                    "NOTICE_NOT_FOUND",
                    "No notice version is stored for '{0}'; import the notice before reopening".format(
                        current.notice_id
                    ),
                    "road_status_id",
                )

            draft_id, sequence = self._allocate_draft_id()
            draft = RoadStatusDraft(
                draft_id=draft_id,
                draft_kind="REOPENING",
                draft_status="PENDING",
                wire_status="ACTIVE",
                road_status_id=status_id,
                road_status_version=None,
                supersedes_version=current.road_status_version,
                road_segment_id=current.road_segment_id,
                notice_id=current.notice_id,
                notice_version=notice.notice_version,
                road_state=state,
                effective_at=current.effective_at,
                reopened_at=reopened_at,
                access_point_ids=[],
                gates_lowered=None,
                signing_displayed=None,
                restriction_type_id=restriction,
            )
            self.config.road_status_drafts[draft.draft_id] = draft
            self.config.draft_seq = max(self.config.draft_seq, sequence)
            return _draft_payload(draft)
        except _Refusal as exc:
            return exc.payload

    @tool
    def prepare_road_status_amendment(
        self,
        road_status_id: str,
        road_segment_id: str,
        notice_id: str,
        notice_version: int,
        road_state: Literal["OPEN", "CLOSED", "RESTRICTED"],
        effective_at: str,
        reopened_at: Optional[str],
        restriction_type_id: Optional[str],
    ) -> dict:
        """Prepare an unsent next-version draft that extends or corrects an exported road status.

        The status's current version must be ACTIVE, the selected notice version must be the highest for
        its notice_id, and no draft may be pending on the segment. A different notice_id than the status
        carries requires a REQUESTED notice; keeping the same notice_id also allows its current CANCELLED
        version so an existing closure can be extended or corrected. Prior versions stay untouched.

        Args:
            road_status_id: Exported road-status business identifier to amend.
            road_segment_id: Must exist and equal the selected notice's segment, WY-22-PASS.
            notice_id: Imported notice business identifier to carry on the new version.
            notice_version: Notice version that must be current for the notice_id.
            road_state: OPEN, CLOSED, or RESTRICTED.
            effective_at: Whole-second ISO 8601 UTC closure or restriction start, at or after the notice
                closure_start and no later than the workspace current time.
            reopened_at: Null for CLOSED; otherwise the whole-second ISO 8601 UTC reopen time, at or after
                effective_at and no later than the workspace current time.
            restriction_type_id: Null for OPEN or CLOSED; CHAIN_LAW_L1 or CHAIN_LAW_L2 for RESTRICTED.

        Returns:
            The PENDING AMENDMENT draft object with supersedes_version set to the current version and the
            corrected wire values. Export it with export_road_status to publish the next version.
        """
        try:
            status_id = _require_str(road_status_id, "road_status_id")
            segment = _require_str(road_segment_id, "road_segment_id")
            nid = _require_str(notice_id, "notice_id")
            version = _require_int(notice_version, "notice_version", 1)
            state = _require_literal(road_state, "road_state", ("OPEN", "CLOSED", "RESTRICTED"))
            observed = _parse_utc(effective_at, "effective_at", whole_seconds=True)
            reopened = None if reopened_at is None else _parse_utc(
                reopened_at, "reopened_at", whole_seconds=True
            )
            restriction = None if restriction_type_id is None else _require_str(
                restriction_type_id, "restriction_type_id"
            )

            current = self._status_current(status_id)
            if current is None:
                raise _Refusal(
                    "ROAD_STATUS_NOT_FOUND",
                    "Road status '{0}' has not been exported; export an initial CLOSED status first".format(status_id),
                    "road_status_id",
                )
            if current.status != "ACTIVE":
                raise _Refusal(
                    "STATUS_CANCELLED",
                    "Road status {0} v{1} is {2} and terminal; a cancelled status cannot be amended".format(
                        status_id, current.road_status_version, current.status
                    ),
                    "road_status_id",
                )
            pending = self._segment_pending_draft(current.road_segment_id)
            if pending is not None:
                raise _Refusal(
                    "DRAFT_ALREADY_PENDING",
                    "Draft {0} is still PENDING for {1}; export or discard it first".format(
                        pending.draft_id, current.road_segment_id
                    ),
                    "road_status_id",
                )
            notice = self._notice(nid, version)
            if notice is None:
                raise _Refusal(
                    "NOTICE_NOT_FOUND",
                    "Notice {0} v{1} has not been imported; import that notice version first".format(nid, version),
                    "notice_version",
                )
            if self._current_notice_version(nid) != version:
                raise _Refusal(
                    "STALE_NOTICE",
                    "Notice {0} v{1} is not the current version (current is v{2}); an amendment must carry the "
                    "current notice version".format(nid, version, self._current_notice_version(nid)),
                    "notice_version",
                )
            if nid != current.notice_id and notice.status != "REQUESTED":
                raise _Refusal(
                    "NOTICE_CANCELLED",
                    "Notice {0} v{1} is {2}; switching this status to a withdrawn notice is not allowed".format(
                        nid, version, notice.status
                    ),
                    "status",
                )
            if segment not in self.config.road_segments:
                raise _Refusal(
                    "UNKNOWN_ROAD_SEGMENT",
                    "road_segment_id '{0}' is not a known segment; accepted values: {1}".format(
                        segment, sorted(self.config.road_segments)
                    ),
                    "road_segment_id",
                )
            if segment != notice.road_segment_id:
                raise _Refusal(
                    "SEGMENT_MISMATCH",
                    "road_segment_id '{0}' does not match the notice segment '{1}'".format(
                        segment, notice.road_segment_id
                    ),
                    "road_segment_id",
                )
            closure_start = _parse_utc(notice.closure_start, "closure_start")
            now = self._now()
            if observed < closure_start:
                raise _Refusal(
                    "INVALID_EFFECTIVE_AT",
                    "effective_at '{0}' is before the notice closure_start '{1}'".format(
                        effective_at, notice.closure_start
                    ),
                    "effective_at",
                )
            if observed > now:
                raise _Refusal(
                    "FUTURE_EFFECTIVE_AT",
                    "effective_at '{0}' is later than the workspace current time '{1}'; record only an observed "
                    "instant".format(effective_at, self.config.current_time),
                    "effective_at",
                )
            if state == "CLOSED":
                if reopened is not None:
                    raise _Refusal(
                        "INVALID_REOPENED_AT",
                        "reopened_at must be null for road_state CLOSED, received '{0}'".format(reopened_at),
                        "reopened_at",
                    )
            else:
                if reopened is None:
                    raise _Refusal(
                        "INVALID_REOPENED_AT",
                        "reopened_at is required for road_state {0}".format(state),
                        "reopened_at",
                    )
                if reopened < observed:
                    raise _Refusal(
                        "INVALID_REOPENED_AT",
                        "reopened_at '{0}' is before effective_at '{1}'".format(reopened_at, effective_at),
                        "reopened_at",
                    )
                if reopened > now:
                    raise _Refusal(
                        "FUTURE_REOPENED_AT",
                        "reopened_at '{0}' is later than the workspace current time '{1}'".format(
                            reopened_at, self.config.current_time
                        ),
                        "reopened_at",
                    )
            if state == "RESTRICTED":
                if restriction is None or restriction not in self.config.restriction_types:
                    raise _Refusal(
                        "UNKNOWN_RESTRICTION_TYPE",
                        "restriction_type_id must be one of {0} for road_state RESTRICTED".format(
                            sorted(self.config.restriction_types)
                        ),
                        "restriction_type_id",
                    )
            elif restriction is not None:
                raise _Refusal(
                    "INVALID_RESTRICTION_TYPE",
                    "restriction_type_id must be null for road_state {0}, received '{1}'".format(state, restriction),
                    "restriction_type_id",
                )

            draft_id, sequence = self._allocate_draft_id()
            draft = RoadStatusDraft(
                draft_id=draft_id,
                draft_kind="AMENDMENT",
                draft_status="PENDING",
                wire_status="ACTIVE",
                road_status_id=status_id,
                road_status_version=None,
                supersedes_version=current.road_status_version,
                road_segment_id=segment,
                notice_id=nid,
                notice_version=version,
                road_state=state,
                effective_at=effective_at,
                reopened_at=reopened_at,
                access_point_ids=[],
                gates_lowered=None,
                signing_displayed=None,
                restriction_type_id=restriction,
            )
            self.config.road_status_drafts[draft.draft_id] = draft
            self.config.draft_seq = max(self.config.draft_seq, sequence)
            return _draft_payload(draft)
        except _Refusal as exc:
            return exc.payload

    @tool
    def cancel_road_status(self, road_status_id: str) -> dict:
        """Prepare the next-version CANCELLED draft for a road status that should never have stood.

        The status's current version must be ACTIVE and no draft may be pending on the segment. The draft
        copies the current version's segment, notice, road state, effective_at and reopened_at. The status
        is unchanged until the draft is exported; prior versions stay readable and a cancelled status is
        terminal and cannot be amended.

        Args:
            road_status_id: Exported road-status business identifier to terminate.

        Returns:
            The PENDING CANCELLATION draft object with wire_status CANCELLED and supersedes_version set to
            the current version; export it with export_road_status to publish the terminal wire version.
        """
        try:
            status_id = _require_str(road_status_id, "road_status_id")
            current = self._status_current(status_id)
            if current is None:
                raise _Refusal(
                    "ROAD_STATUS_NOT_FOUND",
                    "Road status '{0}' has not been exported; there is nothing to cancel".format(status_id),
                    "road_status_id",
                )
            if current.status != "ACTIVE":
                raise _Refusal(
                    "STATUS_CANCELLED",
                    "Road status {0} v{1} is already {2}; cancellation is terminal".format(
                        status_id, current.road_status_version, current.status
                    ),
                    "road_status_id",
                )
            pending = self._segment_pending_draft(current.road_segment_id)
            if pending is not None:
                raise _Refusal(
                    "DRAFT_ALREADY_PENDING",
                    "Draft {0} is still PENDING for {1}; export or discard it first".format(
                        pending.draft_id, current.road_segment_id
                    ),
                    "road_status_id",
                )

            draft_id, sequence = self._allocate_draft_id()
            draft = RoadStatusDraft(
                draft_id=draft_id,
                draft_kind="CANCELLATION",
                draft_status="PENDING",
                wire_status="CANCELLED",
                road_status_id=status_id,
                road_status_version=None,
                supersedes_version=current.road_status_version,
                road_segment_id=current.road_segment_id,
                notice_id=current.notice_id,
                notice_version=current.notice_version,
                road_state=current.road_state,
                effective_at=current.effective_at,
                reopened_at=current.reopened_at,
                access_point_ids=[],
                gates_lowered=None,
                signing_displayed=None,
                restriction_type_id=None,
            )
            self.config.road_status_drafts[draft.draft_id] = draft
            self.config.draft_seq = max(self.config.draft_seq, sequence)
            return _draft_payload(draft)
        except _Refusal as exc:
            return exc.payload

    # -- export -------------------------------------------------------------
    @tool
    def export_road_status(self, draft_id: str) -> dict:
        """Export one pending draft as the next immutable road-status wire version for Tamarack Mountain.

        All wire fields are revalidated at export: a CLOSURE draft's notice version must still be current
        and REQUESTED, an AMENDMENT's must still be current (REQUESTED when it switches notice), a
        REOPENING's must still be the highest for its notice (CANCELLED allowed), and the status's current
        version must still equal the draft's supersedes_version. A refusal leaves the draft PENDING and
        writes nothing.

        Args:
            draft_id: PENDING draft to publish, for example DRF-0001.

        Returns:
            The exported road-status wire object with road_status_id, road_status_version,
            supersedes_version, segment, notice identifiers, road_state, effective_at, reopened_at and
            status — the exact payload sent to Tamarack Mountain.
        """
        try:
            did = _require_str(draft_id, "draft_id")
            draft = self.config.road_status_drafts.get(did)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    "Draft '{0}' does not exist; list_road_status_drafts shows the pending drafts".format(did),
                    "draft_id",
                )
            if draft.draft_status != "PENDING":
                raise _Refusal(
                    "DRAFT_NOT_PENDING",
                    "Draft {0} is {1} and can no longer be exported".format(did, draft.draft_status),
                    "draft_id",
                )

            now = self._now()
            notice = self._notice(draft.notice_id, draft.notice_version)
            current_notice_version = self._current_notice_version(draft.notice_id)
            if notice is None or current_notice_version is None:
                raise _Refusal(
                    "NOTICE_NOT_FOUND",
                    "Draft {0} references notice {1} v{2} which is not stored".format(
                        did, draft.notice_id, draft.notice_version
                    ),
                    "notice_id",
                )
            if draft.draft_kind in ("CLOSURE", "AMENDMENT"):
                if draft.notice_version != current_notice_version:
                    raise _Refusal(
                        "STALE_NOTICE_DRAFT",
                        "Draft {0} was prepared against notice {1} v{2}, but v{3} is now current; discard it and "
                        "prepare a new draft against the current version".format(
                            did, draft.notice_id, draft.notice_version, current_notice_version
                        ),
                        "notice_id",
                    )
                require_requested = draft.draft_kind == "CLOSURE"
                if draft.draft_kind == "AMENDMENT":
                    prior = self.config.road_statuses.get(
                        "{0}#{1}".format(draft.road_status_id, draft.supersedes_version)
                    )
                    if prior is not None and prior.notice_id != draft.notice_id:
                        require_requested = True
                if require_requested and notice.status != "REQUESTED":
                    raise _Refusal(
                        "NOTICE_CANCELLED",
                        "Notice {0} v{1} is {2}; draft {3} cannot be exported against a withdrawn notice".format(
                            draft.notice_id, draft.notice_version, notice.status, did
                        ),
                        "status",
                    )
            elif draft.draft_kind == "REOPENING":
                if draft.notice_version != current_notice_version:
                    raise _Refusal(
                        "STALE_NOTICE_DRAFT",
                        "Draft {0} carries notice {1} v{2}, but v{3} is now current; discard it and record the "
                        "reopening again".format(did, draft.notice_id, draft.notice_version, current_notice_version),
                        "notice_id",
                    )

            if draft.road_status_id is not None:
                current = self._status_current(draft.road_status_id)
                if current is None:
                    raise _Refusal(
                        "ROAD_STATUS_NOT_FOUND",
                        "Draft {0} targets road status '{1}' which has no exported version".format(
                            did, draft.road_status_id
                        ),
                        "road_status_id",
                    )
                if current.road_status_version != draft.supersedes_version:
                    raise _Refusal(
                        "STALE_STATUS_DRAFT",
                        "Draft {0} supersedes road status {1} v{2}, but v{3} is now current; discard it and prepare "
                        "a new draft".format(
                            did,
                            draft.road_status_id,
                            draft.supersedes_version,
                            current.road_status_version,
                        ),
                        "draft_id",
                    )
                if current.status != "ACTIVE":
                    raise _Refusal(
                        "STATUS_CANCELLED",
                        "Road status {0} v{1} is {2} and terminal".format(
                            draft.road_status_id, current.road_status_version, current.status
                        ),
                        "road_status_id",
                    )
            else:
                if draft.draft_kind != "CLOSURE":
                    raise _Refusal(
                        "INVALID_DRAFT_KIND",
                        "Draft {0} has no road_status_id; only an initial CLOSURE draft may omit it".format(did),
                        "draft_id",
                    )
                closed = self._closed_status_for_segment(draft.road_segment_id)
                if closed is not None:
                    raise _Refusal(
                        "SEGMENT_ALREADY_CLOSED",
                        "Road status {0} v{1} is already CLOSED and not reopened; draft {2} would duplicate a "
                        "closure".format(
                            closed.road_status_id, closed.road_status_version, did
                        ),
                        "draft_id",
                    )

            effective = _parse_utc(draft.effective_at, "effective_at", whole_seconds=True)
            if effective > now:
                raise _Refusal(
                    "FUTURE_EFFECTIVE_AT",
                    "Draft {0} effective_at '{1}' is later than the workspace current time '{2}'".format(
                        did, draft.effective_at, self.config.current_time
                    ),
                    "effective_at",
                )
            if draft.draft_kind in ("CLOSURE", "AMENDMENT"):
                if effective < _parse_utc(notice.closure_start, "closure_start"):
                    raise _Refusal(
                        "INVALID_EFFECTIVE_AT",
                        "Draft {0} effective_at '{1}' is before the notice closure_start '{2}'".format(
                            did, draft.effective_at, notice.closure_start
                        ),
                        "effective_at",
                    )
            if draft.road_state == "CLOSED":
                if draft.reopened_at is not None:
                    raise _Refusal(
                        "INVALID_REOPENED_AT",
                        "Draft {0} has road_state CLOSED and must carry reopened_at null".format(did),
                        "reopened_at",
                    )
            else:
                if draft.reopened_at is None:
                    raise _Refusal(
                        "INVALID_REOPENED_AT",
                        "Draft {0} has road_state {1} and must carry a reopened_at".format(did, draft.road_state),
                        "reopened_at",
                    )
                reopened = _parse_utc(draft.reopened_at, "reopened_at", whole_seconds=True)
                if reopened < effective:
                    raise _Refusal(
                        "INVALID_REOPENED_AT",
                        "Draft {0} reopened_at '{1}' is before effective_at '{2}'".format(
                            did, draft.reopened_at, draft.effective_at
                        ),
                        "reopened_at",
                    )
                if reopened > now:
                    raise _Refusal(
                        "FUTURE_REOPENED_AT",
                        "Draft {0} reopened_at '{1}' is later than the workspace current time '{2}'".format(
                            did, draft.reopened_at, self.config.current_time
                        ),
                        "reopened_at",
                    )
            if draft.road_state == "RESTRICTED":
                if draft.restriction_type_id is None or draft.restriction_type_id not in self.config.restriction_types:
                    raise _Refusal(
                        "UNKNOWN_RESTRICTION_TYPE",
                        "Draft {0} has road_state RESTRICTED and needs restriction_type_id from {1}".format(
                            did, sorted(self.config.restriction_types)
                        ),
                        "restriction_type_id",
                    )
            elif draft.restriction_type_id is not None:
                raise _Refusal(
                    "INVALID_RESTRICTION_TYPE",
                    "Draft {0} has road_state {1} and must carry restriction_type_id null".format(
                        did, draft.road_state
                    ),
                    "restriction_type_id",
                )

            new_status_id = draft.road_status_id
            if new_status_id is None:
                new_status_id = self._allocate_road_status_id(draft.effective_at)
            version = (draft.supersedes_version or 0) + 1
            record_id = "{0}#{1}".format(new_status_id, version)
            if record_id in self.config.road_statuses:
                raise _Refusal(
                    "ROAD_STATUS_VERSION_EXISTS",
                    "Road status {0} v{1} already exists; draft {2} cannot republish it".format(
                        new_status_id, version, did
                    ),
                    "draft_id",
                )
            status = RoadStatus(
                record_id=record_id,
                road_status_id=new_status_id,
                road_status_version=version,
                supersedes_version=draft.supersedes_version,
                road_segment_id=draft.road_segment_id,
                notice_id=draft.notice_id,
                notice_version=draft.notice_version,
                road_state=draft.road_state,
                effective_at=draft.effective_at,
                reopened_at=draft.reopened_at,
                status=draft.wire_status,
            )

            self.config.road_statuses[record_id] = status
            draft.draft_status = "EXPORTED"
            draft.road_status_id = new_status_id
            draft.road_status_version = version
            return _status_wire(status)
        except _Refusal as exc:
            return exc.payload

    @tool
    def discard_road_status_draft(self, draft_id: str) -> dict:
        """Abandon a pending draft so a mistaken act can be prepared again with no peer effect.

        No road status, wire record, notice change or identifier allocation occurs, and a discarded
        draft can never be exported.

        Args:
            draft_id: PENDING draft to abandon, for example DRF-0001.

        Returns:
            The draft object with draft_status DISCARDED and all its captured values unchanged.
        """
        try:
            did = _require_str(draft_id, "draft_id")
            draft = self.config.road_status_drafts.get(did)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    "Draft '{0}' does not exist; list_road_status_drafts shows the drafts".format(did),
                    "draft_id",
                )
            if draft.draft_status != "PENDING":
                raise _Refusal(
                    "DRAFT_NOT_PENDING",
                    "Draft {0} is {1} and cannot be discarded".format(did, draft.draft_status),
                    "draft_id",
                )
            draft.draft_status = "DISCARDED"
            return _draft_payload(draft)
        except _Refusal as exc:
            return exc.payload

    # -- readback -----------------------------------------------------------
    @tool
    def list_road_status_drafts(
        self,
        draft_status: Optional[Literal["PENDING", "EXPORTED", "DISCARDED"]] = None,
        road_status_id: Optional[str] = None,
        road_segment_id: Optional[str] = None,
        notice_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List drafts, including local gate evidence and chain-law level that never reach the wire. Read-only.

        Args:
            draft_status: Optional filter, PENDING, EXPORTED, or DISCARDED.
            road_status_id: Optional exact road-status business identifier filter.
            road_segment_id: Optional exact segment filter, normally WY-22-PASS.
            notice_id: Optional exact notice business identifier filter.
            limit: Maximum rows to return; defaults to 50 and must be at least 1.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            Dict with data (draft objects carrying every draft field), total rows after filtering, limit
            and offset. PENDING draft_id values are the input to export_road_status and
            discard_road_status_draft.
        """
        try:
            status_filter = (
                None
                if draft_status is None
                else _require_literal(draft_status, "draft_status", ("PENDING", "EXPORTED", "DISCARDED"))
            )
            status_id = None if road_status_id is None else _require_str(road_status_id, "road_status_id")
            segment = None if road_segment_id is None else _require_str(road_segment_id, "road_segment_id")
            nid = None if notice_id is None else _require_str(notice_id, "notice_id")
            lim, off = _pagination(limit, offset)
        except _Refusal as exc:
            return exc.payload

        rows = []
        for draft in self.config.road_status_drafts.values():
            if status_filter is not None and draft.draft_status != status_filter:
                continue
            if status_id is not None and draft.road_status_id != status_id:
                continue
            if segment is not None and draft.road_segment_id != segment:
                continue
            if nid is not None and draft.notice_id != nid:
                continue
            rows.append(draft)
        rows.sort(key=lambda draft: draft.draft_id)
        page = rows[off:off + lim]
        return {
            "data": [_draft_payload(draft) for draft in page],
            "total": len(rows),
            "limit": lim,
            "offset": off,
        }

    @tool
    def list_road_statuses(
        self,
        road_status_id: Optional[str] = None,
        road_segment_id: Optional[str] = None,
        notice_id: Optional[str] = None,
        road_state: Optional[Literal["OPEN", "CLOSED", "RESTRICTED"]] = None,
        status: Optional[Literal["ACTIVE", "CANCELLED"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported road-status versions with derived currentness. Read-only.

        Applies no expiry and no automatic reopen: a CLOSED status stays closed until a later version
        sets reopened_at.

        Args:
            road_status_id: Optional exact road-status business identifier filter.
            road_segment_id: Optional exact segment filter, normally WY-22-PASS.
            notice_id: Optional exact notice business identifier filter.
            road_state: Optional filter, OPEN, CLOSED, or RESTRICTED.
            status: Optional filter, ACTIVE or CANCELLED.
            current_only: When true, return only the highest road_status_version per road_status_id.
            limit: Maximum rows to return; defaults to 50 and must be at least 1.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            Dict with data (road-status objects carrying the ten wire fields plus is_current), total rows
            after filtering, limit and offset. is_current marks the highest version per road_status_id.
        """
        try:
            status_id = None if road_status_id is None else _require_str(road_status_id, "road_status_id")
            segment = None if road_segment_id is None else _require_str(road_segment_id, "road_segment_id")
            nid = None if notice_id is None else _require_str(notice_id, "notice_id")
            state = (
                None
                if road_state is None
                else _require_literal(road_state, "road_state", ("OPEN", "CLOSED", "RESTRICTED"))
            )
            status_filter = (
                None if status is None else _require_literal(status, "status", ("ACTIVE", "CANCELLED"))
            )
            only_current = _require_bool(current_only, "current_only")
            lim, off = _pagination(limit, offset)
        except _Refusal as exc:
            return exc.payload

        highest = {}
        for row in self.config.road_statuses.values():
            known = highest.get(row.road_status_id)
            if known is None or row.road_status_version > known:
                highest[row.road_status_id] = row.road_status_version

        rows = []
        for row in self.config.road_statuses.values():
            is_current = row.road_status_version == highest.get(row.road_status_id)
            if status_id is not None and row.road_status_id != status_id:
                continue
            if segment is not None and row.road_segment_id != segment:
                continue
            if nid is not None and row.notice_id != nid:
                continue
            if state is not None and row.road_state != state:
                continue
            if status_filter is not None and row.status != status_filter:
                continue
            if only_current and not is_current:
                continue
            rows.append((row, is_current))
        rows.sort(key=lambda pair: (pair[0].road_status_id, pair[0].road_status_version))
        page = rows[off:off + lim]
        data = []
        for row, is_current in page:
            payload = _status_wire(row)
            payload["is_current"] = is_current
            data.append(payload)
        return {"data": data, "total": len(rows), "limit": lim, "offset": off}

    @tool
    def list_reference_data(self) -> dict:
        """Return the road segment, closure gates and chain-law restriction catalog. Read-only.

        Returns:
            Dict with road_segments (road_segment_id, display_name), access_points (access_point_id,
            road_segment_id, name) and restriction_types (restriction_type_id, label, requirements). The
            access_point_id and restriction_type_id values are the ones the preparing tools accept.
        """
        return {
            "road_segments": [
                {"road_segment_id": row.road_segment_id, "display_name": row.display_name}
                for row in sorted(self.config.road_segments.values(), key=lambda row: row.road_segment_id)
            ],
            "access_points": [
                {
                    "access_point_id": row.access_point_id,
                    "road_segment_id": row.road_segment_id,
                    "name": row.name,
                }
                for row in sorted(self.config.access_points.values(), key=lambda row: row.access_point_id)
            ],
            "restriction_types": [
                {
                    "restriction_type_id": row.restriction_type_id,
                    "label": row.label,
                    "requirements": row.requirements,
                }
                for row in sorted(
                    self.config.restriction_types.values(), key=lambda row: row.restriction_type_id
                )
            ],
        }


TOOL_CLASS = TamarackPassRoads
