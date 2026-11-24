"""LongviewParks: the park operations supervisor's facility-use desk for Longview Lake Park.

The desk receives versioned site-use requests from Skyline Pyrotechnics, reviews them against
park site / staging / access references, and issues versioned park site authorizations carrying
an access window and restoration conditions. It never permits pyrotechnics and never records
product custody.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Wire formats
# --------------------------------------------------------------------------------------

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
INSTANT_PATTERN = (
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$"
)

_DATE_RE = re.compile(DATE_PATTERN)
_INSTANT_RE = re.compile(INSTANT_PATTERN)

# Public-schema helpers: keep the declared wire formats visible to callers.
DateOnlyStr = Annotated[str, Field(json_schema_extra={"format": "date"})]
DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

REFERENCE_TYPES = (
    "sites",
    "staging_areas",
    "access_codes",
    "shows",
    "operating_rules",
    "condition_templates",
)

DECISIONS = ("APPROVED", "CONDITIONAL", "DENIED", "REVOKED")
REQUEST_STATUSES = ("SUBMITTED", "WITHDRAWN")

# Review findings that block an APPROVED / CONDITIONAL authorization.
BLOCKING_EXPORT_CODES = (
    "SHOW_UNKNOWN",
    "SHOW_REFERENCE_MISMATCH",
    "SITE_UNKNOWN",
    "STAGING_AREA_NOT_PERMITTED",
    "UNKNOWN_ACCESS_CODE",
    "INVALID_WINDOW",
    "DISPLAY_DATE_NOT_BRACKETED",
)


class _Refusal(ValueError):
    """Controlled refusal carrying the desk's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


# --------------------------------------------------------------------------------------
# Time zone handling (America/Chicago is stored in the reference data, never hard-coded
# as a fixed offset on the wire).
# --------------------------------------------------------------------------------------

try:  # pragma: no cover - depends on the host tz database
    from zoneinfo import ZoneInfo

    _CHICAGO_TZ: Optional["ZoneInfo"] = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CHICAGO_TZ = None

_CENTRAL_STANDARD = timezone(timedelta(hours=-6))
_CENTRAL_DAYLIGHT = timezone(timedelta(hours=-5))


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _fallback_central(dt_utc: datetime) -> datetime:
    """US Central local time using the US DST rule (fallback when tzdata is absent)."""
    year = dt_utc.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), time(8, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), time(7, 0), tzinfo=timezone.utc)
    tz = _CENTRAL_DAYLIGHT if dst_start <= dt_utc < dst_end else _CENTRAL_STANDARD
    return dt_utc.astimezone(tz)


def _local(dt: datetime) -> datetime:
    dt_utc = dt.astimezone(timezone.utc)
    if _CHICAGO_TZ is not None:
        return dt_utc.astimezone(_CHICAGO_TZ)
    return _fallback_central(dt_utc)


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not _INSTANT_RE.match(value):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-07-03T20:00:00Z.",
            field,
        )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal("invalid_argument", f"{field} is not a valid ISO 8601 instant.", field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal("invalid_argument", f"{field} must carry a timezone offset.", field)
    return parsed.astimezone(timezone.utc)


def _fmt_instant(dt: datetime) -> str:
    dt_utc = dt.astimezone(timezone.utc)
    text = dt_utc.strftime("%Y-%m-%dT%H:%M:%S")
    if dt_utc.microsecond:
        text += f".{dt_utc.microsecond:06d}"
    return text + "Z"


def _parse_local_date(value: object, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be a calendar date in YYYY-MM-DD format.",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("invalid_argument", f"{field} is not a calendar date.", field)


# --------------------------------------------------------------------------------------
# Small input validators
# --------------------------------------------------------------------------------------


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string.", field)
    if not value:
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string.", field)
    return value


def _optional_str(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string or null.", field)
    return value


def _string_array(value: object, field: str) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise _Refusal("invalid_argument", f"{field} must be an array of strings.", field)
    items: List[str] = []
    for item in value:
        if not isinstance(item, str):
            raise _Refusal("invalid_argument", f"{field} items must be strings.", field)
        items.append(item)
    return items


def _page_params(limit: object, offset: object) -> "tuple[int, int]":
    if not _is_int(limit):
        raise _Refusal("invalid_pagination", "limit must be an integer from 1 through 100.", "limit")
    if limit < 1 or limit > 100:
        raise _Refusal("invalid_pagination", "limit must be an integer from 1 through 100.", "limit")
    if not _is_int(offset):
        raise _Refusal("invalid_pagination", "offset must be a non-negative integer.", "offset")
    if offset < 0:
        raise _Refusal("invalid_pagination", "offset must be a non-negative integer.", "offset")
    return int(limit), int(offset)


def _finding(code: str, message: str, field: str, blocking: bool) -> dict:
    return {"code": code, "message": message, "field": field, "blocking": blocking}


# --------------------------------------------------------------------------------------
# Database schema (Pydantic v2)
# --------------------------------------------------------------------------------------


class ReceivedSiteUseRequest(BaseModel):
    """One immutable version of a site-use request received from Skyline Pyrotechnics."""

    request_id: str = Field(
        ...,
        min_length=1,
        description="Peer business identifier for the request family; exact wire value.",
    )
    request_version: int = Field(
        ..., ge=1, description="Positive version number for the same request_id."
    )
    show_id: str = Field(
        ..., min_length=1, description="Shared show reference ID, for example SHW-GV-2026-0704."
    )
    site_id: str = Field(
        ..., min_length=1, description="Shared park site ID, for example SITE-LLP-04."
    )
    display_date: str = Field(
        ...,
        pattern=DATE_PATTERN,
        description="Local display date YYYY-MM-DD evaluated in America/Chicago.",
    )
    setup_start_at: str = Field(
        ...,
        pattern=INSTANT_PATTERN,
        description="Timezone-aware ISO 8601 instant when the requested access begins.",
    )
    teardown_end_at: str = Field(
        ...,
        pattern=INSTANT_PATTERN,
        description="Timezone-aware ISO 8601 instant when the requested access ends.",
    )
    staging_area_code: str = Field(
        ..., min_length=1, description="Requested staging-area code, for example NORTH-LAWN."
    )
    access_needs: List[str] = Field(
        default_factory=list,
        description="Requested park access-code strings; empty allowed.",
    )
    submitted_at: str = Field(
        ...,
        pattern=INSTANT_PATTERN,
        description="Instant when the producer submitted this request version.",
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        default="SUBMITTED", description="SUBMITTED or WITHDRAWN; WITHDRAWN retires the version."
    )


class SiteAuthorization(BaseModel):
    """One park-issued facility-use authorization version (not a pyrotechnic permit)."""

    authorization_id: str = Field(
        ..., min_length=1, description="Park file number, for example SA-2026-0022."
    )
    authorization_version: int = Field(
        ..., ge=1, description="Positive version number for the same authorization_id."
    )
    request_id: str = Field(
        ..., min_length=1, description="Received request family ID named by this authorization."
    )
    request_version: int = Field(
        ..., ge=1, description="Received request version named by this authorization."
    )
    show_id: str = Field(..., min_length=1, description="Show ID copied from the named request.")
    site_id: str = Field(..., min_length=1, description="Site ID copied from the named request.")
    decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"] = Field(
        ..., description="APPROVED, CONDITIONAL, DENIED or REVOKED."
    )
    conditions: List[str] = Field(
        default_factory=list, description="Condition strings retained exactly; empty allowed."
    )
    access_window_start: Optional[str] = Field(
        default=None,
        pattern=INSTANT_PATTERN,
        description="Access-window start instant for APPROVED/CONDITIONAL; null otherwise.",
    )
    access_window_end: Optional[str] = Field(
        default=None,
        pattern=INSTANT_PATTERN,
        description="Access-window end instant for APPROVED/CONDITIONAL; null otherwise.",
    )
    decided_at: str = Field(
        ..., pattern=INSTANT_PATTERN, description="Instant the version was created (current_time)."
    )
    decision_note: str = Field(default="", description="Retained decision text; empty allowed.")
    status: Literal["ISSUED"] = Field(default="ISSUED", description="Always ISSUED in this wire.")


class ParkSite(BaseModel):
    """Park-owned reference row for an authorizable site and its staging areas."""

    site_id: str = Field(..., min_length=1, description="Shared site ID, for example SITE-LLP-04.")
    display_name: str = Field(
        ..., min_length=1, description="Exact shared display name for the site."
    )
    facilities: List[str] = Field(
        default_factory=list, description="Facility names contained at the site."
    )
    staging_area_codes: List[str] = Field(
        default_factory=list, description="Staging-area codes permitted for this site."
    )
    notes: str = Field(default="", description="Park-local operational note.")


class StagingArea(BaseModel):
    """Park-owned reference mapping a staging-area code to its containing site."""

    staging_area_code: str = Field(..., min_length=1, description="Shared staging-area code.")
    site_id: str = Field(..., min_length=1, description="Site that contains the staging area.")
    description: str = Field(..., min_length=1, description="Human-readable description.")


class AccessCode(BaseModel):
    """Park-owned closed reference set of grantable access codes."""

    code: str = Field(..., min_length=1, description="Exact park access code.")
    description: str = Field(..., min_length=1, description="Human-readable description.")


class ShowReference(BaseModel):
    """Shared show reference tying requests and authorizations to date, site and window."""

    show_id: str = Field(..., min_length=1, description="Shared show ID.")
    show_name: str = Field(..., min_length=1, description="Exact shared display name.")
    display_date: str = Field(
        ..., pattern=DATE_PATTERN, description="Local display date YYYY-MM-DD in America/Chicago."
    )
    site_id: str = Field(..., min_length=1, description="Shared site ID for the show.")
    setup_start_at: str = Field(
        ..., pattern=INSTANT_PATTERN, description="Instant when show setup may begin."
    )
    teardown_end_at: str = Field(
        ..., pattern=INSTANT_PATTERN, description="Instant by which show teardown must end."
    )


class ParkOperatingRule(BaseModel):
    """Local park operating rule establishing normal hours and the after-hours grant rule."""

    rule_id: str = Field(..., min_length=1, description="Local rule identifier.")
    description: str = Field(..., min_length=1, description="Rule text.")
    time_zone: str = Field(..., min_length=1, description="IANA time zone for local times.")
    normal_use_start_local: str = Field(
        ..., min_length=1, description="Local time HH:MM when normal use begins."
    )
    normal_use_end_local: str = Field(
        ..., min_length=1, description="Local time HH:MM when normal use ends."
    )
    requires_express_grant_outside_hours: bool = Field(
        ...,
        description="True when the explicit authorization access window is the after-hours grant.",
    )


class RestorationConditionTemplate(BaseModel):
    """Local text library for authoring authorization conditions."""

    template_id: str = Field(..., min_length=1, description="Local template identifier.")
    category: Literal["ACCESS", "RESTORATION", "CLEANUP"] = Field(
        ..., description="ACCESS, RESTORATION or CLEANUP."
    )
    text: str = Field(..., min_length=1, description="Standard condition text.")


# --------------------------------------------------------------------------------------
# Reference data shipped with every new environment
# --------------------------------------------------------------------------------------


def _default_park_sites() -> Dict[str, ParkSite]:
    return {
        "SITE-LLP-04": ParkSite(
            site_id="SITE-LLP-04",
            display_name="Longview Lake Park, North Lawn and Boat Ramp 4",
            facilities=["North Lawn", "Boat Ramp 4"],
            staging_area_codes=["NORTH-LAWN"],
            notes=(
                "Normal park use is closed or restricted between sunset and sunrise under "
                "Jackson County Code ch. 50; overnight work requires an express authorization "
                "access window. Turf on North Lawn must be restored after event use."
            ),
        )
    }


def _default_staging_areas() -> Dict[str, StagingArea]:
    return {
        "NORTH-LAWN": StagingArea(
            staging_area_code="NORTH-LAWN",
            site_id="SITE-LLP-04",
            description="North Lawn staging area",
        )
    }


def _default_access_codes() -> Dict[str, AccessCode]:
    return {
        "GATE-3": AccessCode(code="GATE-3", description="Gate 3 service entrance"),
        "HYDRANT-N2": AccessCode(code="HYDRANT-N2", description="North hydrant N2"),
        "TEMP-FENCE-24": AccessCode(
            code="TEMP-FENCE-24", description="24-panel temporary fence"
        ),
    }


def _default_shows() -> Dict[str, ShowReference]:
    return {
        "SHW-GV-2026-0704": ShowReference(
            show_id="SHW-GV-2026-0704",
            show_name="Grandview Independence Day Display 2026",
            display_date="2026-07-04",
            site_id="SITE-LLP-04",
            setup_start_at="2026-07-03T20:00:00Z",
            teardown_end_at="2026-07-05T04:00:00Z",
        )
    }


def _default_operating_rules() -> Dict[str, ParkOperatingRule]:
    return {
        "CH50-AFTER-HOURS": ParkOperatingRule(
            rule_id="CH50-AFTER-HOURS",
            description=(
                "Jackson County Code ch. 50 restricts overnight park use between sunset and "
                "sunrise. This desk applies a fixed 22:00-06:00 after-hours review window in "
                "America/Chicago (06:00 and 22:00 are normal endpoints) and grants after-hours "
                "use only through an explicit authorization access window."
            ),
            time_zone="America/Chicago",
            normal_use_start_local="06:00",
            normal_use_end_local="22:00",
            requires_express_grant_outside_hours=True,
        )
    }


def _default_condition_templates() -> Dict[str, RestorationConditionTemplate]:
    return {
        "TMPL-CLEANUP-DAMAGE": RestorationConditionTemplate(
            template_id="TMPL-CLEANUP-DAMAGE",
            category="CLEANUP",
            text=(
                "Applicant is responsible for litter removal and for any damage to park grounds "
                "and facilities arising from the authorized use."
            ),
        ),
        "TMPL-ACCESS-FENCE-24": RestorationConditionTemplate(
            template_id="TMPL-ACCESS-FENCE-24",
            category="ACCESS",
            text=(
                "Install the 24-panel temporary fence around the North Lawn staging area and "
                "remove it at teardown."
            ),
        ),
        "TMPL-ACCESS-GATE-3": RestorationConditionTemplate(
            template_id="TMPL-ACCESS-GATE-3",
            category="ACCESS",
            text="Access only through Gate 3 service entrance.",
        ),
        "TMPL-ACCESS-HYDRANT-N2": RestorationConditionTemplate(
            template_id="TMPL-ACCESS-HYDRANT-N2",
            category="ACCESS",
            text=(
                "Keep North hydrant N2 clear and accessible for the duration of the access "
                "window."
            ),
        ),
        "TMPL-RESTORE-NO-VEHICLES": RestorationConditionTemplate(
            template_id="TMPL-RESTORE-NO-VEHICLES",
            category="RESTORATION",
            text="No vehicles on turf after the access window ends.",
        ),
        "TMPL-RESTORE-TURF": RestorationConditionTemplate(
            template_id="TMPL-RESTORE-TURF",
            category="RESTORATION",
            text=(
                "Restore turf on North Lawn by a stated local date within six days after the "
                "access window ends."
            ),
        ),
    }


class LongviewParksState(BaseModel):
    """Complete persisted state of the LongviewParks facility-use desk."""

    current_time: str = Field(
        default="2026-06-22T14:00:00+00:00",
        pattern=INSTANT_PATTERN,
        description="Runtime-owned current instant (timezone-aware ISO 8601); tools read it, never advance it.",
    )
    requests: Dict[str, ReceivedSiteUseRequest] = Field(
        default_factory=dict,
        description="Received site-use request versions keyed by '<request_id>#<request_version>'.",
    )
    authorizations: Dict[str, SiteAuthorization] = Field(
        default_factory=dict,
        description="Issued authorization versions keyed by '<authorization_id>#<authorization_version>'.",
    )
    park_sites: Dict[str, ParkSite] = Field(
        default_factory=_default_park_sites, description="Authorizable park sites by site_id."
    )
    staging_areas: Dict[str, StagingArea] = Field(
        default_factory=_default_staging_areas, description="Staging areas by staging_area_code."
    )
    access_codes: Dict[str, AccessCode] = Field(
        default_factory=_default_access_codes, description="Grantable access codes by code."
    )
    shows: Dict[str, ShowReference] = Field(
        default_factory=_default_shows, description="Show references by show_id."
    )
    park_operating_rules: Dict[str, ParkOperatingRule] = Field(
        default_factory=_default_operating_rules, description="Park operating rules by rule_id."
    )
    condition_templates: Dict[str, RestorationConditionTemplate] = Field(
        default_factory=_default_condition_templates,
        description="Authorization condition text templates by template_id.",
    )


DATABASE_SCHEMA = [
    ReceivedSiteUseRequest,
    SiteAuthorization,
    ParkSite,
    StagingArea,
    AccessCode,
    ShowReference,
    ParkOperatingRule,
    RestorationConditionTemplate,
    LongviewParksState,
]


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/park_sites",
        "/staging_areas",
        "/access_codes",
        "/shows",
        "/park_operating_rules",
        "/condition_templates",
        "/requests",
        "/authorizations",
    ],
    "advance": [],
    "protected": [
        "/requests/*/request_id",
        "/requests/*/request_version",
        "/authorizations/*/authorization_id",
        "/authorizations/*/authorization_version",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants across a Seed/Advance authoring patch (never mutates)."""
    requests = after.get("requests") or {}
    authorizations = after.get("authorizations") or {}
    if not isinstance(requests, dict) or not isinstance(authorizations, dict):
        raise ValueError("requests and authorizations must be objects keyed by record key.")

    request_index: Dict["tuple[str, int]", dict] = {}
    for key in sorted(requests):
        row = requests[key]
        if not isinstance(row, dict):
            raise ValueError(f"requests[{key}] must be an object.")
        request_id = row.get("request_id")
        request_version = row.get("request_version")
        if not isinstance(request_id, str) or not isinstance(request_version, int):
            raise ValueError(
                f"requests[{key}]: request_id must be a string and request_version an integer."
            )
        expected = f"{request_id}#{request_version}"
        if key != expected:
            raise ValueError(
                f"requests[{key}]: key must be '<request_id>#<request_version>', i.e. '{expected}'."
            )
        ident = (request_id, request_version)
        if ident in request_index:
            raise ValueError(
                f"requests[{key}]: request {request_id} version {request_version} is already stored."
            )
        request_index[ident] = row

    by_family: Dict[str, List[dict]] = {}
    for row in requests.values():
        by_family.setdefault(row["request_id"], []).append(row)
    for request_id in sorted(by_family):
        rows = sorted(by_family[request_id], key=lambda r: r["request_version"])
        previous: Optional[datetime] = None
        for row in rows:
            submitted = _parse_instant(row.get("submitted_at"), "submitted_at")
            if previous is not None and submitted < previous:
                raise ValueError(
                    f"requests[{request_id}]: version {row['request_version']} submitted_at "
                    f"{row['submitted_at']} precedes an earlier version's submission; "
                    "versions must keep non-decreasing submitted_at order."
                )
            previous = submitted

    for key in sorted(authorizations):
        row = authorizations[key]
        if not isinstance(row, dict):
            raise ValueError(f"authorizations[{key}] must be an object.")
        authorization_id = row.get("authorization_id")
        authorization_version = row.get("authorization_version")
        if not isinstance(authorization_id, str) or not isinstance(authorization_version, int):
            raise ValueError(
                f"authorizations[{key}]: authorization_id must be a string and "
                "authorization_version an integer."
            )
        expected = f"{authorization_id}#{authorization_version}"
        if key != expected:
            raise ValueError(
                f"authorizations[{key}]: key must be '<authorization_id>#<authorization_version>', "
                f"i.e. '{expected}'."
            )
        target = request_index.get((row.get("request_id"), row.get("request_version")))
        if target is None:
            raise ValueError(
                f"authorizations[{key}]: names request {row.get('request_id')} version "
                f"{row.get('request_version')}, which is not stored; import that request "
                "version before authoring the authorization."
            )
        if target["show_id"] != row.get("show_id") or target["site_id"] != row.get("site_id"):
            raise ValueError(
                f"authorizations[{key}]: show_id/site_id must be copied from the named request "
                f"version ({target['show_id']}/{target['site_id']})."
            )
        decision = row.get("decision")
        window_start = row.get("access_window_start")
        window_end = row.get("access_window_end")
        if decision in ("APPROVED", "CONDITIONAL"):
            if window_start is None or window_end is None:
                raise ValueError(
                    f"authorizations[{key}]: {decision} requires both access_window_start and "
                    "access_window_end."
                )
            if _parse_instant(window_start, "access_window_start") >= _parse_instant(
                window_end, "access_window_end"
            ):
                raise ValueError(
                    f"authorizations[{key}]: access_window_start must be before access_window_end."
                )
        elif decision in ("DENIED", "REVOKED"):
            if window_start is not None or window_end is not None:
                raise ValueError(
                    f"authorizations[{key}]: {decision} requires null access_window_start and "
                    "access_window_end."
                )
        if _parse_instant(row.get("decided_at"), "decided_at") < _parse_instant(
            target.get("submitted_at"), "submitted_at"
        ):
            raise ValueError(
                f"authorizations[{key}]: decided_at must not precede the named request version's "
                f"submitted_at {target['submitted_at']}."
            )

    by_authorization: Dict[str, List[dict]] = {}
    for row in authorizations.values():
        by_authorization.setdefault(row["authorization_id"], []).append(row)
    for authorization_id in sorted(by_authorization):
        rows = sorted(by_authorization[authorization_id], key=lambda r: r["authorization_version"])
        for row in rows[:-1]:
            if row.get("decision") == "REVOKED":
                raise ValueError(
                    f"authorizations[{authorization_id}]: version {row['authorization_version']} "
                    "is REVOKED and terminal; no later version is accepted on this "
                    "authorization_id."
                )


# --------------------------------------------------------------------------------------
# Wire serializers
# --------------------------------------------------------------------------------------


def _request_wire(req: ReceivedSiteUseRequest) -> dict:
    return {
        "request_id": req.request_id,
        "request_version": req.request_version,
        "show_id": req.show_id,
        "site_id": req.site_id,
        "display_date": req.display_date,
        "setup_start_at": req.setup_start_at,
        "teardown_end_at": req.teardown_end_at,
        "staging_area_code": req.staging_area_code,
        "access_needs": list(req.access_needs),
        "submitted_at": req.submitted_at,
        "status": req.status,
    }


def _authorization_wire(auth: SiteAuthorization) -> dict:
    return {
        "authorization_id": auth.authorization_id,
        "authorization_version": auth.authorization_version,
        "request_id": auth.request_id,
        "request_version": auth.request_version,
        "show_id": auth.show_id,
        "site_id": auth.site_id,
        "decision": auth.decision,
        "conditions": list(auth.conditions),
        "access_window_start": auth.access_window_start,
        "access_window_end": auth.access_window_end,
        "decided_at": auth.decided_at,
        "decision_note": auth.decision_note,
        "status": auth.status,
    }


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class LongviewParks:
    """Park operations supervisor's facility-use desk for Longview Lake Park."""

    def __init__(self, config: dict) -> None:
        self.config = LongviewParksState(**config)

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _request_key(request_id: str, request_version: int) -> str:
        return f"{request_id}#{request_version}"

    @staticmethod
    def _authorization_key(authorization_id: str, authorization_version: int) -> str:
        return f"{authorization_id}#{authorization_version}"

    def _find_request(
        self, request_id: str, request_version: int
    ) -> Optional[ReceivedSiteUseRequest]:
        return self.config.requests.get(self._request_key(request_id, request_version))

    def _request_versions(self, request_id: str) -> List[ReceivedSiteUseRequest]:
        rows = [r for r in self.config.requests.values() if r.request_id == request_id]
        return sorted(rows, key=lambda r: r.request_version)

    def _highest_submitted_version(self, request_id: str) -> Optional[int]:
        versions = [
            r.request_version
            for r in self.config.requests.values()
            if r.request_id == request_id and r.status == "SUBMITTED"
        ]
        return max(versions) if versions else None

    def _authorization_versions(self, authorization_id: str) -> List[SiteAuthorization]:
        rows = [a for a in self.config.authorizations.values() if a.authorization_id == authorization_id]
        return sorted(rows, key=lambda a: a.authorization_version)

    def _is_current_authority(self, auth: SiteAuthorization) -> bool:
        versions = self._authorization_versions(auth.authorization_id)
        if not versions:
            return False
        latest = versions[-1]
        if latest.authorization_version != auth.authorization_version:
            return False
        if latest.decision not in ("APPROVED", "CONDITIONAL"):
            return False
        if latest.access_window_start is None or latest.access_window_end is None:
            return False
        highest = self._highest_submitted_version(latest.request_id)
        return highest is not None and latest.request_version == highest

    def _overlapping_authorization_ids(
        self,
        site_id: str,
        staging_area_code: str,
        start: datetime,
        end: datetime,
        exclude_authorization_id: Optional[str] = None,
        exclude_request_id: Optional[str] = None,
    ) -> List[str]:
        found: List[str] = []
        for auth in self.config.authorizations.values():
            if not self._is_current_authority(auth):
                continue
            if exclude_authorization_id is not None and auth.authorization_id == exclude_authorization_id:
                continue
            if exclude_request_id is not None and auth.request_id == exclude_request_id:
                continue
            if auth.site_id != site_id:
                continue
            named_request = self._find_request(auth.request_id, auth.request_version)
            if named_request is None or named_request.staging_area_code != staging_area_code:
                continue
            if auth.access_window_start is None or auth.access_window_end is None:
                continue
            other_start = _parse_instant(auth.access_window_start, "access_window_start")
            other_end = _parse_instant(auth.access_window_end, "access_window_end")
            if start < other_end and end > other_start:
                if auth.authorization_id not in found:
                    found.append(auth.authorization_id)
        return sorted(found)

    @staticmethod
    def _outside_normal_hours(start: datetime, end: datetime) -> bool:
        """True when [start, end) intersects the local after-hours set (22:00-06:00)."""
        local_start = _local(start).replace(tzinfo=None)
        local_end = _local(end).replace(tzinfo=None)
        if local_start >= local_end:
            return False
        normal_start = datetime.combine(local_start.date(), time(6, 0))
        normal_end = datetime.combine(local_start.date(), time(22, 0))
        return not (local_start >= normal_start and local_end <= normal_end)

    def _review(self, req: ReceivedSiteUseRequest) -> dict:
        """Build the review payload for one stored request version (pure computation)."""
        if req.status == "WITHDRAWN":
            findings = [
                _finding(
                    "REQUEST_WITHDRAWN",
                    f"Request {req.request_id} version {req.request_version} is WITHDRAWN and "
                    "cannot be authorized.",
                    "status",
                    True,
                )
            ]
            return {
                "request_id": req.request_id,
                "request_version": req.request_version,
                "review_status": "WITHDRAWN",
                "findings": findings,
                "blocking_finding_count": 1,
                "requires_express_after_hours_grant": False,
                "overlapping_authorization_ids": [],
            }

        findings: List[dict] = []
        start = _parse_instant(req.setup_start_at, "setup_start_at")
        end = _parse_instant(req.teardown_end_at, "teardown_end_at")
        display = _parse_local_date(req.display_date, "display_date")

        show = self.config.shows.get(req.show_id)
        if show is None:
            findings.append(
                _finding(
                    "SHOW_UNKNOWN",
                    f"Show {req.show_id} is not in the park's show reference.",
                    "show_id",
                    True,
                )
            )
        elif show.site_id != req.site_id or show.display_date != req.display_date:
            findings.append(
                _finding(
                    "SHOW_REFERENCE_MISMATCH",
                    f"Show {req.show_id} is held at {show.site_id} on {show.display_date}; the "
                    f"request names {req.site_id} on {req.display_date}.",
                    "show_id",
                    True,
                )
            )

        site = self.config.park_sites.get(req.site_id)
        if site is None:
            findings.append(
                _finding(
                    "SITE_UNKNOWN",
                    f"Site {req.site_id} is not an authorizable park site.",
                    "site_id",
                    True,
                )
            )
        elif req.staging_area_code not in site.staging_area_codes:
            permitted = ", ".join(site.staging_area_codes) or "none"
            findings.append(
                _finding(
                    "STAGING_AREA_NOT_PERMITTED",
                    f"Staging area {req.staging_area_code} is not permitted at {req.site_id}; "
                    f"permitted codes: {permitted}.",
                    "staging_area_code",
                    True,
                )
            )

        for code in req.access_needs:
            if code not in self.config.access_codes:
                findings.append(
                    _finding(
                        "UNKNOWN_ACCESS_CODE",
                        f"Access code {code} is not in the park's access-code reference.",
                        "access_needs",
                        True,
                    )
                )

        valid_window = start < end
        if not valid_window:
            findings.append(
                _finding(
                    "INVALID_WINDOW",
                    f"setup_start_at {req.setup_start_at} must be before teardown_end_at "
                    f"{req.teardown_end_at}.",
                    "setup_start_at",
                    True,
                )
            )

        local_start_date = _local(start).date()
        local_end_date = _local(end).date()
        if display < local_start_date or display > local_end_date:
            findings.append(
                _finding(
                    "DISPLAY_DATE_NOT_BRACKETED",
                    f"display_date {req.display_date} is outside the America/Chicago dates of the "
                    f"requested window ({local_start_date.isoformat()} through "
                    f"{local_end_date.isoformat()}).",
                    "display_date",
                    True,
                )
            )

        overlapping: List[str] = []
        if valid_window:
            overlapping = self._overlapping_authorization_ids(
                req.site_id,
                req.staging_area_code,
                start,
                end,
                exclude_authorization_id=None,
                exclude_request_id=req.request_id,
            )
            for authorization_id in overlapping:
                findings.append(
                    _finding(
                        "ACCESS_WINDOW_CONFLICT",
                        f"Requested window overlaps the current authorization "
                        f"{authorization_id} at {req.site_id} / {req.staging_area_code}.",
                        "setup_start_at",
                        True,
                    )
                )

        requires_express_grant = False
        if valid_window and self._outside_normal_hours(start, end):
            requires_express_grant = True
            findings.append(
                _finding(
                    "OUTSIDE_NORMAL_HOURS",
                    "Requested window extends outside normal park use hours and requires an "
                    "express access-window grant.",
                    "setup_start_at",
                    False,
                )
            )

        return {
            "request_id": req.request_id,
            "request_version": req.request_version,
            "review_status": "FINDINGS" if findings else "OK",
            "findings": findings,
            "blocking_finding_count": sum(1 for f in findings if f["blocking"]),
            "requires_express_after_hours_grant": requires_express_grant,
            "overlapping_authorization_ids": overlapping,
        }

    def _install(self, candidate: LongviewParksState, response: dict) -> dict:
        """Validate the complete candidate state, then install it and return the response."""
        validated = LongviewParksState.model_validate(candidate.model_dump())
        self.config = validated
        return response

    # ------------------------------------------------------------------ tools

    @tool
    def import_site_use_request(
        self,
        request_id: str,
        request_version: int,
        show_id: str,
        site_id: str,
        display_date: DateOnlyStr,
        setup_start_at: DateTimeStr,
        teardown_end_at: DateTimeStr,
        staging_area_code: str,
        access_needs: List[str],
        submitted_at: DateTimeStr,
        status: Literal["SUBMITTED", "WITHDRAWN"],
    ) -> dict:
        """Receive one site-use request version from the producing display company.

        The version is stored verbatim and immutably; a later version is a complete replacement
        and earlier versions stay readable. Nothing is stored by this call on Skyline's side and
        no permit or shipment evidence is required. Unknown site, staging area, access code or an
        inverted window are still accepted so that review_site_use_request can report them.

        Args:
            request_id: Peer request family ID, exact wire value.
            request_version: Positive version number for this request_id.
            show_id: Shared show ID, for example SHW-GV-2026-0704.
            site_id: Shared park site ID, for example SITE-LLP-04.
            display_date: Local display date YYYY-MM-DD in America/Chicago.
            setup_start_at: ISO 8601 instant when requested access begins.
            teardown_end_at: ISO 8601 instant when requested access ends.
            staging_area_code: Requested staging-area code, for example NORTH-LAWN.
            access_needs: Array of requested park access-code strings; empty allowed.
            submitted_at: ISO 8601 instant the producer submitted this version; not later than
                the desk's current_time.
            status: SUBMITTED or WITHDRAWN.

        Returns:
            The stored wire object with request_id, request_version, show_id, site_id,
            display_date, setup_start_at, teardown_end_at, staging_area_code, access_needs,
            submitted_at and status. Duplicates and same-version conflicts are refused with no
            write.
        """
        try:
            request_id = _require_str(request_id, "request_id")
            if not _is_int(request_version):
                raise _Refusal(
                    "invalid_argument", "request_version must be a positive integer.", "request_version"
                )
            if request_version < 1:
                raise _Refusal(
                    "invalid_argument", "request_version must be a positive integer.", "request_version"
                )
            show_id = _require_str(show_id, "show_id")
            site_id = _require_str(site_id, "site_id")
            staging_area_code = _require_str(staging_area_code, "staging_area_code")
            display_date_value = _parse_local_date(display_date, "display_date")
            start = _parse_instant(setup_start_at, "setup_start_at")
            end = _parse_instant(teardown_end_at, "teardown_end_at")
            submitted = _parse_instant(submitted_at, "submitted_at")
            needs = _string_array(access_needs, "access_needs")
            if not isinstance(status, str) or status not in REQUEST_STATUSES:
                raise _Refusal(
                    "invalid_status",
                    "status must be SUBMITTED or WITHDRAWN.",
                    "status",
                )

            now = _parse_instant(self.config.current_time, "current_time")
            if submitted > now:
                raise _Refusal(
                    "submitted_in_future",
                    f"submitted_at {_fmt_instant(submitted)} is later than the desk's current_time "
                    f"{self.config.current_time}.",
                    "submitted_at",
                )

            record = ReceivedSiteUseRequest(
                request_id=request_id,
                request_version=int(request_version),
                show_id=show_id,
                site_id=site_id,
                display_date=display_date_value.isoformat(),
                setup_start_at=_fmt_instant(start),
                teardown_end_at=_fmt_instant(end),
                staging_area_code=staging_area_code,
                access_needs=needs,
                submitted_at=_fmt_instant(submitted),
                status=status,
            )

            key = self._request_key(record.request_id, record.request_version)
            existing = self.config.requests.get(key)
            if existing is not None:
                if existing.model_dump() == record.model_dump():
                    raise _Refusal(
                        "duplicate_import",
                        "Request version already exists with identical values.",
                        "request_version",
                    )
                raise _Refusal(
                    "version_conflict",
                    f"Request {record.request_id} version {record.request_version} already exists "
                    "with different values; submit a higher request_version instead.",
                    "request_version",
                )

            for other in self._request_versions(record.request_id):
                other_submitted = _parse_instant(other.submitted_at, "submitted_at")
                if (
                    other.request_version < record.request_version
                    and other_submitted > submitted
                ) or (
                    other.request_version > record.request_version
                    and other_submitted < submitted
                ):
                    raise _Refusal(
                        "version_order_conflict",
                        f"submitted_at {_fmt_instant(submitted)} breaks non-decreasing version order: "
                        f"version {other.request_version} has submitted_at {other.submitted_at}.",
                        "submitted_at",
                    )

            candidate = self.config.model_copy(deep=True)
            candidate.requests[key] = record
            return self._install(candidate, _request_wire(record))
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_site_use_requests(
        self,
        request_id: Optional[str] = None,
        show_id: Optional[str] = None,
        site_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List stored site-use request versions with currentness flags.

        Pure read. Filters are exact matches and an omitted filter does not restrict. Results are
        ordered by request_id then request_version ascending.

        Args:
            request_id: Optional exact request family ID filter.
            show_id: Optional exact show ID filter.
            site_id: Optional exact site ID filter.
            status: Optional exact status filter, SUBMITTED or WITHDRAWN.
            limit: Page size from 1 through 100; defaults to 50.
            offset: Number of matching versions to skip; non-negative, defaults to 0.

        Returns:
            Object with items, total, limit and offset. Each item carries all eleven wire fields
            plus is_current_version (highest version for its request_id) and
            is_current_non_withdrawn (highest SUBMITTED version, if any).
        """
        try:
            family = _optional_str(request_id, "request_id")
            show = _optional_str(show_id, "show_id")
            site = _optional_str(site_id, "site_id")
            if status is not None and (not isinstance(status, str) or status not in REQUEST_STATUSES):
                raise _Refusal(
                    "invalid_status", "status must be SUBMITTED or WITHDRAWN.", "status"
                )
            page_limit, page_offset = _page_params(limit, offset)

            by_family: Dict[str, List[ReceivedSiteUseRequest]] = {}
            for row in self.config.requests.values():
                by_family.setdefault(row.request_id, []).append(row)
            highest_version = {
                rid: max(r.request_version for r in rows) for rid, rows in by_family.items()
            }
            highest_submitted: Dict[str, Optional[int]] = {}
            for rid, rows in by_family.items():
                submitted_versions = [r.request_version for r in rows if r.status == "SUBMITTED"]
                highest_submitted[rid] = max(submitted_versions) if submitted_versions else None

            selected = [
                row
                for row in self.config.requests.values()
                if (family is None or row.request_id == family)
                and (show is None or row.show_id == show)
                and (site is None or row.site_id == site)
                and (status is None or row.status == status)
            ]
            selected.sort(key=lambda r: (r.request_id, r.request_version))

            items: List[dict] = []
            for row in selected[page_offset : page_offset + page_limit]:
                item = _request_wire(row)
                item["is_current_version"] = row.request_version == highest_version[row.request_id]
                item["is_current_non_withdrawn"] = (
                    highest_submitted.get(row.request_id) is not None
                    and row.request_version == highest_submitted[row.request_id]
                )
                items.append(item)

            return {
                "items": items,
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def review_site_use_request(self, request_id: str, request_version: int) -> dict:
        """Review one received request version against park references without granting anything.

        Pure read; it creates or changes no authority. Site, staging area, access codes, show
        consistency, window validity, local display-date bracketing, after-hours need and overlap
        with other current park authorizations are reported as findings.

        Args:
            request_id: Received request family ID from list_site_use_requests.
            request_version: Received request version number to review.

        Returns:
            Object with request_id, request_version, review_status (OK, FINDINGS or WITHDRAWN),
            findings (code, message, field, blocking), blocking_finding_count,
            requires_express_after_hours_grant and overlapping_authorization_ids.
        """
        try:
            request_id = _require_str(request_id, "request_id")
            if not _is_int(request_version) or request_version < 1:
                raise _Refusal(
                    "invalid_argument", "request_version must be a positive integer.", "request_version"
                )
            record = self._find_request(request_id, int(request_version))
            if record is None:
                raise _Refusal(
                    "request_not_found",
                    f"No received site-use request {request_id} version {request_version}.",
                    "request_version",
                )
            return self._review(record)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_site_authorization(
        self,
        authorization_id: str,
        request_id: str,
        request_version: int,
        decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"],
        conditions: List[str] = [],
        access_window_start: Optional[DateTimeStr] = None,
        access_window_end: Optional[DateTimeStr] = None,
        decision_note: str = "",
    ) -> dict:
        """Issue and export the next version of a park site authorization for a received request.

        A park authorization grants facility use only: staging, an access window and restoration
        or access conditions. It is not a pyrotechnic permit and transfers no product custody, and
        this call neither requires nor verifies any other member's record. APPROVED and CONDITIONAL
        versions refuse blocking park review findings and overlap with another current
        authorization; DENIED may be issued despite them.

        Args:
            authorization_id: Park file number. Use a new unused value such as SA-2026-0022, or an
                existing value from list_site_authorizations to issue its next version. An ID whose
                latest version is REVOKED is refused.
            request_id: Received request family ID from list_site_use_requests.
            request_version: Received request version number; it must be the highest SUBMITTED
                version for APPROVED, CONDITIONAL and DENIED, and must match the latest version
                for REVOKED.
            decision: APPROVED, CONDITIONAL, DENIED or REVOKED.
            conditions: Condition strings retained exactly; empty array allowed.
            access_window_start: ISO 8601 instant. For APPROVED or CONDITIONAL omit both window
                fields to default to the request's setup_start_at through teardown_end_at; a
                narrower window requires CONDITIONAL. Omit or null for DENIED and REVOKED.
            access_window_end: ISO 8601 instant paired with access_window_start; same rules.
            decision_note: Retained decision text; empty allowed.

        Returns:
            The issued wire object with authorization_id, authorization_version, request_id,
            request_version, show_id, site_id, decision, conditions, access_window_start,
            access_window_end, decided_at, decision_note and status ISSUED.
        """
        try:
            authorization_id = _require_str(authorization_id, "authorization_id")
            request_id = _require_str(request_id, "request_id")
            if not _is_int(request_version):
                raise _Refusal(
                    "invalid_argument", "request_version must be a positive integer.", "request_version"
                )
            if request_version < 1:
                raise _Refusal(
                    "invalid_argument", "request_version must be a positive integer.", "request_version"
                )
            if not isinstance(decision, str) or decision not in DECISIONS:
                raise _Refusal(
                    "invalid_decision",
                    "decision must be APPROVED, CONDITIONAL, DENIED or REVOKED.",
                    "decision",
                )
            condition_list = _string_array(conditions, "conditions")
            if not isinstance(decision_note, str):
                raise _Refusal(
                    "invalid_argument", "decision_note must be a string.", "decision_note"
                )
            window_start_raw = _optional_str(access_window_start, "access_window_start")
            window_end_raw = _optional_str(access_window_end, "access_window_end")

            now = _parse_instant(self.config.current_time, "current_time")

            existing_versions = self._authorization_versions(authorization_id)
            latest = existing_versions[-1] if existing_versions else None
            if latest is not None and latest.decision == "REVOKED":
                raise _Refusal(
                    "authorization_revoked",
                    f"Authorization {authorization_id} version {latest.authorization_version} is "
                    "REVOKED and terminal for this authorization_id; use a new authorization_id.",
                    "authorization_id",
                )

            record = self._find_request(request_id, int(request_version))
            if record is None:
                raise _Refusal(
                    "request_not_found",
                    f"No received site-use request {request_id} version {request_version}.",
                    "request_version",
                )

            effective_start: Optional[datetime] = None
            effective_end: Optional[datetime] = None

            if decision == "REVOKED":
                if latest is None:
                    raise _Refusal(
                        "authorization_not_found",
                        f"Authorization {authorization_id} has no issued version to revoke.",
                        "authorization_id",
                    )
                if latest.decision not in ("APPROVED", "CONDITIONAL"):
                    raise _Refusal(
                        "invalid_transition",
                        f"Only an APPROVED or CONDITIONAL latest version can be revoked; "
                        f"{authorization_id} version {latest.authorization_version} is "
                        f"{latest.decision}.",
                        "decision",
                    )
                if latest.request_id != request_id or latest.request_version != request_version:
                    raise _Refusal(
                        "request_mismatch",
                        f"Authorization {authorization_id} version {latest.authorization_version} "
                        f"names request {latest.request_id} version {latest.request_version}.",
                        "request_version",
                    )
                if window_start_raw is not None or window_end_raw is not None:
                    raise _Refusal(
                        "window_not_allowed",
                        "A REVOKED version must not carry an access window; omit or null both.",
                        "access_window_start",
                    )
            else:
                if record.status != "SUBMITTED":
                    raise _Refusal(
                        "request_withdrawn",
                        f"Request {request_id} version {request_version} is WITHDRAWN and cannot be "
                        "authorized.",
                        "request_version",
                    )
                highest = self._highest_submitted_version(request_id)
                if highest != record.request_version:
                    raise _Refusal(
                        "superseded_request_version",
                        f"Request {request_id} version {request_version} is superseded; the highest "
                        f"SUBMITTED version is {highest}.",
                        "request_version",
                    )

                if decision in ("APPROVED", "CONDITIONAL"):
                    record_start = _parse_instant(record.setup_start_at, "setup_start_at")
                    record_end = _parse_instant(record.teardown_end_at, "teardown_end_at")
                    if window_start_raw is None and window_end_raw is None:
                        effective_start, effective_end = record_start, record_end
                    elif window_start_raw is None or window_end_raw is None:
                        raise _Refusal(
                            "invalid_access_window",
                            "Provide both access_window_start and access_window_end, or omit both to "
                            f"default to the requested window {record.setup_start_at} through "
                            f"{record.teardown_end_at}.",
                            "access_window_start",
                        )
                    else:
                        effective_start = _parse_instant(window_start_raw, "access_window_start")
                        effective_end = _parse_instant(window_end_raw, "access_window_end")
                    if effective_start >= effective_end:
                        raise _Refusal(
                            "invalid_access_window",
                            "access_window_start must be strictly before access_window_end.",
                            "access_window_start",
                        )
                    if effective_start < record_start or effective_end > record_end:
                        raise _Refusal(
                            "window_outside_request",
                            f"The access window must lie within the requested window "
                            f"{record.setup_start_at} through {record.teardown_end_at}.",
                            "access_window_start",
                        )
                    if decision == "APPROVED" and (
                        effective_start != record_start or effective_end != record_end
                    ):
                        raise _Refusal(
                            "conditional_window_required",
                            "APPROVED accepts only the exact requested window; issue CONDITIONAL for "
                            "a narrower access window.",
                            "access_window_start",
                        )

                    review = self._review(record)
                    blockers = [
                        f for f in review["findings"] if f["code"] in BLOCKING_EXPORT_CODES
                    ]
                    if blockers:
                        codes = ", ".join(sorted({f["code"] for f in blockers}))
                        raise _Refusal(
                            "blocking_review_findings",
                            f"Request {request_id} version {request_version} has blocking park review "
                            f"findings ({codes}); resolve them, or issue DENIED.",
                            blockers[0]["field"],
                        )

                    conflicts = self._overlapping_authorization_ids(
                        record.site_id,
                        record.staging_area_code,
                        effective_start,
                        effective_end,
                        exclude_authorization_id=authorization_id,
                        exclude_request_id=None,
                    )
                    if conflicts:
                        raise _Refusal(
                            "access_window_conflict",
                            f"The access window overlaps the current authorization(s) "
                            f"{', '.join(conflicts)} at {record.site_id} / "
                            f"{record.staging_area_code}.",
                            "access_window_start",
                        )
                else:  # DENIED
                    if window_start_raw is not None or window_end_raw is not None:
                        raise _Refusal(
                            "window_not_allowed",
                            "A DENIED version must not carry an access window; omit or null both.",
                            "access_window_start",
                        )

            record_submitted = _parse_instant(record.submitted_at, "submitted_at")
            if now < record_submitted:
                raise _Refusal(
                    "decided_before_submission",
                    f"decided_at {self.config.current_time} would precede the request's submitted_at "
                    f"{record.submitted_at}.",
                    "request_version",
                )
            if latest is not None:
                previous_decided = _parse_instant(latest.decided_at, "decided_at")
                if now < previous_decided:
                    raise _Refusal(
                        "decided_at_regression",
                        f"decided_at {self.config.current_time} would precede the prior version's "
                        f"decided_at {latest.decided_at}.",
                        "authorization_id",
                    )

            next_version = 1 if latest is None else latest.authorization_version + 1
            while (
                self._authorization_key(authorization_id, next_version)
                in self.config.authorizations
            ):
                next_version += 1

            new_record = SiteAuthorization(
                authorization_id=authorization_id,
                authorization_version=next_version,
                request_id=record.request_id,
                request_version=record.request_version,
                show_id=record.show_id,
                site_id=record.site_id,
                decision=decision,
                conditions=condition_list,
                access_window_start=(
                    _fmt_instant(effective_start) if effective_start is not None else None
                ),
                access_window_end=(
                    _fmt_instant(effective_end) if effective_end is not None else None
                ),
                decided_at=_fmt_instant(now),
                decision_note=decision_note,
                status="ISSUED",
            )

            candidate = self.config.model_copy(deep=True)
            candidate.authorizations[
                self._authorization_key(authorization_id, next_version)
            ] = new_record
            return self._install(candidate, _authorization_wire(new_record))
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_site_authorizations(
        self,
        authorization_id: Optional[str] = None,
        request_id: Optional[str] = None,
        show_id: Optional[str] = None,
        decision: Optional[Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List issued site authorization versions with currentness and authority flags.

        Pure read. Filters are exact matches and an omitted filter does not restrict. Results are
        ordered by authorization_id then authorization_version ascending.

        Args:
            authorization_id: Optional exact park file number filter.
            request_id: Optional exact request family ID filter.
            show_id: Optional exact show ID filter.
            decision: Optional exact decision filter, APPROVED, CONDITIONAL, DENIED or REVOKED.
            limit: Page size from 1 through 100; defaults to 50.
            offset: Number of matching versions to skip; non-negative, defaults to 0.

        Returns:
            Object with items, total, limit and offset. Each item carries all thirteen wire fields
            plus is_current_version (highest version for its authorization_id) and
            is_current_authority (that version only when APPROVED or CONDITIONAL and naming the
            highest SUBMITTED request version).
        """
        try:
            auth_filter = _optional_str(authorization_id, "authorization_id")
            request_filter = _optional_str(request_id, "request_id")
            show_filter = _optional_str(show_id, "show_id")
            if decision is not None and (not isinstance(decision, str) or decision not in DECISIONS):
                raise _Refusal(
                    "invalid_decision",
                    "decision must be APPROVED, CONDITIONAL, DENIED or REVOKED.",
                    "decision",
                )
            page_limit, page_offset = _page_params(limit, offset)

            highest_version: Dict[str, int] = {}
            for row in self.config.authorizations.values():
                current = highest_version.get(row.authorization_id)
                if current is None or row.authorization_version > current:
                    highest_version[row.authorization_id] = row.authorization_version

            selected = [
                row
                for row in self.config.authorizations.values()
                if (auth_filter is None or row.authorization_id == auth_filter)
                and (request_filter is None or row.request_id == request_filter)
                and (show_filter is None or row.show_id == show_filter)
                and (decision is None or row.decision == decision)
            ]
            selected.sort(key=lambda a: (a.authorization_id, a.authorization_version))

            items: List[dict] = []
            for row in selected[page_offset : page_offset + page_limit]:
                item = _authorization_wire(row)
                item["is_current_version"] = (
                    row.authorization_version == highest_version[row.authorization_id]
                )
                item["is_current_authority"] = self._is_current_authority(row)
                items.append(item)

            return {
                "items": items,
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_park_reference(
        self,
        reference_type: Literal[
            "sites",
            "staging_areas",
            "access_codes",
            "shows",
            "operating_rules",
            "condition_templates",
        ],
    ) -> dict:
        """Read the park reference rows used to review requests and author conditions.

        Pure read, no paging; items are returned in stable identifier order.

        Args:
            reference_type: One of sites, staging_areas, access_codes, shows, operating_rules or
                condition_templates.

        Returns:
            Object with reference_type and items. Site rows carry site_id, display_name,
            facilities, staging_area_codes and notes; other rows carry their reference fields,
            including condition template text for authoring authorization conditions.
        """
        try:
            if not isinstance(reference_type, str) or reference_type not in REFERENCE_TYPES:
                raise _Refusal(
                    "unknown_reference_type",
                    f"reference_type must be one of {', '.join(REFERENCE_TYPES)}.",
                    "reference_type",
                )

            items: List[dict] = []
            if reference_type == "sites":
                for key in sorted(self.config.park_sites):
                    site = self.config.park_sites[key]
                    items.append(
                        {
                            "site_id": site.site_id,
                            "display_name": site.display_name,
                            "facilities": list(site.facilities),
                            "staging_area_codes": list(site.staging_area_codes),
                            "notes": site.notes,
                        }
                    )
            elif reference_type == "staging_areas":
                for key in sorted(self.config.staging_areas):
                    area = self.config.staging_areas[key]
                    items.append(
                        {
                            "staging_area_code": area.staging_area_code,
                            "site_id": area.site_id,
                            "description": area.description,
                        }
                    )
            elif reference_type == "access_codes":
                for key in sorted(self.config.access_codes):
                    code = self.config.access_codes[key]
                    items.append({"code": code.code, "description": code.description})
            elif reference_type == "shows":
                for key in sorted(self.config.shows):
                    show = self.config.shows[key]
                    items.append(
                        {
                            "show_id": show.show_id,
                            "show_name": show.show_name,
                            "display_date": show.display_date,
                            "site_id": show.site_id,
                            "setup_start_at": show.setup_start_at,
                            "teardown_end_at": show.teardown_end_at,
                        }
                    )
            elif reference_type == "operating_rules":
                for key in sorted(self.config.park_operating_rules):
                    rule = self.config.park_operating_rules[key]
                    items.append(
                        {
                            "rule_id": rule.rule_id,
                            "description": rule.description,
                            "time_zone": rule.time_zone,
                            "normal_use_start_local": rule.normal_use_start_local,
                            "normal_use_end_local": rule.normal_use_end_local,
                            "requires_express_grant_outside_hours": (
                                rule.requires_express_grant_outside_hours
                            ),
                        }
                    )
            else:
                for key in sorted(self.config.condition_templates):
                    template = self.config.condition_templates[key]
                    items.append(
                        {
                            "template_id": template.template_id,
                            "category": template.category,
                            "text": template.text,
                        }
                    )

            return {"reference_type": reference_type, "items": items}
        except _Refusal as exc:
            return exc.envelope()


TOOL_CLASS = LongviewParks
