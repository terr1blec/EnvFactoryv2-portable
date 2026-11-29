"""TrailGuide: the park trails coordinator's route and site registry.

Publishes park sites under shared site codes and numbered, supersedable route
versions giving distance in miles, elevation gain in feet, difficulty and typical
walking time. It owns what a route is, never whether it is open.
"""

import math
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

try:  # pragma: no cover - depends on the runtime tz database
    from zoneinfo import ZoneInfo

    _LOCAL_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _LOCAL_TZ = None

ACTOR = "trails_coordinator"

DIFFICULTY_CODES = ("EASY", "MODERATE", "STRENUOUS")
SITE_KINDS = ("TRAILHEAD", "CAMPGROUND")
ROUTE_KINDS = ("LOOP", "OUT_AND_BACK", "POINT_TO_POINT")
VERSION_REASON_CODES = (
    "INITIAL_PUBLICATION",
    "DISTANCE_CORRECTION",
    "ELEVATION_CORRECTION",
    "DIFFICULTY_RECLASSIFICATION",
    "WALKING_TIME_UPDATE",
    "SITE_REASSIGNMENT",
    "ROUTE_REROUTED",
    "ROUTE_RENAME",
)
RETIREMENT_REASON_CODES = (
    "ROUTE_DECOMMISSIONED",
    "TRAIL_REROUTED",
    "DUPLICATE_RECORD",
    "SEASON_ENDED",
)
EVENT_TYPES = (
    "SITE_REGISTERED",
    "SITE_UPDATED",
    "SITE_RETIRED",
    "SITE_REINSTATED",
    "ROUTE_REGISTERED",
    "ROUTE_CORRECTED",
    "DRAFT_CREATED",
    "DRAFT_UPDATED",
    "DRAFT_DISCARDED",
    "VERSION_PUBLISHED",
    "VERSION_SUPERSEDED",
    "ROUTE_RETIRED",
    "ROUTE_REINSTATED",
)

DifficultyCode = Literal["EASY", "MODERATE", "STRENUOUS"]
SiteKind = Literal["TRAILHEAD", "CAMPGROUND"]
RouteKind = Literal["LOOP", "OUT_AND_BACK", "POINT_TO_POINT"]
LifecycleStatus = Literal["ACTIVE", "RETIRED"]
VersionState = Literal["CURRENT", "SUPERSEDED"]
DraftStatus = Literal["OPEN", "PUBLISHED", "DISCARDED"]
VersionReasonCode = Literal[
    "INITIAL_PUBLICATION",
    "DISTANCE_CORRECTION",
    "ELEVATION_CORRECTION",
    "DIFFICULTY_RECLASSIFICATION",
    "WALKING_TIME_UPDATE",
    "SITE_REASSIGNMENT",
    "ROUTE_REROUTED",
    "ROUTE_RENAME",
]
RetirementReasonCode = Literal[
    "ROUTE_DECOMMISSIONED",
    "TRAIL_REROUTED",
    "DUPLICATE_RECORD",
    "SEASON_ENDED",
]
EventType = Literal[
    "SITE_REGISTERED",
    "SITE_UPDATED",
    "SITE_RETIRED",
    "SITE_REINSTATED",
    "ROUTE_REGISTERED",
    "ROUTE_CORRECTED",
    "DRAFT_CREATED",
    "DRAFT_UPDATED",
    "DRAFT_DISCARDED",
    "VERSION_PUBLISHED",
    "VERSION_SUPERSEDED",
    "ROUTE_RETIRED",
    "ROUTE_REINSTATED",
]

SITE_CODE_PATTERN = r"^[A-Z][A-Z0-9_]{2,31}$"
_SITE_CODE_RE = re.compile(SITE_CODE_PATTERN)

_FORBIDDEN_ACCESS_RE = re.compile(
    r"(?i)\b(gates?|closures?|closed|closes|weather|forecast|temperature|storm|thunder|"
    r"rain|snow|parking\s+(?:is|are|full|available|unavailable|limited|status)|"
    r"no\s+parking|gate\s+hours|opening\s+hours)\b"
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _parse_instant(value: str) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _local_string(instant_utc: Optional[str]) -> Optional[str]:
    parsed = _parse_instant(instant_utc) if instant_utc is not None else None
    if parsed is None:
        return None
    if _LOCAL_TZ is not None:
        local = parsed.astimezone(_LOCAL_TZ)
        label = local.tzname() or "ET"
    else:  # pragma: no cover - fallback for a runtime without tz data
        local = parsed.astimezone(timezone(timedelta(hours=-4)))
        label = "EDT"
    return local.strftime("%Y-%m-%d %H:%M ") + label


def _display_minutes(total: int) -> str:
    hours, minutes = divmod(int(total), 60)
    if hours and minutes:
        return "%d h %d min" % (hours, minutes)
    if hours:
        return "%d h" % hours
    return "%d min" % minutes


def _one_decimal(value: float) -> float:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("distance_miles must be a finite number")
    if amount != amount.quantize(Decimal("0.1")):
        raise ValueError("distance_miles must have at most one decimal place")
    return value


def _material_error(
    distance_miles: object,
    elevation_gain_feet: object,
    difficulty_code: object,
    typical_walking_minutes: object,
    route_kind: object,
) -> Optional[dict]:
    if not _is_number(distance_miles) or not math.isfinite(float(distance_miles)):
        return _error(
            "invalid_parameter",
            "distance_miles must be a number in miles.",
            "distance_miles",
        )
    amount = Decimal(str(float(distance_miles)))
    if amount <= 0 or amount > 100:
        return _error(
            "invalid_parameter",
            "distance_miles must be greater than 0 and at most 100.",
            "distance_miles",
        )
    if amount != amount.quantize(Decimal("0.1")):
        return _error(
            "invalid_parameter",
            "distance_miles must have at most one decimal place.",
            "distance_miles",
        )
    if not _is_int(elevation_gain_feet) or int(elevation_gain_feet) < 0:
        return _error(
            "invalid_parameter",
            "elevation_gain_feet must be an integer of 0 or more.",
            "elevation_gain_feet",
        )
    if not isinstance(difficulty_code, str) or difficulty_code not in DIFFICULTY_CODES:
        return _error(
            "invalid_parameter",
            "difficulty_code must be EASY, MODERATE or STRENUOUS.",
            "difficulty_code",
        )
    if not _is_int(typical_walking_minutes) or int(typical_walking_minutes) <= 0:
        return _error(
            "invalid_parameter",
            "typical_walking_minutes must be an integer greater than 0.",
            "typical_walking_minutes",
        )
    if Decimal(int(typical_walking_minutes)) < amount * 12:
        return _error(
            "invalid_parameter",
            "typical_walking_minutes must be at least distance_miles x 12 minutes.",
            "typical_walking_minutes",
        )
    if not isinstance(route_kind, str) or route_kind not in ROUTE_KINDS:
        return _error(
            "invalid_parameter",
            "route_kind must be LOOP, OUT_AND_BACK or POINT_TO_POINT.",
            "route_kind",
        )
    return None


def _access_notes_error(notes: object) -> Optional[dict]:
    if not isinstance(notes, str):
        return _error("invalid_parameter", "access_notes must be a string.", "access_notes")
    if _FORBIDDEN_ACCESS_RE.search(notes):
        return _error(
            "invalid_access_notes",
            "access_notes must describe physical access only; gate hours, parking status, "
            "closure and weather are other members' facts.",
            "access_notes",
        )
    return None


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------
class ParkSite(BaseModel):
    site_code: str = Field(description="Stable shared site code, immutable.")
    site_kind: SiteKind = Field(description="TRAILHEAD or CAMPGROUND.")
    name: str = Field(description="Human-readable site name.")
    park_unit: str = Field(default="", description="Unit or district label.")
    location_description: str = Field(default="", description="Where the site is.")
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    trailhead_elevation_feet: Optional[int] = Field(default=None)
    day_use_area: bool = Field(default=False)
    access_notes: str = Field(default="", description="Physical access only.")
    lifecycle_status: LifecycleStatus = Field(default="ACTIVE")
    retired_at_utc: Optional[str] = Field(default=None)
    retirement_note: Optional[str] = Field(default=None)
    reinstated_at_utc: Optional[str] = Field(default=None)
    created_at_utc: str = Field(description="UTC instant the row was created.")
    updated_at_utc: str = Field(description="UTC instant the row last changed.")


class Route(BaseModel):
    route_reference: str = Field(description="Opaque route identifier, e.g. RTE-000001.")
    route_name: str = Field(description="Published route name.")
    site_code: str = Field(description="Site the route currently departs from.")
    route_kind: RouteKind = Field(description="LOOP, OUT_AND_BACK or POINT_TO_POINT.")
    short_description: str = Field(default="")
    lifecycle_status: LifecycleStatus = Field(default="ACTIVE")
    current_version_number: Optional[int] = Field(default=None)
    retired_at_utc: Optional[str] = Field(default=None)
    retirement_reason_code: Optional[RetirementReasonCode] = Field(default=None)
    retirement_note: Optional[str] = Field(default=None)
    reinstated_at_utc: Optional[str] = Field(default=None)
    created_at_utc: str = Field(description="UTC instant the identity was created.")
    updated_at_utc: str = Field(description="UTC instant the identity last changed.")


class RouteVersion(BaseModel):
    route_reference: str = Field(description="Route this version belongs to.")
    version_number: int = Field(ge=1, description="Monotonic per route, starting at 1.")
    version_state: VersionState = Field(default="CURRENT")
    site_code: str = Field(description="Site this version was published under.")
    distance_miles: float = Field(gt=0, le=100, description="Round-trip distance in miles.")
    elevation_gain_feet: int = Field(ge=0)
    difficulty_code: DifficultyCode = Field(description="EASY, MODERATE or STRENUOUS.")
    typical_walking_minutes: int = Field(gt=0)
    route_kind: RouteKind = Field(description="LOOP, OUT_AND_BACK or POINT_TO_POINT.")
    surface_summary: Optional[str] = Field(default=None)
    season_note: Optional[str] = Field(default=None)
    public_notes: str = Field(default="")
    coordinator_notes: str = Field(default="")
    reason_code: VersionReasonCode = Field(description="Why this version was published.")
    change_summary: str = Field(description="What this version changes.")
    supersedes_version_number: Optional[int] = Field(default=None)
    superseded_by_version_number: Optional[int] = Field(default=None)
    superseded_at_utc: Optional[str] = Field(default=None)
    published_at_utc: str = Field(description="UTC publication instant.")
    published_by: str = Field(default=ACTOR)
    published_from_draft_reference: str = Field(description="Draft consumed by publication.")

    @field_validator("distance_miles")
    @classmethod
    def _check_one_decimal(cls, value: float) -> float:
        return _one_decimal(value)


class RouteVersionDraft(BaseModel):
    draft_reference: str = Field(description="Opaque draft identifier, e.g. DRF-000003.")
    route_reference: str = Field(description="Route the draft will publish for.")
    distance_miles: float = Field(gt=0, le=100)
    elevation_gain_feet: int = Field(ge=0)
    difficulty_code: DifficultyCode
    typical_walking_minutes: int = Field(gt=0)
    route_kind: RouteKind
    route_name: Optional[str] = Field(default=None)
    target_site_code: Optional[str] = Field(default=None)
    surface_summary: Optional[str] = Field(default=None)
    season_note: Optional[str] = Field(default=None)
    public_notes: str = Field(default="")
    coordinator_notes: str = Field(default="")
    staged_by: str = Field(default=ACTOR)
    status: DraftStatus = Field(default="OPEN")
    created_at_utc: str = Field(description="UTC instant the draft was staged.")
    updated_at_utc: str = Field(description="UTC instant the draft last changed.")

    @field_validator("distance_miles")
    @classmethod
    def _check_one_decimal(cls, value: float) -> float:
        return _one_decimal(value)


class RouteEvent(BaseModel):
    event_id: str = Field(description="Opaque event identifier, e.g. EVT-000009.")
    event_type: EventType
    route_reference: Optional[str] = Field(default=None)
    site_code: Optional[str] = Field(default=None)
    version_number: Optional[int] = Field(default=None)
    draft_reference: Optional[str] = Field(default=None)
    occurred_at_utc: str = Field(description="UTC instant the event occurred.")
    actor: str = Field(default=ACTOR)
    reason_code: Optional[str] = Field(default=None)
    note: str = Field(default="")


def _opening_payload() -> dict:
    slate_created = "2026-05-04T14:10:00Z"
    turkey_created = "2026-05-04T14:12:00Z"
    slate_route_created = "2026-05-11T15:00:00Z"
    slate_published = "2026-05-11T15:20:00Z"
    turkey_route_created = "2026-05-11T15:30:00Z"
    turkey_published = "2026-05-11T15:40:00Z"
    return {
        "current_time": "2026-07-20T13:00:00+00:00",
        "route_seq": 2,
        "draft_seq": 2,
        "event_seq": 8,
        "sites": {
            "SLATE_ROCK": {
                "site_code": "SLATE_ROCK",
                "site_kind": "TRAILHEAD",
                "name": "Slate Rock Trailhead",
                "park_unit": "Blue Ridge Foothills District",
                "location_description": "Gravel lot off the Slate Rock access road.",
                "latitude": 35.612,
                "longitude": -82.704,
                "trailhead_elevation_feet": 3180,
                "day_use_area": False,
                "access_notes": "Gravel lot, room to turn a van.",
                "lifecycle_status": "ACTIVE",
                "retired_at_utc": None,
                "retirement_note": None,
                "reinstated_at_utc": None,
                "created_at_utc": slate_created,
                "updated_at_utc": slate_created,
            },
            "TURKEY_CREEK": {
                "site_code": "TURKEY_CREEK",
                "site_kind": "CAMPGROUND",
                "name": "Turkey Creek Campground day-use area",
                "park_unit": "Blue Ridge Foothills District",
                "location_description": "First right past the campground entrance kiosk.",
                "latitude": 35.655,
                "longitude": -82.758,
                "trailhead_elevation_feet": 2210,
                "day_use_area": True,
                "access_notes": "Paved day-use area beside the creek.",
                "lifecycle_status": "ACTIVE",
                "retired_at_utc": None,
                "retirement_note": None,
                "reinstated_at_utc": None,
                "created_at_utc": turkey_created,
                "updated_at_utc": turkey_created,
            },
        },
        "routes": {
            "RTE-000001": {
                "route_reference": "RTE-000001",
                "route_name": "Slate Rock Trail",
                "site_code": "SLATE_ROCK",
                "route_kind": "OUT_AND_BACK",
                "short_description": "Ridge walk from the Slate Rock trailhead to the rock overlook.",
                "lifecycle_status": "ACTIVE",
                "current_version_number": 1,
                "retired_at_utc": None,
                "retirement_reason_code": None,
                "retirement_note": None,
                "reinstated_at_utc": None,
                "created_at_utc": slate_route_created,
                "updated_at_utc": slate_published,
            },
            "RTE-000002": {
                "route_reference": "RTE-000002",
                "route_name": "Turkey Creek Loop",
                "site_code": "TURKEY_CREEK",
                "route_kind": "LOOP",
                "short_description": "Creek-side loop from the campground day-use area.",
                "lifecycle_status": "ACTIVE",
                "current_version_number": 1,
                "retired_at_utc": None,
                "retirement_reason_code": None,
                "retirement_note": None,
                "reinstated_at_utc": None,
                "created_at_utc": turkey_route_created,
                "updated_at_utc": turkey_published,
            },
        },
        "route_versions": {
            "RTE-000001:1": {
                "route_reference": "RTE-000001",
                "version_number": 1,
                "version_state": "CURRENT",
                "site_code": "SLATE_ROCK",
                "distance_miles": 5.2,
                "elevation_gain_feet": 1150,
                "difficulty_code": "MODERATE",
                "typical_walking_minutes": 195,
                "route_kind": "OUT_AND_BACK",
                "surface_summary": "packed dirt, rock ledge",
                "season_note": None,
                "public_notes": "Water available at the trailhead seasonally.",
                "coordinator_notes": "",
                "reason_code": "INITIAL_PUBLICATION",
                "change_summary": "Initial publication of the Slate Rock Trail route.",
                "supersedes_version_number": None,
                "superseded_by_version_number": None,
                "superseded_at_utc": None,
                "published_at_utc": slate_published,
                "published_by": ACTOR,
                "published_from_draft_reference": "DRF-000001",
            },
            "RTE-000002:1": {
                "route_reference": "RTE-000002",
                "version_number": 1,
                "version_state": "CURRENT",
                "site_code": "TURKEY_CREEK",
                "distance_miles": 4.4,
                "elevation_gain_feet": 640,
                "difficulty_code": "EASY",
                "typical_walking_minutes": 160,
                "route_kind": "LOOP",
                "surface_summary": "creek-side path, packed dirt",
                "season_note": None,
                "public_notes": "Day-use area is the loop trailhead.",
                "coordinator_notes": "",
                "reason_code": "INITIAL_PUBLICATION",
                "change_summary": "Initial publication of the Turkey Creek Loop route.",
                "supersedes_version_number": None,
                "superseded_by_version_number": None,
                "superseded_at_utc": None,
                "published_at_utc": turkey_published,
                "published_by": ACTOR,
                "published_from_draft_reference": "DRF-000002",
            },
        },
        "drafts": {
            "DRF-000001": {
                "draft_reference": "DRF-000001",
                "route_reference": "RTE-000001",
                "distance_miles": 5.2,
                "elevation_gain_feet": 1150,
                "difficulty_code": "MODERATE",
                "typical_walking_minutes": 195,
                "route_kind": "OUT_AND_BACK",
                "route_name": None,
                "target_site_code": None,
                "surface_summary": "packed dirt, rock ledge",
                "season_note": None,
                "public_notes": "Water available at the trailhead seasonally.",
                "coordinator_notes": "",
                "staged_by": ACTOR,
                "status": "PUBLISHED",
                "created_at_utc": slate_route_created,
                "updated_at_utc": slate_published,
            },
            "DRF-000002": {
                "draft_reference": "DRF-000002",
                "route_reference": "RTE-000002",
                "distance_miles": 4.4,
                "elevation_gain_feet": 640,
                "difficulty_code": "EASY",
                "typical_walking_minutes": 160,
                "route_kind": "LOOP",
                "route_name": None,
                "target_site_code": None,
                "surface_summary": "creek-side path, packed dirt",
                "season_note": None,
                "public_notes": "Day-use area is the loop trailhead.",
                "coordinator_notes": "",
                "staged_by": ACTOR,
                "status": "PUBLISHED",
                "created_at_utc": turkey_route_created,
                "updated_at_utc": turkey_published,
            },
        },
        "route_events": {
            "EVT-000001": {
                "event_id": "EVT-000001",
                "event_type": "SITE_REGISTERED",
                "route_reference": None,
                "site_code": "SLATE_ROCK",
                "version_number": None,
                "draft_reference": None,
                "occurred_at_utc": slate_created,
                "actor": ACTOR,
                "reason_code": None,
                "note": "Registered Slate Rock Trailhead under shared code SLATE_ROCK.",
            },
            "EVT-000002": {
                "event_id": "EVT-000002",
                "event_type": "SITE_REGISTERED",
                "route_reference": None,
                "site_code": "TURKEY_CREEK",
                "version_number": None,
                "draft_reference": None,
                "occurred_at_utc": turkey_created,
                "actor": ACTOR,
                "reason_code": None,
                "note": "Registered Turkey Creek Campground day-use area under shared code TURKEY_CREEK.",
            },
            "EVT-000003": {
                "event_id": "EVT-000003",
                "event_type": "ROUTE_REGISTERED",
                "route_reference": "RTE-000001",
                "site_code": "SLATE_ROCK",
                "version_number": None,
                "draft_reference": None,
                "occurred_at_utc": slate_route_created,
                "actor": ACTOR,
                "reason_code": None,
                "note": "Registered route identity Slate Rock Trail.",
            },
            "EVT-000004": {
                "event_id": "EVT-000004",
                "event_type": "DRAFT_CREATED",
                "route_reference": "RTE-000001",
                "site_code": "SLATE_ROCK",
                "version_number": None,
                "draft_reference": "DRF-000001",
                "occurred_at_utc": slate_route_created,
                "actor": ACTOR,
                "reason_code": None,
                "note": "Staged the initial Slate Rock Trail facts.",
            },
            "EVT-000005": {
                "event_id": "EVT-000005",
                "event_type": "VERSION_PUBLISHED",
                "route_reference": "RTE-000001",
                "site_code": "SLATE_ROCK",
                "version_number": 1,
                "draft_reference": "DRF-000001",
                "occurred_at_utc": slate_published,
                "actor": ACTOR,
                "reason_code": "INITIAL_PUBLICATION",
                "note": "Initial publication of the Slate Rock Trail route.",
            },
            "EVT-000006": {
                "event_id": "EVT-000006",
                "event_type": "ROUTE_REGISTERED",
                "route_reference": "RTE-000002",
                "site_code": "TURKEY_CREEK",
                "version_number": None,
                "draft_reference": None,
                "occurred_at_utc": turkey_route_created,
                "actor": ACTOR,
                "reason_code": None,
                "note": "Registered route identity Turkey Creek Loop.",
            },
            "EVT-000007": {
                "event_id": "EVT-000007",
                "event_type": "DRAFT_CREATED",
                "route_reference": "RTE-000002",
                "site_code": "TURKEY_CREEK",
                "version_number": None,
                "draft_reference": "DRF-000002",
                "occurred_at_utc": turkey_route_created,
                "actor": ACTOR,
                "reason_code": None,
                "note": "Staged the initial Turkey Creek Loop facts.",
            },
            "EVT-000008": {
                "event_id": "EVT-000008",
                "event_type": "VERSION_PUBLISHED",
                "route_reference": "RTE-000002",
                "site_code": "TURKEY_CREEK",
                "version_number": 1,
                "draft_reference": "DRF-000002",
                "occurred_at_utc": turkey_published,
                "actor": ACTOR,
                "reason_code": "INITIAL_PUBLICATION",
                "note": "Initial publication of the Turkey Creek Loop route.",
            },
        },
    }


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T13:00:00+00:00",
        description="Runtime clock as a UTC ISO 8601 instant.",
    )
    sites: Dict[str, ParkSite] = Field(default_factory=dict)
    routes: Dict[str, Route] = Field(default_factory=dict)
    route_versions: Dict[str, RouteVersion] = Field(default_factory=dict)
    drafts: Dict[str, RouteVersionDraft] = Field(default_factory=dict)
    route_events: Dict[str, RouteEvent] = Field(default_factory=dict)
    route_seq: int = Field(default=0, ge=0)
    draft_seq: int = Field(default=0, ge=0)
    event_seq: int = Field(default=0, ge=0)


AUTHORING_POLICY = {
    "seed": ["/sites", "/routes", "/route_versions", "/drafts", "/route_events"],
    "advance": [],
    "protected": [],
    "collections": {
        "/sites": {"key": "site_code"},
        "/routes": {
            "key": "route_reference",
            "counter": "/route_seq",
            "counter_prefix": "RTE-",
            "counter_offset": 0,
        },
        "/drafts": {
            "key": "draft_reference",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-",
            "counter_offset": 0,
        },
        "/route_events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_offset": 0,
        },
    },
}

_IMMUTABLE_VERSION_FIELDS = (
    "route_reference",
    "version_number",
    "site_code",
    "distance_miles",
    "elevation_gain_feet",
    "difficulty_code",
    "typical_walking_minutes",
    "route_kind",
    "reason_code",
    "change_summary",
    "published_at_utc",
    "published_from_draft_reference",
    "supersedes_version_number",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits (path permissions are the host's)."""
    sites = after.get("sites") or {}
    routes = after.get("routes") or {}
    versions = after.get("route_versions") or {}
    drafts = after.get("drafts") or {}
    events = after.get("route_events") or {}
    before_versions = before.get("route_versions") or {}
    before_events = before.get("route_events") or {}

    for code, site in sites.items():
        if site.get("site_code") != code:
            raise ValueError(
                "site row %r: field site_code must equal the collection key %r." % (code, code)
            )

    for code, previous_site in (before.get("sites") or {}).items():
        current_site = sites.get(code)
        if current_site is None:
            continue
        if current_site.get("site_kind") != previous_site.get("site_kind"):
            raise ValueError(
                "site %s: field site_kind is immutable (%r -> %r); register a new site "
                "instead."
                % (code, previous_site.get("site_kind"), current_site.get("site_kind"))
            )

    for ref, route in routes.items():
        if route.get("route_reference") != ref:
            raise ValueError(
                "route row %r: field route_reference must equal the collection key %r."
                % (ref, ref)
            )
        site = sites.get(route.get("site_code"))
        if site is None:
            raise ValueError(
                "route %s: site_code %r is not a registered site; register the site first "
                "(SLATE_ROCK and TURKEY_CREEK exist)." % (ref, route.get("site_code"))
            )
        if route.get("lifecycle_status") == "ACTIVE" and site.get("lifecycle_status") != "ACTIVE":
            raise ValueError(
                "route %s: an ACTIVE route needs an ACTIVE site, but site %s is RETIRED; "
                "reinstate the site or retire the route." % (ref, site.get("site_code"))
            )
        numbers = sorted(
            int(version.get("version_number"))
            for version in versions.values()
            if version.get("route_reference") == ref
        )
        current = route.get("current_version_number")
        if numbers and current != numbers[-1]:
            raise ValueError(
                "route %s: current_version_number %r must equal the highest published "
                "version %d." % (ref, current, numbers[-1])
            )
        if not numbers and current is not None:
            raise ValueError(
                "route %s: current_version_number %r has no published version row; expected null."
                % (ref, current)
            )
        if current is not None:
            row = versions.get("%s:%d" % (ref, current))
            if row is None:
                raise ValueError(
                    "route %s: no version row keyed %r for current_version_number %r."
                    % (ref, "%s:%d" % (ref, current), current)
                )
            if row.get("version_state") != "CURRENT":
                raise ValueError(
                    "route %s: current version %d must have version_state CURRENT, not %r."
                    % (ref, current, row.get("version_state"))
                )

    for key, version in versions.items():
        ref = version.get("route_reference")
        if ref not in routes:
            raise ValueError(
                "version %s: route_reference %r is not a registered route." % (key, ref)
            )
        if version.get("site_code") not in sites:
            raise ValueError(
                "version %s: site_code %r is not a registered site." % (key, version.get("site_code"))
            )
        if key != "%s:%d" % (ref, int(version.get("version_number") or 0)):
            raise ValueError(
                "version %s: collection key must be '<route_reference>:<version_number>'." % key
            )
        previous = before_versions.get(key)
        if previous is not None:
            for name in _IMMUTABLE_VERSION_FIELDS:
                if previous.get(name) != version.get(name):
                    raise ValueError(
                        "version %s: published field %s is immutable (%r -> %r); publish a new "
                        "version instead." % (key, name, previous.get(name), version.get(name))
                    )

    open_by_route: Dict[str, str] = {}
    for key, draft in drafts.items():
        if draft.get("draft_reference") != key:
            raise ValueError(
                "draft row %r: field draft_reference must equal the collection key %r." % (key, key)
            )
        ref = draft.get("route_reference")
        if ref not in routes:
            raise ValueError(
                "draft %s: route_reference %r is not a registered route." % (key, ref)
            )
        target = draft.get("target_site_code")
        if target is not None and target not in sites:
            raise ValueError(
                "draft %s: target_site_code %r is not a registered site." % (key, target)
            )
        if draft.get("status") == "OPEN":
            if ref in open_by_route:
                raise ValueError(
                    "draft %s: route %s already has the open draft %s; each route has at most "
                    "one open draft." % (key, ref, open_by_route[ref])
                )
            open_by_route[ref] = key

    for key, event in events.items():
        if event.get("event_id") != key:
            raise ValueError(
                "event row %r: field event_id must equal the collection key %r." % (key, key)
            )
        previous = before_events.get(key)
        if previous is not None and previous != event:
            raise ValueError(
                "event %s: audit rows are append-only and cannot be edited." % key
            )


class TrailGuide:
    """The park trails coordinator's route and site registry."""

    def __init__(self, config: dict):
        payload = _opening_payload()
        if config:
            payload.update(config)
        self.config = MainModel(**payload)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    @staticmethod
    def _suffixes(keys, prefix: str) -> List[int]:
        found = []
        for key in keys:
            if isinstance(key, str) and key.startswith(prefix):
                tail = key[len(prefix) :]
                if tail.isdigit():
                    found.append(int(tail))
        return found

    @classmethod
    def _allocate(cls, keys, prefix: str, counter: int) -> int:
        taken = cls._suffixes(keys, prefix)
        number = max([counter] + taken) if taken else counter
        if number < 1:
            number = 1
        while number in taken:
            number += 1
        return number

    def _next_route_reference(self) -> str:
        number = self._allocate(list(self.config.routes), "RTE-", self.config.route_seq)
        self.config.route_seq = number
        return "RTE-%06d" % number

    def _next_draft_reference(self) -> str:
        number = self._allocate(list(self.config.drafts), "DRF-", self.config.draft_seq)
        self.config.draft_seq = number
        return "DRF-%06d" % number

    def _next_event_id(self) -> str:
        number = self._allocate(
            list(self.config.route_events), "EVT-", self.config.event_seq
        )
        self.config.event_seq = number
        return "EVT-%06d" % number

    def _append_event(
        self,
        event_type: str,
        route_reference: Optional[str] = None,
        site_code: Optional[str] = None,
        version_number: Optional[int] = None,
        draft_reference: Optional[str] = None,
        reason_code: Optional[str] = None,
        note: str = "",
    ) -> RouteEvent:
        event = RouteEvent(
            event_id=self._next_event_id(),
            event_type=event_type,
            route_reference=route_reference,
            site_code=site_code,
            version_number=version_number,
            draft_reference=draft_reference,
            occurred_at_utc=self._now(),
            actor=ACTOR,
            reason_code=reason_code,
            note=note,
        )
        self.config.route_events[event.event_id] = event
        return event

    def _site_row(self, site: ParkSite) -> dict:
        return {
            "site_code": site.site_code,
            "site_kind": site.site_kind,
            "name": site.name,
            "park_unit": site.park_unit,
            "location_description": site.location_description,
            "latitude": site.latitude,
            "longitude": site.longitude,
            "trailhead_elevation_feet": site.trailhead_elevation_feet,
            "day_use_area": site.day_use_area,
            "access_notes": site.access_notes,
            "lifecycle_status": site.lifecycle_status,
            "retired_at_utc": site.retired_at_utc,
            "retirement_note": site.retirement_note,
            "reinstated_at_utc": site.reinstated_at_utc,
            "created_at_utc": site.created_at_utc,
            "updated_at_utc": site.updated_at_utc,
            "updated_at_local": _local_string(site.updated_at_utc),
        }

    def _current_version(self, route: Route) -> Optional[RouteVersion]:
        if route.current_version_number is None:
            return None
        return self.config.route_versions.get(
            "%s:%d" % (route.route_reference, route.current_version_number)
        )

    def _version_summary(self, version: RouteVersion) -> dict:
        return {
            "version_number": version.version_number,
            "distance_miles": version.distance_miles,
            "elevation_gain_feet": version.elevation_gain_feet,
            "difficulty_code": version.difficulty_code,
            "typical_walking_minutes": version.typical_walking_minutes,
            "typical_walking_display": _display_minutes(version.typical_walking_minutes),
        }

    def _version_row(self, version: RouteVersion, route: Route) -> dict:
        citable = version.version_state == "CURRENT" and route.lifecycle_status == "ACTIVE"
        return {
            "route_reference": version.route_reference,
            "route_name": route.route_name,
            "site_code": version.site_code,
            "version_number": version.version_number,
            "version_state": version.version_state,
            "citable": citable,
            "distance_miles": version.distance_miles,
            "elevation_gain_feet": version.elevation_gain_feet,
            "difficulty_code": version.difficulty_code,
            "typical_walking_minutes": version.typical_walking_minutes,
            "typical_walking_display": _display_minutes(version.typical_walking_minutes),
            "route_kind": version.route_kind,
            "surface_summary": version.surface_summary,
            "season_note": version.season_note,
            "public_notes": version.public_notes,
            "reason_code": version.reason_code,
            "change_summary": version.change_summary,
            "supersedes_version_number": version.supersedes_version_number,
            "superseded_by_version_number": version.superseded_by_version_number,
            "superseded_at_utc": version.superseded_at_utc,
            "published_at_utc": version.published_at_utc,
            "published_at_local": _local_string(version.published_at_utc),
            "published_by": version.published_by,
            "published_from_draft_reference": version.published_from_draft_reference,
        }

    def _route_row(self, route: Route) -> dict:
        site = self.config.sites.get(route.site_code)
        current = self._current_version(route)
        citable = bool(current is not None and route.lifecycle_status == "ACTIVE")
        return {
            "route_reference": route.route_reference,
            "route_name": route.route_name,
            "site_code": route.site_code,
            "site_kind": site.site_kind if site is not None else None,
            "route_kind": route.route_kind,
            "short_description": route.short_description,
            "lifecycle_status": route.lifecycle_status,
            "current_version_number": route.current_version_number,
            "citable": citable,
            "retired_at_utc": route.retired_at_utc,
            "retirement_reason_code": route.retirement_reason_code,
            "retirement_note": route.retirement_note,
            "reinstated_at_utc": route.reinstated_at_utc,
            "created_at_utc": route.created_at_utc,
            "updated_at_utc": route.updated_at_utc,
            "updated_at_local": _local_string(route.updated_at_utc),
            "current_version": self._version_summary(current) if current is not None else None,
        }

    def _open_draft(self, route_reference: str) -> Optional[RouteVersionDraft]:
        for key in sorted(self.config.drafts):
            draft = self.config.drafts[key]
            if draft.route_reference == route_reference and draft.status == "OPEN":
                return draft
        return None

    def _draft_row(self, draft: RouteVersionDraft) -> dict:
        route = self.config.routes.get(draft.route_reference)
        current = route.current_version_number if route is not None else None
        return {
            "draft_reference": draft.draft_reference,
            "route_reference": draft.route_reference,
            "distance_miles": draft.distance_miles,
            "elevation_gain_feet": draft.elevation_gain_feet,
            "difficulty_code": draft.difficulty_code,
            "typical_walking_minutes": draft.typical_walking_minutes,
            "route_kind": draft.route_kind,
            "route_name": draft.route_name,
            "target_site_code": draft.target_site_code,
            "surface_summary": draft.surface_summary,
            "season_note": draft.season_note,
            "public_notes": draft.public_notes,
            "coordinator_notes": draft.coordinator_notes,
            "staged_by": draft.staged_by,
            "created_at_utc": draft.created_at_utc,
            "updated_at_utc": draft.updated_at_utc,
            "updated_at_local": _local_string(draft.updated_at_utc),
            "next_version_number": (current or 0) + 1,
        }

    def _route_versions(self, route_reference: str) -> List[RouteVersion]:
        rows = [
            version
            for version in self.config.route_versions.values()
            if version.route_reference == route_reference
        ]
        rows.sort(key=lambda version: version.version_number, reverse=True)
        return rows

    def _resolve_version(
        self, route: Route, version_number: object
    ) -> "tuple[Optional[RouteVersion], Optional[dict]]":
        if not isinstance(version_number, str):
            return None, _error(
                "invalid_parameter",
                'version_number must be the string "current" or a positive integer written as a string.',
                "version_number",
            )
        text = version_number.strip()
        if text.lower() == "current":
            version = self._current_version(route)
            if version is None:
                return None, _error(
                    "version_not_found",
                    "No version is published for this route yet.",
                    "version_number",
                )
            return version, None
        if not text.isdigit() or int(text) < 1:
            return None, _error(
                "version_not_found",
                "That version number does not exist for this route.",
                "version_number",
            )
        version = self.config.route_versions.get("%s:%d" % (route.route_reference, int(text)))
        if version is None:
            return None, _error(
                "version_not_found",
                "That version number does not exist for this route.",
                "version_number",
            )
        return version, None

    # -- reference data and site reads --------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Return the registry catalogs, unit and clock rules, validation bounds and every site row.

        Pure read with no preconditions. Use the returned codes as the valid values for every
        other parameter and the site codes to key routes and peer records.

        Returns:
            A dict with `units`, `catalogs`, `validation` and `sites` (code, kind, name,
            day-use flag, lifecycle status, active and retired). It never states openness.
        """
        sites = [
            {
                "site_code": site.site_code,
                "site_kind": site.site_kind,
                "name": site.name,
                "day_use_area": site.day_use_area,
                "lifecycle_status": site.lifecycle_status,
            }
            for site in sorted(self.config.sites.values(), key=lambda row: row.site_code)
        ]
        return {
            "units": {
                "distance": "miles, at most one decimal",
                "elevation_gain": "feet, integer",
                "typical_walking_time": "minutes, integer, displayed as h/min",
                "clock": "stored UTC; human-facing times America/New_York local (EDT, UTC-4 in July 2026)",
            },
            "catalogs": {
                "difficulty_code": list(DIFFICULTY_CODES),
                "site_kind": list(SITE_KINDS),
                "route_kind": list(ROUTE_KINDS),
                "version_reason_code": list(VERSION_REASON_CODES),
                "retirement_reason_code": list(RETIREMENT_REASON_CODES),
            },
            "validation": {
                "distance_miles": "> 0 and <= 100, at most one decimal place",
                "elevation_gain_feet": "integer >= 0",
                "typical_walking_minutes": "integer > 0 and >= distance_miles x 12",
            },
            "sites": sites,
        }

    @tool
    def list_sites(
        self,
        query: Optional[str] = None,
        site_kind: Optional[str] = None,
        include_retired: Optional[bool] = False,
        limit: Optional[int] = 25,
        offset: Optional[int] = 0,
    ) -> dict:
        """Browse the site registry by text, kind and lifecycle status, with paging.

        Args:
            query: Case-insensitive substring matched against site_code and name; omit for all.
            site_kind: TRAILHEAD or CAMPGROUND; omit for both kinds.
            include_retired: When true, RETIRED site rows are included; default false.
            limit: Page size 1-100; default 25.
            offset: Rows to skip; default 0.

        Returns:
            A dict with `total`, `limit`, `offset` and `items` of site rows (code, kind, name,
            day-use flag, trailhead elevation, lifecycle status). An empty match returns no items.
        """
        if site_kind is not None and (
            not isinstance(site_kind, str) or site_kind not in SITE_KINDS
        ):
            return _error(
                "invalid_parameter",
                "site_kind must be TRAILHEAD or CAMPGROUND.",
                "site_kind",
            )
        if query is not None and not isinstance(query, str):
            return _error("invalid_parameter", "query must be a string.", "query")
        if include_retired is not None and not isinstance(include_retired, bool):
            return _error(
                "invalid_parameter", "include_retired must be a boolean.", "include_retired"
            )
        page_limit, page_offset, problem = self._page(limit, offset, 25, 100)
        if problem is not None:
            return problem
        needle = query.strip().lower() if isinstance(query, str) else ""
        rows = []
        for site in sorted(self.config.sites.values(), key=lambda row: row.site_code):
            if site_kind is not None and site.site_kind != site_kind:
                continue
            if not include_retired and site.lifecycle_status == "RETIRED":
                continue
            if needle and needle not in site.site_code.lower() and needle not in site.name.lower():
                continue
            rows.append(
                {
                    "site_code": site.site_code,
                    "site_kind": site.site_kind,
                    "name": site.name,
                    "day_use_area": site.day_use_area,
                    "trailhead_elevation_feet": site.trailhead_elevation_feet,
                    "lifecycle_status": site.lifecycle_status,
                }
            )
        return {
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
            "items": rows[page_offset : page_offset + page_limit],
        }

    @tool
    def get_site(self, site_code: str, include_retired_routes: Optional[bool] = False) -> dict:
        """Resolve one shared site code to its full registry row and the routes departing from it.

        Args:
            site_code: Shared site code from get_reference_data or list_sites, e.g. SLATE_ROCK;
                a RETIRED code resolves too.
            include_retired_routes: When true, routes with RETIRED status are listed too; default
                false.

        Returns:
            A dict with `site` (kind, name, park unit, location, coordinates, elevation, day-use
            flag, access notes, lifecycle status, created/updated UTC and local) and `routes`, each
            with its current version summary or null. It says nothing about openness.
        """
        if not isinstance(site_code, str) or not site_code.strip():
            return _error(
                "site_not_found", "No site is registered under that code.", "site_code"
            )
        if include_retired_routes is not None and not isinstance(include_retired_routes, bool):
            return _error(
                "invalid_parameter",
                "include_retired_routes must be a boolean.",
                "include_retired_routes",
            )
        site = self.config.sites.get(site_code)
        if site is None:
            return _error(
                "site_not_found", "No site is registered under that code.", "site_code"
            )
        routes = []
        for route in sorted(self.config.routes.values(), key=lambda row: row.route_reference):
            if route.site_code != site.site_code:
                continue
            if not include_retired_routes and route.lifecycle_status == "RETIRED":
                continue
            current = self._current_version(route)
            routes.append(
                {
                    "route_reference": route.route_reference,
                    "route_name": route.route_name,
                    "route_kind": route.route_kind,
                    "lifecycle_status": route.lifecycle_status,
                    "current_version": (
                        self._version_summary(current) if current is not None else None
                    ),
                }
            )
        return {"site": self._site_row(site), "routes": routes}

    @tool
    def search_routes(
        self,
        query: Optional[str] = None,
        site_code: Optional[str] = None,
        difficulty_code: Optional[str] = None,
        route_kind: Optional[str] = None,
        max_distance_miles: Optional[float] = None,
        include_retired: Optional[bool] = False,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """Find routes by name text, site, current difficulty, kind and maximum distance.

        Args:
            query: Case-insensitive substring of route name or short description; omit for all.
            site_code: Exact site code; omit for all sites.
            difficulty_code: EASY, MODERATE or STRENUOUS matched against the current version.
            route_kind: LOOP, OUT_AND_BACK or POINT_TO_POINT.
            max_distance_miles: Upper bound in miles on the current version's distance.
            include_retired: When true, RETIRED routes are included; default false.
            limit: Page size 1-50; default 20.
            offset: Rows to skip; default 0.

        Returns:
            A dict with `total`, `limit`, `offset` and `items`, each carrying the route reference,
            name, site code/kind, current version number and current version summary so candidates
            can be compared in one pass. Drafts are never returned.
        """
        if difficulty_code is not None and (
            not isinstance(difficulty_code, str) or difficulty_code not in DIFFICULTY_CODES
        ):
            return _error(
                "invalid_parameter",
                "difficulty_code must be EASY, MODERATE or STRENUOUS.",
                "difficulty_code",
            )
        if route_kind is not None and (
            not isinstance(route_kind, str) or route_kind not in ROUTE_KINDS
        ):
            return _error(
                "invalid_parameter",
                "route_kind must be LOOP, OUT_AND_BACK or POINT_TO_POINT.",
                "route_kind",
            )
        if query is not None and not isinstance(query, str):
            return _error("invalid_parameter", "query must be a string.", "query")
        if site_code is not None and not isinstance(site_code, str):
            return _error("invalid_parameter", "site_code must be a string.", "site_code")
        if include_retired is not None and not isinstance(include_retired, bool):
            return _error(
                "invalid_parameter", "include_retired must be a boolean.", "include_retired"
            )
        if max_distance_miles is not None:
            if not _is_number(max_distance_miles) or not math.isfinite(
                float(max_distance_miles)
            ):
                return _error(
                    "invalid_parameter",
                    "max_distance_miles must be a finite number in miles.",
                    "max_distance_miles",
                )
            if float(max_distance_miles) < 0:
                return _error(
                    "invalid_parameter",
                    "max_distance_miles must be 0 or more in miles.",
                    "max_distance_miles",
                )
        page_limit, page_offset, problem = self._page(limit, offset, 20, 50)
        if problem is not None:
            return problem
        needle = query.strip().lower() if isinstance(query, str) else ""
        rows = []
        for route in sorted(self.config.routes.values(), key=lambda row: row.route_reference):
            current = self._current_version(route)
            if not include_retired:
                if route.lifecycle_status == "RETIRED" or current is None:
                    continue
            if site_code is not None and route.site_code != site_code:
                continue
            if route_kind is not None and route.route_kind != route_kind:
                continue
            if needle and (
                needle not in route.route_name.lower()
                and needle not in route.short_description.lower()
            ):
                continue
            if difficulty_code is not None:
                if current is None or current.difficulty_code != difficulty_code:
                    continue
            if max_distance_miles is not None:
                if current is None or current.distance_miles > float(max_distance_miles):
                    continue
            site = self.config.sites.get(route.site_code)
            rows.append(
                {
                    "route_reference": route.route_reference,
                    "route_name": route.route_name,
                    "site_code": route.site_code,
                    "site_kind": site.site_kind if site is not None else None,
                    "route_kind": route.route_kind,
                    "difficulty_code": current.difficulty_code if current is not None else None,
                    "lifecycle_status": route.lifecycle_status,
                    "current_version_number": route.current_version_number,
                    "current_version": (
                        self._version_summary(current) if current is not None else None
                    ),
                }
            )
        return {
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
            "items": rows[page_offset : page_offset + page_limit],
        }

    @staticmethod
    def _page(
        limit: object, offset: object, default_limit: int, max_limit: int
    ) -> "tuple[Optional[int], Optional[int], Optional[dict]]":
        if limit is None:
            limit = default_limit
        if offset is None:
            offset = 0
        if not _is_int(limit) or int(limit) < 1 or int(limit) > max_limit:
            return None, None, _error(
                "invalid_parameter",
                "limit must be an integer between 1 and %d." % max_limit,
                "limit",
            )
        if not _is_int(offset) or int(offset) < 0:
            return None, None, _error(
                "invalid_parameter", "offset must be an integer of 0 or more.", "offset"
            )
        return int(limit), int(offset), None

    # -- route reads --------------------------------------------------------
    @tool
    def get_route(self, route_reference: str) -> dict:
        """Resolve one route reference to its identity, site, status, current version and open draft.

        Args:
            route_reference: Route identifier from search_routes or get_site, e.g. RTE-000001; a
                RETIRED route resolves too.

        Returns:
            The route identity with site code/kind, kind, description, lifecycle status,
            `current_version_number`, `citable`, retirement and reinstatement records, the
            `current_version` summary (or null) and `open_draft` (or null). Never reports openness.
        """
        if not isinstance(route_reference, str) or not route_reference.strip():
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        route = self.config.routes.get(route_reference)
        if route is None:
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        row = self._route_row(route)
        draft = self._open_draft(route.route_reference)
        row["open_draft"] = self._draft_row(draft) if draft is not None else None
        return row

    @tool
    def get_route_version(self, route_reference: str, version_number: Optional[str] = "current") -> dict:
        """Read one exact published route version, current or superseded, as the citable facts.

        Args:
            route_reference: Route identifier from search_routes or get_site, e.g. RTE-000001.
            version_number: The string "current" (default) for the latest published version, or a
                positive integer written as a string such as "1".

        Returns:
            The version record: distance in miles, elevation gain in feet, difficulty code,
            typical walking minutes and its h/min display, kind, state, supersession pointers,
            reason, change summary, publication instants and `citable` (true only for the current
            version of an ACTIVE route).
        """
        if not isinstance(route_reference, str) or not route_reference.strip():
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        route = self.config.routes.get(route_reference)
        if route is None:
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        version, problem = self._resolve_version(route, version_number)
        if problem is not None:
            return problem
        return self._version_row(version, route)

    @tool
    def list_route_versions(
        self, route_reference: str, limit: Optional[int] = 20, offset: Optional[int] = 0
    ) -> dict:
        """List one route's published version history newest-first with supersession pointers.

        Args:
            route_reference: Route identifier from search_routes or get_site, e.g. RTE-000002.
            limit: Page size 1-50; default 20.
            offset: Versions to skip; default 0.

        Returns:
            A dict with `total`, `limit`, `offset`, `route_reference`,
            `current_version_number` and `items` of versions (number, state, distance, gain,
            difficulty, walking minutes and display, kind, reason, change summary, supersession
            pointers, publication UTC and local).
        """
        if not isinstance(route_reference, str) or not route_reference.strip():
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        route = self.config.routes.get(route_reference)
        if route is None:
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        page_limit, page_offset, problem = self._page(limit, offset, 20, 50)
        if problem is not None:
            return problem
        versions = self._route_versions(route.route_reference)
        items = []
        for version in versions[page_offset : page_offset + page_limit]:
            items.append(
                {
                    "version_number": version.version_number,
                    "version_state": version.version_state,
                    "distance_miles": version.distance_miles,
                    "elevation_gain_feet": version.elevation_gain_feet,
                    "difficulty_code": version.difficulty_code,
                    "typical_walking_minutes": version.typical_walking_minutes,
                    "typical_walking_display": _display_minutes(
                        version.typical_walking_minutes
                    ),
                    "route_kind": version.route_kind,
                    "reason_code": version.reason_code,
                    "change_summary": version.change_summary,
                    "supersedes_version_number": version.supersedes_version_number,
                    "superseded_by_version_number": version.superseded_by_version_number,
                    "superseded_at_utc": version.superseded_at_utc,
                    "published_at_utc": version.published_at_utc,
                    "published_at_local": _local_string(version.published_at_utc),
                    "published_from_draft_reference": version.published_from_draft_reference,
                }
            )
        return {
            "total": len(versions),
            "limit": page_limit,
            "offset": page_offset,
            "route_reference": route.route_reference,
            "current_version_number": route.current_version_number,
            "items": items,
        }

    @tool
    def verify_route_version_citable(self, route_reference: str, version_number: str) -> dict:
        """Check whether a cited route version is still the current version of an ACTIVE route.

        Args:
            route_reference: Route identifier being cited, e.g. RTE-000001.
            version_number: The cited version as the string "current" or a positive integer such
                as "1".

        Returns:
            A dict with `citable` and, when false, `reason` (VERSION_SUPERSEDED with
            `superseded_by_version_number`, or ROUTE_RETIRED with `retirement_reason_code`), plus
            `current_version_number` and the `current_version` summary so the caller can re-cite.
        """
        if not isinstance(route_reference, str) or not route_reference.strip():
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        route = self.config.routes.get(route_reference)
        if route is None:
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        version, problem = self._resolve_version(route, version_number)
        if problem is not None:
            return problem
        citable = version.version_state == "CURRENT" and route.lifecycle_status == "ACTIVE"
        reason = None
        if not citable:
            if route.lifecycle_status == "RETIRED":
                reason = "ROUTE_RETIRED"
            elif version.version_state != "CURRENT":
                reason = "VERSION_SUPERSEDED"
            else:
                reason = "NO_CURRENT_VERSION"
        current = self._current_version(route)
        return {
            "route_reference": route.route_reference,
            "cited_version_number": version.version_number,
            "citable": citable,
            "reason": reason,
            "version_state": version.version_state,
            "superseded_by_version_number": version.superseded_by_version_number,
            "superseded_at_utc": version.superseded_at_utc,
            "route_lifecycle_status": route.lifecycle_status,
            "retirement_reason_code": route.retirement_reason_code,
            "retired_at_utc": route.retired_at_utc,
            "current_version_number": route.current_version_number,
            "current_version": (
                self._version_summary(current) if current is not None else None
            ),
        }

    @tool
    def list_route_events(
        self,
        route_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        occurred_from_utc: Optional[str] = None,
        occurred_to_utc: Optional[str] = None,
        limit: Optional[int] = 25,
        offset: Optional[int] = 0,
    ) -> dict:
        """List the append-only registry audit trail filtered by route, event type and time window.

        Args:
            route_reference: Limit to one route's events; omit for all routes and site events.
            event_type: One of SITE_REGISTERED, SITE_UPDATED, SITE_RETIRED, SITE_REINSTATED,
                ROUTE_REGISTERED, ROUTE_CORRECTED, DRAFT_CREATED, DRAFT_UPDATED, DRAFT_DISCARDED,
                VERSION_PUBLISHED, VERSION_SUPERSEDED, ROUTE_RETIRED or ROUTE_REINSTATED.
            occurred_from_utc: Inclusive lower bound as an ISO 8601 instant, e.g.
                2026-07-20T00:00:00Z.
            occurred_to_utc: Inclusive upper bound as an ISO 8601 instant.
            limit: Page size 1-100; default 25.
            offset: Rows to skip; default 0.

        Returns:
            A dict with `total`, `limit`, `offset` and `items` ordered by event id, each with the
            event type, route, site, version, draft, UTC and local occurrence, actor, reason and
            note.
        """
        if event_type is not None and (
            not isinstance(event_type, str) or event_type not in EVENT_TYPES
        ):
            return _error(
                "invalid_parameter",
                "event_type is not a recognized event type.",
                "event_type",
            )
        if route_reference is not None:
            if not isinstance(route_reference, str) or route_reference not in self.config.routes:
                return _error(
                    "route_not_found",
                    "No route is registered under that reference.",
                    "route_reference",
                )
        lower = None
        upper = None
        if occurred_from_utc is not None:
            lower = _parse_instant(occurred_from_utc) if isinstance(occurred_from_utc, str) else None
            if lower is None:
                return _error(
                    "invalid_parameter",
                    "occurred_from_utc must be an ISO 8601 instant.",
                    "occurred_from_utc",
                )
        if occurred_to_utc is not None:
            upper = _parse_instant(occurred_to_utc) if isinstance(occurred_to_utc, str) else None
            if upper is None:
                return _error(
                    "invalid_parameter",
                    "occurred_to_utc must be an ISO 8601 instant.",
                    "occurred_to_utc",
                )
        page_limit, page_offset, problem = self._page(limit, offset, 25, 100)
        if problem is not None:
            return problem
        rows = []
        for event in sorted(
            self.config.route_events.values(), key=lambda row: row.event_id
        ):
            if route_reference is not None and event.route_reference != route_reference:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            occurred = _parse_instant(event.occurred_at_utc)
            if lower is not None and (occurred is None or occurred < lower):
                continue
            if upper is not None and (occurred is None or occurred > upper):
                continue
            rows.append(
                {
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "route_reference": event.route_reference,
                    "site_code": event.site_code,
                    "version_number": event.version_number,
                    "draft_reference": event.draft_reference,
                    "occurred_at_utc": event.occurred_at_utc,
                    "occurred_at_local": _local_string(event.occurred_at_utc),
                    "actor": event.actor,
                    "reason_code": event.reason_code,
                    "note": event.note,
                }
            )
        return {
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
            "items": rows[page_offset : page_offset + page_limit],
        }

    # -- site writers -------------------------------------------------------
    @tool
    def register_site(
        self,
        site_code: str,
        site_kind: str,
        name: str,
        park_unit: Optional[str] = None,
        location_description: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        trailhead_elevation_feet: Optional[int] = None,
        day_use_area: Optional[bool] = False,
        access_notes: Optional[str] = None,
    ) -> dict:
        """Register a new park site under a new shared site code so routes can depart from it.

        Args:
            site_code: New shared code of 3-32 uppercase letters, digits or underscores starting
                with a letter, e.g. RIDGELINE_GAP; unique and immutable.
            site_kind: TRAILHEAD or CAMPGROUND.
            name: Human-readable site name, e.g. 'Ridgeline Gap Trailhead'.
            park_unit: Unit or district label; omit to store an empty string.
            location_description: Where the site is and how it is reached; omit for empty.
            latitude: Decimal-degree latitude -90 to 90; omit for null.
            longitude: Decimal-degree longitude -180 to 180; omit for null.
            trailhead_elevation_feet: Trailhead elevation in feet; omit for null.
            day_use_area: True when this is a campground day-use area; default false.
            access_notes: Physical access text only; it must not state gate hours, parking status,
                closure or weather, which are other members' facts.

        Returns:
            A dict with `site`, the new ACTIVE row (kind, name, park unit, location, coordinates,
            elevation, day-use flag, access notes, created/updated UTC and local).
        """
        if not isinstance(site_code, str) or not _SITE_CODE_RE.match(site_code):
            return _error(
                "invalid_parameter",
                "site_code must be 3-32 uppercase letters, digits or underscores starting with a letter.",
                "site_code",
            )
        if site_code in self.config.sites:
            return _error(
                "site_code_conflict",
                "A site is already registered under that code.",
                "site_code",
            )
        if not isinstance(site_kind, str) or site_kind not in SITE_KINDS:
            return _error(
                "invalid_parameter",
                "site_kind must be TRAILHEAD or CAMPGROUND.",
                "site_kind",
            )
        if not isinstance(name, str) or not name.strip():
            return _error("invalid_parameter", "name must be a non-empty string.", "name")
        for field_name, value in (
            ("park_unit", park_unit),
            ("location_description", location_description),
        ):
            if value is not None and not isinstance(value, str):
                return _error(
                    "invalid_parameter", "%s must be a string." % field_name, field_name
                )
        if day_use_area is not None and not isinstance(day_use_area, bool):
            return _error(
                "invalid_parameter", "day_use_area must be a boolean.", "day_use_area"
            )
        if latitude is not None and (
            not _is_number(latitude)
            or not math.isfinite(float(latitude))
            or float(latitude) < -90
            or float(latitude) > 90
        ):
            return _error(
                "invalid_parameter",
                "latitude must be a number between -90 and 90.",
                "latitude",
            )
        if longitude is not None and (
            not _is_number(longitude)
            or not math.isfinite(float(longitude))
            or float(longitude) < -180
            or float(longitude) > 180
        ):
            return _error(
                "invalid_parameter",
                "longitude must be a number between -180 and 180.",
                "longitude",
            )
        if trailhead_elevation_feet is not None and not _is_int(trailhead_elevation_feet):
            return _error(
                "invalid_parameter",
                "trailhead_elevation_feet must be an integer number of feet.",
                "trailhead_elevation_feet",
            )
        notes = access_notes if access_notes is not None else ""
        problem = _access_notes_error(notes)
        if problem is not None:
            return problem
        now = self._now()
        site = ParkSite(
            site_code=site_code,
            site_kind=site_kind,
            name=name,
            park_unit=park_unit or "",
            location_description=location_description or "",
            latitude=None if latitude is None else float(latitude),
            longitude=None if longitude is None else float(longitude),
            trailhead_elevation_feet=(
                None if trailhead_elevation_feet is None else int(trailhead_elevation_feet)
            ),
            day_use_area=bool(day_use_area),
            access_notes=notes,
            lifecycle_status="ACTIVE",
            created_at_utc=now,
            updated_at_utc=now,
        )
        self.config.sites[site.site_code] = site
        self._append_event(
            "SITE_REGISTERED",
            site_code=site.site_code,
            note="Registered %s under shared code %s." % (site.name, site.site_code),
        )
        return {"site": self._site_row(site)}

    @tool
    def update_site(
        self,
        site_code: str,
        name: Optional[str] = None,
        park_unit: Optional[str] = None,
        location_description: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        trailhead_elevation_feet: Optional[int] = None,
        day_use_area: Optional[bool] = None,
        access_notes: Optional[str] = None,
    ) -> dict:
        """Correct an ACTIVE site's descriptive fields without touching any route fact.

        Args:
            site_code: Code of the ACTIVE site to correct, e.g. SLATE_ROCK. A code is immutable
                because peers cite it, and site_kind cannot be changed here.
            name: Replacement site name; omit to leave unchanged, must not be blank.
            park_unit: Replacement unit or district label; omit to leave unchanged.
            location_description: Replacement location description; omit to leave unchanged.
            latitude: Replacement latitude -90 to 90; omit to leave unchanged.
            longitude: Replacement longitude -180 to 180; omit to leave unchanged.
            trailhead_elevation_feet: Replacement elevation in feet; omit to leave unchanged.
            day_use_area: Replacement day-use flag; omit to leave unchanged.
            access_notes: Replacement physical access text; gate hours, parking status, closure and
                weather are other members' facts and are refused.

        Returns:
            A dict with `site`, the updated row including the advanced `updated_at_utc` and
            `updated_at_local`.
        """
        if not isinstance(site_code, str) or not site_code.strip():
            return _error("site_not_found", "No site is registered under that code.", "site_code")
        site = self.config.sites.get(site_code)
        if site is None:
            return _error("site_not_found", "No site is registered under that code.", "site_code")
        if site.lifecycle_status != "ACTIVE":
            return _error(
                "site_retired",
                "That site is RETIRED; reinstate it before correcting its fields.",
                "site_code",
            )
        if name is not None and (not isinstance(name, str) or not name.strip()):
            return _error("invalid_parameter", "name must be a non-empty string.", "name")
        for field_name, value in (
            ("park_unit", park_unit),
            ("location_description", location_description),
        ):
            if value is not None and not isinstance(value, str):
                return _error(
                    "invalid_parameter", "%s must be a string." % field_name, field_name
                )
        if day_use_area is not None and not isinstance(day_use_area, bool):
            return _error(
                "invalid_parameter", "day_use_area must be a boolean.", "day_use_area"
            )
        if latitude is not None and (
            not _is_number(latitude)
            or not math.isfinite(float(latitude))
            or float(latitude) < -90
            or float(latitude) > 90
        ):
            return _error(
                "invalid_parameter",
                "latitude must be a number between -90 and 90.",
                "latitude",
            )
        if longitude is not None and (
            not _is_number(longitude)
            or not math.isfinite(float(longitude))
            or float(longitude) < -180
            or float(longitude) > 180
        ):
            return _error(
                "invalid_parameter",
                "longitude must be a number between -180 and 180.",
                "longitude",
            )
        if trailhead_elevation_feet is not None and not _is_int(trailhead_elevation_feet):
            return _error(
                "invalid_parameter",
                "trailhead_elevation_feet must be an integer number of feet.",
                "trailhead_elevation_feet",
            )
        if access_notes is not None:
            problem = _access_notes_error(access_notes)
            if problem is not None:
                return problem
        changed = []
        if name is not None:
            site.name = name
            changed.append("name")
        if park_unit is not None:
            site.park_unit = park_unit
            changed.append("park_unit")
        if location_description is not None:
            site.location_description = location_description
            changed.append("location_description")
        if latitude is not None:
            site.latitude = float(latitude)
            changed.append("latitude")
        if longitude is not None:
            site.longitude = float(longitude)
            changed.append("longitude")
        if trailhead_elevation_feet is not None:
            site.trailhead_elevation_feet = int(trailhead_elevation_feet)
            changed.append("trailhead_elevation_feet")
        if day_use_area is not None:
            site.day_use_area = bool(day_use_area)
            changed.append("day_use_area")
        if access_notes is not None:
            site.access_notes = access_notes
            changed.append("access_notes")
        if not changed:
            return _error(
                "invalid_parameter",
                "Supply at least one descriptive field to change: name, park_unit, "
                "location_description, latitude, longitude, trailhead_elevation_feet, "
                "day_use_area or access_notes.",
                None,
            )
        site.updated_at_utc = self._now()
        self.config.sites[site.site_code] = site
        self._append_event(
            "SITE_UPDATED",
            site_code=site.site_code,
            note="Updated site fields: %s." % ", ".join(changed),
        )
        return {"site": self._site_row(site)}

    @tool
    def retire_site(self, site_code: str, note: str) -> dict:
        """Retire a site row that is no longer used, keeping every route and version readable.

        Args:
            site_code: Code of the ACTIVE site to retire, e.g. SLATE_ROCK.
            note: Why the site is being closed; retained on the row and in the audit event.

        Returns:
            A dict with `site`, the RETIRED row carrying `retired_at_utc` and `retirement_note`.
            Refused while the site still has ACTIVE routes, which must be retired or reassigned
            first.
        """
        if not isinstance(site_code, str) or not site_code.strip():
            return _error("site_not_found", "No site is registered under that code.", "site_code")
        site = self.config.sites.get(site_code)
        if site is None:
            return _error("site_not_found", "No site is registered under that code.", "site_code")
        if not isinstance(note, str) or not note.strip():
            return _error("invalid_parameter", "note must be a non-empty string.", "note")
        if site.lifecycle_status == "RETIRED":
            return _error("site_not_active", "That site is already RETIRED.", "site_code")
        active_routes = sorted(
            route.route_reference
            for route in self.config.routes.values()
            if route.site_code == site.site_code and route.lifecycle_status == "ACTIVE"
        )
        if active_routes:
            return _error(
                "site_has_active_routes",
                "Retire or reassign the site's active routes first: %s."
                % ", ".join(active_routes),
                "site_code",
            )
        now = self._now()
        site.lifecycle_status = "RETIRED"
        site.retired_at_utc = now
        site.retirement_note = note
        site.updated_at_utc = now
        self.config.sites[site.site_code] = site
        self._append_event("SITE_RETIRED", site_code=site.site_code, note=note)
        return {"site": self._site_row(site)}

    @tool
    def reinstate_site(self, site_code: str, note: str) -> dict:
        """Reinstate a mistakenly RETIRED site so it accepts routes again, keeping the history.

        Args:
            site_code: RETIRED site code to reinstate, e.g. RIDGELINE_GAP.
            note: Why the retirement was mistaken; retained on the audit event.

        Returns:
            A dict with `site`, the ACTIVE row that keeps `retired_at_utc` and
            `retirement_note`, adds `reinstated_at_utc`/`reinstated_at_local`, and a `route_count`
            of the routes registered at it.
        """
        if not isinstance(site_code, str) or not site_code.strip():
            return _error("site_not_found", "No site is registered under that code.", "site_code")
        site = self.config.sites.get(site_code)
        if site is None:
            return _error("site_not_found", "No site is registered under that code.", "site_code")
        if not isinstance(note, str) or not note.strip():
            return _error("invalid_parameter", "note must be a non-empty string.", "note")
        if site.lifecycle_status == "ACTIVE":
            return _error("site_not_retired", "That site is already ACTIVE.", "site_code")
        now = self._now()
        site.lifecycle_status = "ACTIVE"
        site.reinstated_at_utc = now
        site.updated_at_utc = now
        self.config.sites[site.site_code] = site
        self._append_event("SITE_REINSTATED", site_code=site.site_code, note=note)
        row = self._site_row(site)
        row["route_count"] = sum(
            1 for route in self.config.routes.values() if route.site_code == site.site_code
        )
        return {"site": row}

    # -- route writers ------------------------------------------------------
    @tool
    def register_route(
        self,
        site_code: str,
        route_name: str,
        route_kind: str,
        short_description: Optional[str] = None,
    ) -> dict:
        """Register the durable identity of a new route at an ACTIVE site and return its reference.

        Args:
            site_code: Code of the ACTIVE site the route departs from, e.g. SLATE_ROCK.
            route_name: Published route name, e.g. 'Slate Rock Trail'; unique per site.
            route_kind: LOOP, OUT_AND_BACK or POINT_TO_POINT.
            short_description: Brief prose about the route; omit to store an empty string.

        Returns:
            A dict with `route`: the identity carrying `route_reference`, site code/kind, kind,
            status ACTIVE, `current_version_number` null and `current_version` null. Distance, gain,
            difficulty and walking time are staged in a draft and published, never passed here.
        """
        if not isinstance(site_code, str) or not site_code.strip():
            return _error("site_not_found", "No site is registered under that code.", "site_code")
        site = self.config.sites.get(site_code)
        if site is None:
            return _error("site_not_found", "No site is registered under that code.", "site_code")
        if site.lifecycle_status != "ACTIVE":
            return _error(
                "site_retired",
                "That site is RETIRED and accepts no new routes; reinstate it first.",
                "site_code",
            )
        if not isinstance(route_name, str) or not route_name.strip():
            return _error(
                "invalid_parameter", "route_name must be a non-empty string.", "route_name"
            )
        if not isinstance(route_kind, str) or route_kind not in ROUTE_KINDS:
            return _error(
                "invalid_parameter",
                "route_kind must be LOOP, OUT_AND_BACK or POINT_TO_POINT.",
                "route_kind",
            )
        if short_description is not None and not isinstance(short_description, str):
            return _error(
                "invalid_parameter", "short_description must be a string.", "short_description"
            )
        for route in self.config.routes.values():
            if (
                route.site_code == site.site_code
                and route.route_name.strip().lower() == route_name.strip().lower()
            ):
                return _error(
                    "duplicate_route_name",
                    "A route with that name already exists at this site.",
                    "route_name",
                )
        now = self._now()
        reference = self._next_route_reference()
        route = Route(
            route_reference=reference,
            route_name=route_name,
            site_code=site.site_code,
            route_kind=route_kind,
            short_description=short_description or "",
            lifecycle_status="ACTIVE",
            current_version_number=None,
            created_at_utc=now,
            updated_at_utc=now,
        )
        self.config.routes[reference] = route
        self._append_event(
            "ROUTE_REGISTERED",
            route_reference=reference,
            site_code=site.site_code,
            note="Registered route identity %s." % route.route_name,
        )
        row = self._route_row(route)
        row.pop("citable", None)
        return {"route": row}

    @tool
    def save_route_version_draft(
        self,
        route_reference: str,
        distance_miles: float,
        elevation_gain_feet: int,
        difficulty_code: str,
        typical_walking_minutes: int,
        route_kind: Optional[str] = None,
        route_name: Optional[str] = None,
        target_site_code: Optional[str] = None,
        surface_summary: Optional[str] = None,
        season_note: Optional[str] = None,
        public_notes: Optional[str] = None,
        coordinator_notes: Optional[str] = None,
    ) -> dict:
        """Stage the material facts of a route's next version before publication makes them final.

        Args:
            route_reference: ACTIVE route the draft will publish a version for, e.g. RTE-000001.
            distance_miles: Staged distance in miles, greater than 0 and at most 100, one decimal.
            elevation_gain_feet: Staged elevation gain in feet, 0 or more.
            difficulty_code: EASY, MODERATE or STRENUOUS.
            typical_walking_minutes: Whole minutes, at least distance_miles x 12.
            route_kind: LOOP, OUT_AND_BACK or POINT_TO_POINT; omit to inherit the route's kind.
            route_name: Staged new name, consumed only by a ROUTE_RENAME publication.
            target_site_code: ACTIVE site to move the route to, consumed only by a
                SITE_REASSIGNMENT publication.
            surface_summary: Optional surface description such as 'packed dirt, rock ledge'.
            season_note: Optional seasonal remark.
            public_notes: Optional note published with the version.
            coordinator_notes: Internal staging note, never published.

        Returns:
            A dict with `draft`: the staged row (reference, values, staged_by, timestamps UTC and
            local, `next_version_number`). It is invisible to search and to every peer read until
            published.
        """
        if not isinstance(route_reference, str) or not route_reference.strip():
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        route = self.config.routes.get(route_reference)
        if route is None:
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        if route.lifecycle_status != "ACTIVE":
            return _error(
                "route_retired",
                "That route is RETIRED; reinstate it before staging a version.",
                "route_reference",
            )
        if self._open_draft(route.route_reference) is not None:
            return _error(
                "draft_already_open",
                "This route already has an open draft; update or discard it first.",
                "route_reference",
            )
        kind = route.route_kind if route_kind is None else route_kind
        problem = _material_error(
            distance_miles,
            elevation_gain_feet,
            difficulty_code,
            typical_walking_minutes,
            kind,
        )
        if problem is not None:
            return problem
        if route_name is not None and (
            not isinstance(route_name, str) or not route_name.strip()
        ):
            return _error(
                "invalid_parameter", "route_name must be a non-empty string.", "route_name"
            )
        if target_site_code is not None:
            if not isinstance(target_site_code, str) or target_site_code not in self.config.sites:
                return _error(
                    "site_not_found",
                    "No site is registered under that code.",
                    "target_site_code",
                )
            target = self.config.sites[target_site_code]
            if target.lifecycle_status != "ACTIVE":
                return _error(
                    "site_retired",
                    "The target site is RETIRED; reinstate it before reassigning a route to it.",
                    "target_site_code",
                )
        for field_name, value in (
            ("surface_summary", surface_summary),
            ("season_note", season_note),
            ("public_notes", public_notes),
            ("coordinator_notes", coordinator_notes),
        ):
            if value is not None and not isinstance(value, str):
                return _error(
                    "invalid_parameter", "%s must be a string." % field_name, field_name
                )
        now = self._now()
        reference = self._next_draft_reference()
        draft = RouteVersionDraft(
            draft_reference=reference,
            route_reference=route.route_reference,
            distance_miles=float(distance_miles),
            elevation_gain_feet=int(elevation_gain_feet),
            difficulty_code=difficulty_code,
            typical_walking_minutes=int(typical_walking_minutes),
            route_kind=kind,
            route_name=route_name,
            target_site_code=target_site_code,
            surface_summary=surface_summary,
            season_note=season_note,
            public_notes=public_notes or "",
            coordinator_notes=coordinator_notes or "",
            staged_by=ACTOR,
            status="OPEN",
            created_at_utc=now,
            updated_at_utc=now,
        )
        self.config.drafts[reference] = draft
        self._append_event(
            "DRAFT_CREATED",
            route_reference=route.route_reference,
            site_code=route.site_code,
            draft_reference=reference,
            note="Staged material facts for the next %s version." % route.route_name,
        )
        return {"draft": self._draft_row(draft)}

    @tool
    def update_route_version_draft(
        self,
        draft_reference: str,
        distance_miles: Optional[float] = None,
        elevation_gain_feet: Optional[int] = None,
        difficulty_code: Optional[str] = None,
        typical_walking_minutes: Optional[int] = None,
        route_kind: Optional[str] = None,
        route_name: Optional[str] = None,
        target_site_code: Optional[str] = None,
        surface_summary: Optional[str] = None,
        season_note: Optional[str] = None,
        public_notes: Optional[str] = None,
        coordinator_notes: Optional[str] = None,
    ) -> dict:
        """Amend an open draft before publication while a version number is still unspent.

        Args:
            draft_reference: Open draft to amend, e.g. DRF-000007, from save_route_version_draft or
                get_route.open_draft.
            distance_miles: Replacement distance in miles, greater than 0 and at most 100, one
                decimal; omit to keep the staged value.
            elevation_gain_feet: Replacement elevation gain in feet, 0 or more.
            difficulty_code: Replacement EASY, MODERATE or STRENUOUS.
            typical_walking_minutes: Replacement walking estimate; must still be at least the
                resulting distance x 12.
            route_kind: Replacement LOOP, OUT_AND_BACK or POINT_TO_POINT.
            route_name: Replacement staged name for a ROUTE_RENAME publication.
            target_site_code: Replacement ACTIVE site for a SITE_REASSIGNMENT publication.
            surface_summary: Replacement surface description.
            season_note: Replacement seasonal remark.
            public_notes: Replacement public note.
            coordinator_notes: Replacement internal staging note.

        Returns:
            A dict with `draft`, the complete resulting staged row and the `next_version_number` it
            would consume. The merged values are validated as a whole, so a broken walking-time
            floor is refused.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _error(
                "draft_not_found", "No draft is staged under that reference.", "draft_reference"
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _error(
                "draft_not_found", "No draft is staged under that reference.", "draft_reference"
            )
        if draft.status != "OPEN":
            return _error(
                "draft_not_open",
                "That draft has already been published or discarded.",
                "draft_reference",
            )
        route = self.config.routes.get(draft.route_reference)
        if route is None:
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        if route.lifecycle_status != "ACTIVE":
            return _error(
                "route_retired",
                "That route is RETIRED; reinstate it before amending its draft.",
                "route_reference",
            )
        new_distance = draft.distance_miles if distance_miles is None else distance_miles
        new_gain = (
            draft.elevation_gain_feet if elevation_gain_feet is None else elevation_gain_feet
        )
        new_difficulty = (
            draft.difficulty_code if difficulty_code is None else difficulty_code
        )
        new_minutes = (
            draft.typical_walking_minutes
            if typical_walking_minutes is None
            else typical_walking_minutes
        )
        new_kind = draft.route_kind if route_kind is None else route_kind
        problem = _material_error(
            new_distance, new_gain, new_difficulty, new_minutes, new_kind
        )
        if problem is not None:
            return problem
        if route_name is not None and (
            not isinstance(route_name, str) or not route_name.strip()
        ):
            return _error(
                "invalid_parameter", "route_name must be a non-empty string.", "route_name"
            )
        if target_site_code is not None:
            if not isinstance(target_site_code, str) or target_site_code not in self.config.sites:
                return _error(
                    "site_not_found",
                    "No site is registered under that code.",
                    "target_site_code",
                )
            target = self.config.sites[target_site_code]
            if target.lifecycle_status != "ACTIVE":
                return _error(
                    "site_retired",
                    "The target site is RETIRED; reinstate it before reassigning a route to it.",
                    "target_site_code",
                )
        for field_name, value in (
            ("surface_summary", surface_summary),
            ("season_note", season_note),
            ("public_notes", public_notes),
            ("coordinator_notes", coordinator_notes),
        ):
            if value is not None and not isinstance(value, str):
                return _error(
                    "invalid_parameter", "%s must be a string." % field_name, field_name
                )
        draft.distance_miles = float(new_distance)
        draft.elevation_gain_feet = int(new_gain)
        draft.difficulty_code = new_difficulty
        draft.typical_walking_minutes = int(new_minutes)
        draft.route_kind = new_kind
        if route_name is not None:
            draft.route_name = route_name
        if target_site_code is not None:
            draft.target_site_code = target_site_code
        if surface_summary is not None:
            draft.surface_summary = surface_summary
        if season_note is not None:
            draft.season_note = season_note
        if public_notes is not None:
            draft.public_notes = public_notes
        if coordinator_notes is not None:
            draft.coordinator_notes = coordinator_notes
        draft.updated_at_utc = self._now()
        self.config.drafts[draft.draft_reference] = draft
        self._append_event(
            "DRAFT_UPDATED",
            route_reference=draft.route_reference,
            site_code=route.site_code,
            draft_reference=draft.draft_reference,
            note="Amended the open draft for %s." % route.route_name,
        )
        return {"draft": self._draft_row(draft)}

    @tool
    def discard_route_version_draft(self, draft_reference: str, note: str) -> dict:
        """Abandon an open draft that should never become a version, consuming no version number.

        Args:
            draft_reference: Open draft to abandon, e.g. DRF-000007.
            note: Why the draft is abandoned; kept only on the audit event.

        Returns:
            A dict with `draft_reference`, `route_reference`, `discarded` true, the discard instant
            in UTC and local time, `version_number_consumed` null and the route's unchanged
            `route_current_version_number`.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _error(
                "draft_not_found", "No draft is staged under that reference.", "draft_reference"
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _error(
                "draft_not_found", "No draft is staged under that reference.", "draft_reference"
            )
        if draft.status != "OPEN":
            return _error(
                "draft_not_open",
                "That draft has already been published or discarded.",
                "draft_reference",
            )
        if not isinstance(note, str) or not note.strip():
            return _error("invalid_parameter", "note must be a non-empty string.", "note")
        route = self.config.routes.get(draft.route_reference)
        now = self._now()
        draft.status = "DISCARDED"
        draft.updated_at_utc = now
        self.config.drafts[draft.draft_reference] = draft
        self._append_event(
            "DRAFT_DISCARDED",
            route_reference=draft.route_reference,
            site_code=route.site_code if route is not None else None,
            draft_reference=draft.draft_reference,
            note=note,
        )
        return {
            "draft_reference": draft.draft_reference,
            "route_reference": draft.route_reference,
            "discarded": True,
            "discarded_at_utc": now,
            "discarded_at_local": _local_string(now),
            "version_number_consumed": None,
            "route_current_version_number": (
                route.current_version_number if route is not None else None
            ),
        }

    @tool
    def publish_route_version(
        self,
        draft_reference: str,
        reason_code: str,
        change_summary: str,
        expected_current_version_number: int,
    ) -> dict:
        """Publish an open draft as the route's next immutable numbered version.

        Args:
            draft_reference: Open draft to publish, e.g. DRF-000007.
            reason_code: INITIAL_PUBLICATION, DISTANCE_CORRECTION, ELEVATION_CORRECTION,
                DIFFICULTY_RECLASSIFICATION, WALKING_TIME_UPDATE, SITE_REASSIGNMENT,
                ROUTE_REROUTED or ROUTE_RENAME. Version 1 requires INITIAL_PUBLICATION; later
                versions require any other code.
            change_summary: Required statement of what this version changes.
            expected_current_version_number: The route's current version the caller last read, or 0
                when nothing is published; a stale value is refused without applying anything.

        Returns:
            A dict with `route_reference`, `route_name`, `site_code`, `published_version` (all facts
            plus supersession pointer and publication instants), `superseded_version` (number,
            state, pointer and instant) or null for version 1, and `route_current_version_number`.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return _error(
                "draft_not_found", "No draft is staged under that reference.", "draft_reference"
            )
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return _error(
                "draft_not_found", "No draft is staged under that reference.", "draft_reference"
            )
        if draft.status != "OPEN":
            return _error(
                "draft_not_open",
                "That draft has already been published or discarded.",
                "draft_reference",
            )
        route = self.config.routes.get(draft.route_reference)
        if route is None:
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        if route.lifecycle_status != "ACTIVE":
            return _error(
                "route_retired",
                "That route is RETIRED; reinstate it before publishing a version.",
                "route_reference",
            )
        if not isinstance(reason_code, str) or reason_code not in VERSION_REASON_CODES:
            return _error(
                "invalid_parameter",
                "reason_code is not a recognized version reason code.",
                "reason_code",
            )
        if not isinstance(change_summary, str) or not change_summary.strip():
            return _error(
                "invalid_parameter",
                "change_summary must be a non-empty string.",
                "change_summary",
            )
        if not _is_int(expected_current_version_number) or int(
            expected_current_version_number
        ) < 0:
            return _error(
                "invalid_parameter",
                "expected_current_version_number must be an integer of 0 or more.",
                "expected_current_version_number",
            )
        current_number = route.current_version_number or 0
        if int(expected_current_version_number) != current_number:
            return _error(
                "stale_version_expectation",
                "expected_current_version_number does not match the route's current version; "
                "re-read the route and retry.",
                "expected_current_version_number",
            )
        problem = _material_error(
            draft.distance_miles,
            draft.elevation_gain_feet,
            draft.difficulty_code,
            draft.typical_walking_minutes,
            draft.route_kind,
        )
        if problem is not None:
            return problem
        if current_number == 0:
            if reason_code != "INITIAL_PUBLICATION":
                return _error(
                    "invalid_reason_code",
                    "The first published version requires reason_code INITIAL_PUBLICATION.",
                    "reason_code",
                )
        elif reason_code == "INITIAL_PUBLICATION":
            return _error(
                "invalid_reason_code",
                "INITIAL_PUBLICATION is only valid for version 1; name the correction instead.",
                "reason_code",
            )
        rename_needed = (
            draft.route_name is not None and draft.route_name != route.route_name
        )
        site_needed = (
            draft.target_site_code is not None
            and draft.target_site_code != route.site_code
        )
        if rename_needed and reason_code != "ROUTE_RENAME":
            return _error(
                "invalid_reason_code",
                "A staged differing route_name requires reason_code ROUTE_RENAME.",
                "reason_code",
            )
        if reason_code == "ROUTE_RENAME" and not rename_needed:
            return _error(
                "staged_value_missing",
                "ROUTE_RENAME requires a staged route_name that differs from the current name.",
                "route_name",
            )
        if site_needed and reason_code != "SITE_REASSIGNMENT":
            return _error(
                "invalid_reason_code",
                "A staged target_site_code requires reason_code SITE_REASSIGNMENT.",
                "reason_code",
            )
        if reason_code == "SITE_REASSIGNMENT" and not site_needed:
            return _error(
                "staged_value_missing",
                "SITE_REASSIGNMENT requires a staged target_site_code different from the "
                "route's current site.",
                "target_site_code",
            )
        new_site_code = draft.target_site_code if site_needed else route.site_code
        if site_needed:
            target = self.config.sites.get(draft.target_site_code)
            if target is None or target.lifecycle_status != "ACTIVE":
                return _error(
                    "site_retired",
                    "The target site is not ACTIVE; a route can only move to an ACTIVE site.",
                    "target_site_code",
                )
        if rename_needed:
            for other in self.config.routes.values():
                if (
                    other.route_reference != route.route_reference
                    and other.site_code == new_site_code
                    and other.route_name.strip().lower()
                    == draft.route_name.strip().lower()
                ):
                    return _error(
                        "duplicate_route_name",
                        "A route with that name already exists at this site.",
                        "route_name",
                    )
        now = self._now()
        number = current_number + 1
        previous = self._current_version(route)
        version = RouteVersion(
            route_reference=route.route_reference,
            version_number=number,
            version_state="CURRENT",
            site_code=new_site_code,
            distance_miles=draft.distance_miles,
            elevation_gain_feet=draft.elevation_gain_feet,
            difficulty_code=draft.difficulty_code,
            typical_walking_minutes=draft.typical_walking_minutes,
            route_kind=draft.route_kind,
            surface_summary=draft.surface_summary,
            season_note=draft.season_note,
            public_notes=draft.public_notes,
            coordinator_notes=draft.coordinator_notes,
            reason_code=reason_code,
            change_summary=change_summary,
            supersedes_version_number=current_number if previous is not None else None,
            published_at_utc=now,
            published_by=ACTOR,
            published_from_draft_reference=draft.draft_reference,
        )
        superseded_row = None
        if previous is not None:
            previous.version_state = "SUPERSEDED"
            previous.superseded_by_version_number = number
            previous.superseded_at_utc = now
            self.config.route_versions[
                "%s:%d" % (route.route_reference, previous.version_number)
            ] = previous
            superseded_row = {
                "version_number": previous.version_number,
                "version_state": previous.version_state,
                "superseded_by_version_number": previous.superseded_by_version_number,
                "superseded_at_utc": previous.superseded_at_utc,
            }
        self.config.route_versions["%s:%d" % (route.route_reference, number)] = version
        route.current_version_number = number
        route.route_kind = draft.route_kind
        route.site_code = new_site_code
        if rename_needed:
            route.route_name = draft.route_name
        route.updated_at_utc = now
        self.config.routes[route.route_reference] = route
        draft.status = "PUBLISHED"
        draft.updated_at_utc = now
        self.config.drafts[draft.draft_reference] = draft
        self._append_event(
            "VERSION_PUBLISHED",
            route_reference=route.route_reference,
            site_code=new_site_code,
            version_number=number,
            draft_reference=draft.draft_reference,
            reason_code=reason_code,
            note=change_summary,
        )
        if previous is not None:
            self._append_event(
                "VERSION_SUPERSEDED",
                route_reference=route.route_reference,
                site_code=previous.site_code,
                version_number=previous.version_number,
                reason_code=reason_code,
                note="Superseded by version %d." % number,
            )
        return {
            "route_reference": route.route_reference,
            "route_name": route.route_name,
            "site_code": new_site_code,
            "published_version": {
                "version_number": version.version_number,
                "version_state": version.version_state,
                "site_code": version.site_code,
                "distance_miles": version.distance_miles,
                "elevation_gain_feet": version.elevation_gain_feet,
                "difficulty_code": version.difficulty_code,
                "typical_walking_minutes": version.typical_walking_minutes,
                "typical_walking_display": _display_minutes(
                    version.typical_walking_minutes
                ),
                "route_kind": version.route_kind,
                "reason_code": version.reason_code,
                "change_summary": version.change_summary,
                "supersedes_version_number": version.supersedes_version_number,
                "published_at_utc": version.published_at_utc,
                "published_at_local": _local_string(version.published_at_utc),
                "published_from_draft_reference": version.published_from_draft_reference,
            },
            "superseded_version": superseded_row,
            "route_current_version_number": route.current_version_number,
        }

    @tool
    def correct_route(
        self,
        route_reference: str,
        route_name: Optional[str] = None,
        short_description: Optional[str] = None,
        distance_miles: Optional[float] = None,
        elevation_gain_feet: Optional[int] = None,
        difficulty_code: Optional[str] = None,
        typical_walking_minutes: Optional[int] = None,
        route_kind: Optional[str] = None,
        site_code: Optional[str] = None,
    ) -> dict:
        """Correct a route's name or description text without consuming a version number.

        Args:
            route_reference: ACTIVE route to correct, e.g. RTE-000002.
            route_name: Corrected route name, unique at the route's site; omit to keep the name.
            short_description: Corrected short description; omit to keep it.
            distance_miles: Not accepted here; a measured distance needs a published version.
            elevation_gain_feet: Not accepted here; elevation gain needs a published version.
            difficulty_code: Not accepted here; a reclassification needs a published version.
            typical_walking_minutes: Not accepted here; walking time needs a published version.
            route_kind: Not accepted here; a kind change needs a published version.
            site_code: Not accepted here; a site move needs a SITE_REASSIGNMENT version.

        Returns:
            A dict with `route`: the corrected identity and its unchanged current version summary.
            Supplying any measured fact or the site is refused with
            `material_change_requires_version` and the offending field, because those need a new
            version.
        """
        if not isinstance(route_reference, str) or not route_reference.strip():
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        route = self.config.routes.get(route_reference)
        if route is None:
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        if route.lifecycle_status != "ACTIVE":
            return _error(
                "route_retired",
                "That route is RETIRED; reinstate it before correcting its identity.",
                "route_reference",
            )
        for field_name, value in (
            ("distance_miles", distance_miles),
            ("elevation_gain_feet", elevation_gain_feet),
            ("difficulty_code", difficulty_code),
            ("typical_walking_minutes", typical_walking_minutes),
            ("route_kind", route_kind),
        ):
            if value is not None:
                return _error(
                    "material_change_requires_version",
                    "Distance, elevation gain, difficulty, walking time, kind and site are "
                    "changed by publishing a new version, not by correct_route.",
                    field_name,
                )
        if site_code is not None:
            return _error(
                "material_change_requires_version",
                "The route's site is changed by publishing a SITE_REASSIGNMENT version, not by "
                "correct_route.",
                "site_code",
            )
        if route_name is None and short_description is None:
            return _error(
                "invalid_parameter",
                "Supply route_name or short_description to correct.",
                None,
            )
        if route_name is not None:
            if not isinstance(route_name, str) or not route_name.strip():
                return _error(
                    "invalid_parameter", "route_name must be a non-empty string.", "route_name"
                )
            for other in self.config.routes.values():
                if (
                    other.route_reference != route.route_reference
                    and other.site_code == route.site_code
                    and other.route_name.strip().lower() == route_name.strip().lower()
                ):
                    return _error(
                        "duplicate_route_name",
                        "A route with that name already exists at this site.",
                        "route_name",
                    )
            route.route_name = route_name
        if short_description is not None:
            if not isinstance(short_description, str):
                return _error(
                    "invalid_parameter",
                    "short_description must be a string.",
                    "short_description",
                )
            route.short_description = short_description
        route.updated_at_utc = self._now()
        self.config.routes[route.route_reference] = route
        self._append_event(
            "ROUTE_CORRECTED",
            route_reference=route.route_reference,
            site_code=route.site_code,
            note="Corrected identity text for %s; published versions untouched." % route.route_name,
        )
        row = self._route_row(route)
        row.pop("citable", None)
        return {"route": row}

    @tool
    def retire_route(
        self,
        route_reference: str,
        expected_current_version_number: int,
        retirement_reason_code: str,
        note: str,
    ) -> dict:
        """Terminally retire a route identity so no version is citable while history stays readable.

        Args:
            route_reference: ACTIVE route to retire, e.g. RTE-000001.
            expected_current_version_number: The route's current version the caller last read, or 0
                when nothing is published; a mismatch is refused.
            retirement_reason_code: ROUTE_DECOMMISSIONED, TRAIL_REROUTED, DUPLICATE_RECORD or
                SEASON_ENDED.
            note: Why the route is retired; retained on the route and in the audit event.

        Returns:
            A dict with `route`: status RETIRED, the retained current version summary, `citable`
            false, retirement instants and reason, and `versions_retained`. Refused while the route
            still has an open draft.
        """
        if not isinstance(route_reference, str) or not route_reference.strip():
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        route = self.config.routes.get(route_reference)
        if route is None:
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        if route.lifecycle_status != "ACTIVE":
            return _error(
                "route_not_active", "That route is already RETIRED.", "route_reference"
            )
        if not isinstance(retirement_reason_code, str) or (
            retirement_reason_code not in RETIREMENT_REASON_CODES
        ):
            return _error(
                "invalid_parameter",
                "retirement_reason_code is not a recognized retirement reason code.",
                "retirement_reason_code",
            )
        if not isinstance(note, str) or not note.strip():
            return _error("invalid_parameter", "note must be a non-empty string.", "note")
        if not _is_int(expected_current_version_number) or int(
            expected_current_version_number
        ) < 0:
            return _error(
                "invalid_parameter",
                "expected_current_version_number must be an integer of 0 or more.",
                "expected_current_version_number",
            )
        if self._open_draft(route.route_reference) is not None:
            return _error(
                "draft_open",
                "Publish or discard the route's open draft before retiring it.",
                "route_reference",
            )
        current_number = route.current_version_number or 0
        if int(expected_current_version_number) != current_number:
            return _error(
                "stale_version_expectation",
                "expected_current_version_number does not match the route's current version; "
                "re-read the route and retry.",
                "expected_current_version_number",
            )
        now = self._now()
        route.lifecycle_status = "RETIRED"
        route.retired_at_utc = now
        route.retirement_reason_code = retirement_reason_code
        route.retirement_note = note
        route.updated_at_utc = now
        self.config.routes[route.route_reference] = route
        self._append_event(
            "ROUTE_RETIRED",
            route_reference=route.route_reference,
            site_code=route.site_code,
            version_number=route.current_version_number,
            reason_code=retirement_reason_code,
            note=note,
        )
        current = self._current_version(route)
        return {
            "route": {
                "route_reference": route.route_reference,
                "route_name": route.route_name,
                "site_code": route.site_code,
                "route_kind": route.route_kind,
                "lifecycle_status": route.lifecycle_status,
                "current_version_number": route.current_version_number,
                "citable": False,
                "retired_at_utc": route.retired_at_utc,
                "retired_at_local": _local_string(route.retired_at_utc),
                "retirement_reason_code": route.retirement_reason_code,
                "retirement_note": route.retirement_note,
                "reinstated_at_utc": route.reinstated_at_utc,
                "current_version": (
                    self._version_summary(current) if current is not None else None
                ),
                "versions_retained": len(self._route_versions(route.route_reference)),
            }
        }

    @tool
    def reinstate_route(self, route_reference: str, note: str) -> dict:
        """Reinstate a mistakenly RETIRED route so its latest version is citable again.

        Args:
            route_reference: RETIRED route to reinstate, e.g. RTE-000003.
            note: Why the retirement was mistaken; retained on the audit event.

        Returns:
            A dict with `route`: status ACTIVE, `citable` true, the retained retirement instant,
            reason and note, `reinstated_at_utc`/`reinstated_at_local` and the current version
            summary. Refused while the route's site is RETIRED.
        """
        if not isinstance(route_reference, str) or not route_reference.strip():
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        route = self.config.routes.get(route_reference)
        if route is None:
            return _error(
                "route_not_found",
                "No route is registered under that reference.",
                "route_reference",
            )
        if route.lifecycle_status == "ACTIVE":
            return _error(
                "route_not_retired", "That route is already ACTIVE.", "route_reference"
            )
        if not isinstance(note, str) or not note.strip():
            return _error("invalid_parameter", "note must be a non-empty string.", "note")
        site = self.config.sites.get(route.site_code)
        if site is None or site.lifecycle_status != "ACTIVE":
            return _error(
                "site_retired",
                "The route's site is retired; reinstate or reassign the site first.",
                "site_code",
            )
        now = self._now()
        route.lifecycle_status = "ACTIVE"
        route.reinstated_at_utc = now
        route.updated_at_utc = now
        self.config.routes[route.route_reference] = route
        self._append_event(
            "ROUTE_REINSTATED",
            route_reference=route.route_reference,
            site_code=route.site_code,
            version_number=route.current_version_number,
            reason_code=route.retirement_reason_code,
            note=note,
        )
        current = self._current_version(route)
        return {
            "route": {
                "route_reference": route.route_reference,
                "route_name": route.route_name,
                "site_code": route.site_code,
                "route_kind": route.route_kind,
                "lifecycle_status": route.lifecycle_status,
                "current_version_number": route.current_version_number,
                "citable": current is not None,
                "retired_at_utc": route.retired_at_utc,
                "retirement_reason_code": route.retirement_reason_code,
                "retirement_note": route.retirement_note,
                "reinstated_at_utc": route.reinstated_at_utc,
                "reinstated_at_local": _local_string(route.reinstated_at_utc),
                "current_version": (
                    {
                        "version_number": current.version_number,
                        "version_state": current.version_state,
                        "distance_miles": current.distance_miles,
                        "elevation_gain_feet": current.elevation_gain_feet,
                        "difficulty_code": current.difficulty_code,
                        "typical_walking_minutes": current.typical_walking_minutes,
                        "typical_walking_display": _display_minutes(
                            current.typical_walking_minutes
                        ),
                    }
                    if current is not None
                    else None
                ),
            }
        }


DATABASE_SCHEMA = [
    ParkSite,
    Route,
    RouteVersion,
    RouteVersionDraft,
    RouteEvent,
    MainModel,
]

TOOL_CLASS = TrailGuide
