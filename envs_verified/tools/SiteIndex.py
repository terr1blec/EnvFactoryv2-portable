"""SiteIndex - versioned site reference table for Tilden Survey's data steward.

Tilden Survey (Corvallis, Oregon) runs the Summer 2026 Rider Survey for Crescent
Valley Transit under study case CVT-2026-07. This member owns the site reference
table: the shared site codes S01-S12 mapped to zone codes Z1-Z3 with site type,
boarding band and status, a documented column manifest for discovery, and
numbered, checksummed reference-table versions that analysts pin for the
site-code join.
"""

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo ships with the supported runtime
    from zoneinfo import ZoneInfo

    _LOCAL_TZ = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover - deterministic PDT fallback
    _LOCAL_TZ = timezone(timedelta(hours=-7))


CASE_REFERENCE = "CVT-2026-07"
TIME_ZONE = "America/Los_Angeles"
CHECKSUM_ALGORITHM = "sha256"

SITE_CODE_CATALOG: List[str] = [
    "S01", "S02", "S03", "S04", "S05", "S06",
    "S07", "S08", "S09", "S10", "S11", "S12",
]
ZONE_CODES: List[Dict[str, str]] = [
    {"zone_code": "Z1", "zone_name": "North"},
    {"zone_code": "Z2", "zone_name": "Central"},
    {"zone_code": "Z3", "zone_name": "South"},
]
ZONE_CODE_SET: List[str] = ["Z1", "Z2", "Z3"]
SITE_TYPE_CODES: List[str] = [
    "TRANSIT_CENTER", "INTERMODAL_HUB", "PARK_AND_RIDE",
    "SHELTERED_STOP", "CURBSIDE_STOP",
]
BOARDING_BAND_CODES: List[Dict[str, str]] = [
    {"boarding_band_code": "HIGH", "range": "weekday boardings >= 1000"},
    {"boarding_band_code": "MEDIUM", "range": "weekday boardings 400-999"},
    {"boarding_band_code": "LOW", "range": "weekday boardings < 400"},
]
BOARDING_BAND_CODE_SET: List[str] = ["HIGH", "MEDIUM", "LOW"]
SITE_STATUS_CODES: List[str] = ["ACTIVE", "TEMPORARILY_CLOSED", "RETIRED"]
TABLE_COLUMNS: List[str] = [
    "site_code", "site_name", "zone_code",
    "site_type_code", "boarding_band_code", "site_status",
]
DATA_TYPES: List[str] = ["string", "integer", "boolean", "date"]
SEMANTIC_ROLES: List[str] = ["JOIN_KEY", "GROUPING_LABEL", "ATTRIBUTE", "DISPLAY"]
VERSION_STATUSES: List[str] = ["PUBLISHED", "SUPERSEDED", "WITHDRAWN"]
SUPERSESSION_REASON_CODES: List[str] = [
    "SITE_ATTRIBUTE_CORRECTED", "SITE_ADDED", "SITE_RETIRED",
    "COLUMN_DOCUMENTATION_CORRECTED", "BRIEF_SCOPE_CHANGED",
]
WITHDRAWAL_REASON_CODES: List[str] = [
    "PUBLISHED_IN_ERROR", "WRONG_BRIEF_SCOPE", "DUPLICATE_VERSION",
    "SUPERSEDED_BY_CORRECT_CASE",
]
BRIEF_CORRECTION_REASON_CODES: List[str] = [
    "WINDOW_CORRECTED", "SITE_SCOPE_CORRECTED", "ZONE_SCOPE_CORRECTED",
    "CLIENT_DETAIL_CORRECTED",
]
EVENT_TYPES: List[str] = [
    "BRIEF_SCOPE_RECORDED", "BRIEF_SCOPE_CORRECTED", "SITE_REGISTERED",
    "SITE_CORRECTED", "SITE_RETIRED", "COLUMNS_SAVED", "VERSION_PUBLISHED",
    "VERSION_SUPERSEDED", "VERSION_WITHDRAWN",
]
ENUMERATED_COLUMNS: List[str] = [
    "zone_code", "site_type_code", "boarding_band_code", "site_status",
]
COLUMN_ALLOWED_VALUES: Dict[str, List[str]] = {
    "zone_code": list(ZONE_CODE_SET),
    "site_type_code": list(SITE_TYPE_CODES),
    "boarding_band_code": list(BOARDING_BAND_CODE_SET),
    "site_status": list(SITE_STATUS_CODES),
}

SITE_FIXTURES: List[List[str]] = [
    ["S01", "Riverside Transit Center", "Z1", "TRANSIT_CENTER", "HIGH"],
    ["S02", "Oak Street Park & Ride", "Z1", "PARK_AND_RIDE", "MEDIUM"],
    ["S03", "Central Library Stop", "Z2", "CURBSIDE_STOP", "LOW"],
    ["S04", "Valley Junction Station", "Z2", "INTERMODAL_HUB", "HIGH"],
    ["S05", "Fifth & Monroe", "Z2", "SHELTERED_STOP", "MEDIUM"],
    ["S06", "Southgate Plaza", "Z3", "SHELTERED_STOP", "MEDIUM"],
    ["S07", "North Ridge Loop", "Z1", "CURBSIDE_STOP", "LOW"],
    ["S08", "University Commons", "Z2", "TRANSIT_CENTER", "HIGH"],
    ["S09", "Willow Creek Stop", "Z3", "CURBSIDE_STOP", "LOW"],
    ["S10", "Harvest Lane Park & Ride", "Z3", "PARK_AND_RIDE", "MEDIUM"],
    ["S11", "Market Street Stop", "Z2", "SHELTERED_STOP", "MEDIUM"],
    ["S12", "Ferndale Terminal", "Z3", "TRANSIT_CENTER", "HIGH"],
]


class _Refusal(Exception):
    """Internal control-flow exception carrying a public error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


def _require_text(value, field: str, code: str = "invalid_argument") -> str:
    if not isinstance(value, str):
        raise _Refusal(code, f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal(code, f"{field} must not be blank.", field)
    return value


def _require_int(value, field: str, code: str = "invalid_argument") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(code, f"{field} must be an integer.", field)
    return value


def _require_bool(value, field: str, code: str = "invalid_argument") -> bool:
    if not isinstance(value, bool):
        raise _Refusal(code, f"{field} must be a boolean.", field)
    return value


def _require_catalog(value, field: str, allowed: List[str], code: str = "invalid_code") -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(code, f"{field} must be one of {', '.join(allowed)}.", field)
    return value


def _require_text_list(value, field: str, allowed: List[str], code: str = "invalid_code") -> List[str]:
    if not isinstance(value, list):
        raise _Refusal(code, f"{field} must be a list of strings.", field)
    if not value:
        raise _Refusal(code, f"{field} must not be empty.", field)
    out: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise _Refusal(code, f"Every entry of {field} must be a non-blank string.", field)
        if item not in allowed:
            raise _Refusal(code, f"{field} entry {item} is not one of {', '.join(allowed)}.", field)
        if item in out:
            raise _Refusal(code, f"{field} must not repeat {item}.", field)
        out.append(item)
    return out


def _require_date(value, field: str) -> str:
    text = _require_text(value, field, "invalid_date")
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    if parsed.isoformat() != text:
        raise _Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    return text


def _parse_instant(value, field: str) -> datetime:
    text = _require_text(value, field, "invalid_instant")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal("invalid_instant", f"{field} must be an ISO-8601 instant with an offset.", field)
    if parsed.tzinfo is None:
        raise _Refusal("invalid_instant", f"{field} must carry a UTC offset.", field)
    return parsed.astimezone(timezone.utc)


def _to_local_iso(instant: str) -> str:
    parsed = datetime.fromisoformat(instant.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(_LOCAL_TZ).replace(microsecond=0).isoformat()


def _compute_checksum(columns, rows) -> str:
    """SHA-256 over the documented manifest followed by rows in site_code order."""
    lines: List[str] = []
    for column in sorted(columns, key=lambda c: c.position):
        allowed = ",".join(column.allowed_values) if column.allowed_values else "<NONE>"
        lines.append(
            "\t".join(
                [
                    "COLUMN",
                    str(column.position),
                    column.column_name,
                    column.data_type,
                    column.semantic_role,
                    allowed,
                    "true" if column.required else "false",
                    "true" if column.unique else "false",
                    "true" if column.filterable else "false",
                    column.description,
                ]
            )
        )
    for row in sorted(rows, key=lambda r: r.site_code):
        values = [
            row.site_code,
            row.site_name,
            row.zone_code,
            row.site_type_code,
            row.boarding_band_code,
            row.site_status,
            row.note,
        ]
        rendered = ["<NULL>" if value is None else str(value) for value in values]
        lines.append("\t".join(["ROW"] + rendered))
    payload = "\n".join(lines) + "\n"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _finding(check: str, code: str, message: str, site_code: Optional[str] = None,
             column_name: Optional[str] = None) -> Dict[str, Optional[str]]:
    return {
        "check": check,
        "code": code,
        "message": message,
        "site_code": site_code,
        "column_name": column_name,
    }


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class BriefScope(BaseModel):
    """Mirror of the engagement manager's committed brief scope."""

    case_reference: str = Field(description="Study case the brief covers.")
    client_name: str = Field(description="Client organization named on the brief.")
    study_title: str = Field(description="Study title as issued on the brief.")
    brief_version: int = Field(description="Brief version number issued by the engagement manager.")
    brief_issued_on: str = Field(description="Calendar date the brief version was issued (YYYY-MM-DD).")
    fieldwork_window_start: str = Field(description="First fieldwork date (YYYY-MM-DD).")
    fieldwork_window_end: str = Field(description="Last fieldwork date (YYYY-MM-DD).")
    site_scope: List[str] = Field(description="Ordered site codes in scope, each from S01-S12.")
    zone_scope: List[str] = Field(description="Ordered zone codes in scope, each Z1, Z2 or Z3.")
    revision_number: int = Field(description="1-based mirror revision within one brief version.")
    status: Literal["CURRENT", "SUPERSEDED"] = Field(description="CURRENT or SUPERSEDED.")
    superseded_by_revision: Optional[int] = Field(default=None, description="Revision that replaced this one.")
    reason_code: Optional[
        Literal["WINDOW_CORRECTED", "SITE_SCOPE_CORRECTED", "ZONE_SCOPE_CORRECTED", "CLIENT_DETAIL_CORRECTED"]
    ] = Field(default=None, description="Correction reason on revisions 2 and later.")
    note: Optional[str] = Field(default=None, description="Short free text recorded with the correction.")
    recorded_at: str = Field(description="UTC instant this revision was recorded.")
    updated_at: str = Field(description="UTC instant this revision was last touched.")


class Site(BaseModel):
    """One draft reference-table row keyed by the shared site code."""

    site_code: str = Field(description="Primary key and sole join key, one of S01-S12.")
    site_name: str = Field(description="Display name of the stop or station.")
    zone_code: Literal["Z1", "Z2", "Z3"] = Field(description="Zone the site belongs to.")
    site_type_code: Literal[
        "TRANSIT_CENTER", "INTERMODAL_HUB", "PARK_AND_RIDE", "SHELTERED_STOP", "CURBSIDE_STOP"
    ] = Field(description="Site type from the closed catalog.")
    boarding_band_code: Literal["HIGH", "MEDIUM", "LOW"] = Field(description="Weekday boarding band.")
    site_status: Literal["ACTIVE", "TEMPORARILY_CLOSED", "RETIRED"] = Field(description="Site status code.")
    note: Optional[str] = Field(default=None, description="Optional short steward note.")
    created_at: str = Field(description="UTC instant the draft row was registered.")
    updated_at: str = Field(description="UTC instant the draft row last changed.")


class ColumnDefinition(BaseModel):
    """One documented column of the draft reference table, in documented order."""

    column_name: str = Field(description="One of the six table columns.")
    position: int = Field(ge=1, strict=True, description="1-based position in the manifest.")
    data_type: Literal["string", "integer", "boolean", "date"] = Field(description="Declared data type.")
    semantic_role: Literal["JOIN_KEY", "GROUPING_LABEL", "ATTRIBUTE", "DISPLAY"] = Field(
        description="Role of the column for consumers."
    )
    allowed_values: Optional[List[str]] = Field(default=None, description="Closed catalog subset for zone/type/band/status; null for site_code and site_name.")
    required: bool = Field(strict=True, description="Whether the column must be non-null on every row.")
    unique: bool = Field(strict=True, description="Whether values must be unique across rows.")
    filterable: bool = Field(strict=True, description="Whether list_sites exposes this column as a filter.")
    description: str = Field(description="Short English description shown to analysts.")


class TableDraft(BaseModel):
    """The steward's mutable working header for the next publication."""

    primary_key: str = Field(default="site_code", description="Declared primary key of the draft table.")
    columns_saved_at: Optional[str] = Field(default=None, description="UTC instant the manifest was last replaced.")
    rows_saved_at: Optional[str] = Field(default=None, description="UTC instant a draft row last changed.")


class VersionRow(BaseModel):
    """Frozen per-version copy of one site row exactly as published."""

    site_code: str = Field(description="Frozen site code, unique within the version.")
    site_name: str = Field(description="Frozen display name.")
    zone_code: str = Field(description="Frozen zone code Z1, Z2 or Z3 as published.")
    site_type_code: str = Field(description="Frozen site type code.")
    boarding_band_code: str = Field(description="Frozen boarding band code.")
    site_status: str = Field(description="Frozen site status code.")
    note: Optional[str] = Field(default=None, description="Frozen steward note or null.")


class VersionColumn(BaseModel):
    """Frozen per-version copy of one documented column."""

    column_name: str = Field(description="Frozen column name.")
    position: int = Field(ge=1, strict=True, description="Frozen 1-based documented position.")
    data_type: str = Field(description="Frozen data type.")
    semantic_role: str = Field(description="Frozen semantic role.")
    allowed_values: Optional[List[str]] = Field(default=None, description="Frozen catalog subset for zone/type/band/status; null for site_code and site_name.")
    required: bool = Field(strict=True, description="Frozen required flag.")
    unique: bool = Field(strict=True, description="Frozen unique flag.")
    filterable: bool = Field(strict=True, description="Frozen filterable flag.")
    description: str = Field(description="Frozen column description.")


class ReferenceTableVersion(BaseModel):
    """The citable, immutable, numbered publication of the site reference table."""

    version_number: int = Field(description="Monotonic per-case version number.")
    case_reference: str = Field(description="Study case the version belongs to.")
    cited_brief_version: int = Field(description="Brief version the publication cites.")
    cited_brief_revision: int = Field(description="Mirror revision used by the readiness check and publication.")
    status: Literal["PUBLISHED", "SUPERSEDED", "WITHDRAWN"] = Field(description="Publication status.")
    published_at: str = Field(description="UTC instant of publication.")
    published_at_local: str = Field(description="Same instant rendered in America/Los_Angeles.")
    site_count: int = Field(ge=0, description="Number of frozen site rows.")
    column_count: int = Field(ge=0, description="Number of frozen documented columns.")
    zone_count: int = Field(ge=0, description="Number of distinct zone codes present.")
    content_sha256: str = Field(description="Lowercase hex SHA-256 of manifest plus rows.")
    checksum_algorithm: str = Field(default=CHECKSUM_ALGORITHM, description="Always sha256.")
    supersedes_version_number: Optional[int] = Field(default=None, description="Version this one replaced.")
    superseded_by_version_number: Optional[int] = Field(default=None, description="Version that replaced this one.")
    supersession_reason_code: Optional[
        Literal[
            "SITE_ATTRIBUTE_CORRECTED", "SITE_ADDED", "SITE_RETIRED",
            "COLUMN_DOCUMENTATION_CORRECTED", "BRIEF_SCOPE_CHANGED",
        ]
    ] = Field(default=None, description="Reason this version replaced its predecessor.")
    change_note: Optional[str] = Field(default=None, description="What changed relative to the predecessor.")
    withdrawal_reason_code: Optional[
        Literal["PUBLISHED_IN_ERROR", "WRONG_BRIEF_SCOPE", "DUPLICATE_VERSION", "SUPERSEDED_BY_CORRECT_CASE"]
    ] = Field(default=None, description="Reason the version was withdrawn.")
    withdrawal_note: Optional[str] = Field(default=None, description="Note recorded with the withdrawal.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of withdrawal.")
    rows: List[VersionRow] = Field(default_factory=list, description="Frozen site rows in site_code order.")
    columns: List[VersionColumn] = Field(default_factory=list, description="Frozen ordered column manifest.")


class ChangedField(BaseModel):
    """One field whose value changed during a draft mutation."""

    field: str = Field(description="Name of the changed field.")
    previous: Optional[str] = Field(default=None, description="Previous value rendered as text.")
    new: Optional[str] = Field(default=None, description="New value rendered as text.")


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _fixture_columns() -> List[ColumnDefinition]:
    return [
        ColumnDefinition(
            column_name="site_code", position=1, data_type="string", semantic_role="JOIN_KEY",
            allowed_values=None, required=True, unique=True, filterable=True,
            description="Shared site code S01-S12; the only join key.",
        ),
        ColumnDefinition(
            column_name="site_name", position=2, data_type="string", semantic_role="DISPLAY",
            allowed_values=None, required=True, unique=False, filterable=False,
            description="Display name of the stop or station.",
        ),
        ColumnDefinition(
            column_name="zone_code", position=3, data_type="string", semantic_role="GROUPING_LABEL",
            allowed_values=list(ZONE_CODE_SET), required=True, unique=False, filterable=True,
            description="Zone code; the only downstream grouping label.",
        ),
        ColumnDefinition(
            column_name="site_type_code", position=4, data_type="string", semantic_role="ATTRIBUTE",
            allowed_values=list(SITE_TYPE_CODES), required=True, unique=False, filterable=True,
            description="Site type code.",
        ),
        ColumnDefinition(
            column_name="boarding_band_code", position=5, data_type="string", semantic_role="ATTRIBUTE",
            allowed_values=list(BOARDING_BAND_CODE_SET), required=True, unique=False, filterable=True,
            description="Weekday boarding band code.",
        ),
        ColumnDefinition(
            column_name="site_status", position=6, data_type="string", semantic_role="ATTRIBUTE",
            allowed_values=list(SITE_STATUS_CODES), required=True, unique=False, filterable=True,
            description="Site status code.",
        ),
    ]


OPENING_ROW_INSTANT = "2026-07-02T17:30:00Z"

# The opening draft deliberately holds S01-S11 only: S12 still has to be registered
# with register_site before the next publication can freeze a complete S01-S12 lookup.
DRAFT_OMITTED_SITE = "S12"


def _fixture_sites() -> Dict[str, Site]:
    out: Dict[str, Site] = {}
    for code, name, zone, stype, band in SITE_FIXTURES:
        if code == DRAFT_OMITTED_SITE:
            continue
        out[code] = Site(
            site_code=code, site_name=name, zone_code=zone, site_type_code=stype,
            boarding_band_code=band, site_status="ACTIVE", note=None,
            created_at=OPENING_ROW_INSTANT, updated_at=OPENING_ROW_INSTANT,
        )
    return out


def _brief_key(case_reference: str, brief_version: int, revision_number: int) -> str:
    return f"{case_reference}#{brief_version}#{revision_number}"


def _fixture_brief_scopes() -> Dict[str, BriefScope]:
    row = BriefScope(
        case_reference=CASE_REFERENCE,
        client_name="Crescent Valley Transit",
        study_title="Summer 2026 Rider Survey",
        brief_version=2,
        brief_issued_on="2026-07-02",
        fieldwork_window_start="2026-07-06",
        fieldwork_window_end="2026-07-17",
        site_scope=list(SITE_CODE_CATALOG),
        zone_scope=list(ZONE_CODE_SET),
        revision_number=1,
        status="CURRENT",
        superseded_by_revision=None,
        reason_code=None,
        note=None,
        recorded_at="2026-07-02T17:10:00Z",
        updated_at="2026-07-02T17:10:00Z",
    )
    return {_brief_key(CASE_REFERENCE, 2, 1): row}


def _fixture_drafts() -> Dict[str, TableDraft]:
    return {
        CASE_REFERENCE: TableDraft(
            primary_key="site_code",
            columns_saved_at=OPENING_ROW_INSTANT,
            rows_saved_at=OPENING_ROW_INSTANT,
        )
    }


def _version_rows(band_overrides: Dict[str, str]) -> List[VersionRow]:
    rows: List[VersionRow] = []
    for code, name, zone, stype, band in SITE_FIXTURES:
        rows.append(
            VersionRow(
                site_code=code, site_name=name, zone_code=zone, site_type_code=stype,
                boarding_band_code=band_overrides.get(code, band), site_status="ACTIVE", note=None,
            )
        )
    return sorted(rows, key=lambda r: r.site_code)


def _version_columns() -> List[VersionColumn]:
    return [
        VersionColumn(
            column_name=c.column_name, position=c.position, data_type=c.data_type,
            semantic_role=c.semantic_role,
            allowed_values=list(c.allowed_values) if c.allowed_values else None,
            required=c.required, unique=c.unique, filterable=c.filterable,
            description=c.description,
        )
        for c in _fixture_columns()
    ]


def _build_version(
    version_number: int,
    published_at: str,
    rows: List[VersionRow],
    columns: List[VersionColumn],
    supersedes: Optional[int],
    superseded_by: Optional[int],
    supersession_reason_code: Optional[str],
    change_note: str,
) -> ReferenceTableVersion:
    return ReferenceTableVersion(
        version_number=version_number,
        case_reference=CASE_REFERENCE,
        cited_brief_version=2,
        cited_brief_revision=1,
        status="PUBLISHED" if superseded_by is None else "SUPERSEDED",
        published_at=published_at,
        published_at_local=_to_local_iso(published_at),
        site_count=len(rows),
        column_count=len(columns),
        zone_count=len({r.zone_code for r in rows}),
        content_sha256=_compute_checksum(columns, rows),
        checksum_algorithm=CHECKSUM_ALGORITHM,
        supersedes_version_number=supersedes,
        superseded_by_version_number=superseded_by,
        supersession_reason_code=supersession_reason_code,
        change_note=change_note,
        rows=rows,
        columns=columns,
    )


def _fixture_versions() -> Dict[str, ReferenceTableVersion]:
    columns = _version_columns()
    v1 = _build_version(
        1, "2026-07-08T16:40:00Z", _version_rows({"S05": "LOW"}), columns,
        None, 2, None, "Initial publication of the S01-S12 site lookup for brief version 2.",
    )
    v2 = _build_version(
        2, "2026-07-11T17:05:00Z", _version_rows({"S05": "HIGH"}), columns,
        1, 3, "SITE_ATTRIBUTE_CORRECTED", "S05 boarding band re-keyed from LOW to HIGH.",
    )
    v3 = _build_version(
        3, "2026-07-15T18:20:00Z", _version_rows({}), columns,
        2, None, "SITE_ATTRIBUTE_CORRECTED", "S05 boarding band corrected to MEDIUM; column manifest unchanged.",
    )
    return {"1": v1, "2": v2, "3": v3}


def _fixture_events() -> "Dict[str, VersionEvent]":
    seeds = [
        ("EV-000001", "VERSION_PUBLISHED", 1, "2026-07-08T16:40:00Z", None,
         "Initial publication of the S01-S12 site lookup."),
        ("EV-000002", "VERSION_SUPERSEDED", 1, "2026-07-11T17:05:00Z", "SITE_ATTRIBUTE_CORRECTED",
         "Replaced by version 2."),
        ("EV-000003", "VERSION_PUBLISHED", 2, "2026-07-11T17:05:00Z", None,
         "S05 boarding band re-keyed from LOW to HIGH."),
        ("EV-000004", "VERSION_SUPERSEDED", 2, "2026-07-15T18:20:00Z", "SITE_ATTRIBUTE_CORRECTED",
         "Replaced by version 3."),
        ("EV-000005", "VERSION_PUBLISHED", 3, "2026-07-15T18:20:00Z", None,
         "S05 boarding band corrected to MEDIUM; column manifest unchanged."),
    ]
    out: Dict[str, VersionEvent] = {}
    for event_id, event_type, version_number, at, reason_code, note in seeds:
        out[event_id] = VersionEvent(
            event_id=event_id, event_type=event_type, case_reference=CASE_REFERENCE,
            version_number=version_number, brief_version=None, brief_revision=None,
            site_code=None, at=at, reason_code=reason_code, changed_fields=[], note=note,
        )
    return out


class VersionEvent(BaseModel):
    """Append-only audit entry for one steward act."""

    event_id: str = Field(description="Opaque monotonic event identifier, e.g. EV-000017.")
    event_type: Literal[
        "BRIEF_SCOPE_RECORDED", "BRIEF_SCOPE_CORRECTED", "SITE_REGISTERED",
        "SITE_CORRECTED", "SITE_RETIRED", "COLUMNS_SAVED", "VERSION_PUBLISHED",
        "VERSION_SUPERSEDED", "VERSION_WITHDRAWN",
    ] = Field(description="Kind of steward act recorded.")
    case_reference: str = Field(description="Study case the event belongs to.")
    version_number: Optional[int] = Field(default=None, description="Reference-table version involved, if any.")
    brief_version: Optional[int] = Field(default=None, description="Brief version involved for mirror events.")
    brief_revision: Optional[int] = Field(default=None, description="Mirror revision involved for mirror events.")
    site_code: Optional[str] = Field(default=None, description="Site code involved, if any.")
    at: str = Field(description="UTC instant of the event.")
    reason_code: Optional[str] = Field(default=None, description="Reason code recorded with the act, if any.")
    changed_fields: List[ChangedField] = Field(default_factory=list, description="Changed fields with old and new values.")
    note: Optional[str] = Field(default=None, description="Short note recorded with the act.")


def _validate_column_manifest(columns, rows, *, complete: bool) -> None:
    """One metadata contract for loading, authoring and public manifest replacement.

    A draft may omit columns awaiting documentation; a publication or public save
    must be complete. Neither may invent a schema the public writer cannot accept.
    """
    seen = set()
    positions = set()
    for column in columns:
        name = _require_catalog(column.column_name, "column_name", TABLE_COLUMNS, "unknown_column")
        if name in seen:
            raise _Refusal("duplicate_column", f"Column {name} appears more than once.", "columns")
        seen.add(name)
        if column.position in positions:
            raise _Refusal("invalid_columns", "Column manifest positions must be unique.", "columns")
        positions.add(column.position)
        _require_catalog(column.data_type, "data_type", DATA_TYPES, "invalid_data_type")
        role = _require_catalog(column.semantic_role, "semantic_role", SEMANTIC_ROLES, "invalid_semantic_role")
        _require_text(column.description, "description", "invalid_columns")
        if name == "site_code":
            if role != "JOIN_KEY":
                raise _Refusal("join_key_role_missing", "site_code must carry the JOIN_KEY semantic_role.", "columns")
            if not column.required or not column.unique:
                raise _Refusal("join_key_not_unique", "site_code must be declared required and unique.", "columns")
        elif role == "JOIN_KEY":
            raise _Refusal("join_key_role_missing", f"Only site_code may hold the JOIN_KEY role; column {name} cannot.", "columns")
        allowed = column.allowed_values
        if name in ENUMERATED_COLUMNS:
            if not allowed:
                raise _Refusal("enumerated_column_without_allowed_values", f"Enumerated column {name} must declare its allowed_values.", "columns")
            _require_text_list(allowed, f"{name}.allowed_values", COLUMN_ALLOWED_VALUES[name], "invalid_allowed_values")
        elif allowed is not None:
            raise _Refusal("unexpected_allowed_values", f"Column {name} is not enumerated; its allowed_values must be null.", "columns")
        if allowed is not None:
            for row in rows:
                value = getattr(row, name)
                if value is not None and value not in allowed:
                    raise _Refusal("column_values_outside_allowed", f"Row {row.site_code} holds {name} value {value}, outside its allowed_values.", "columns")
    if complete:
        missing = [name for name in TABLE_COLUMNS if name not in seen]
        if missing:
            raise _Refusal("undocumented_column", f"The manifest omits table column(s) {', '.join(missing)}; every table column must be documented exactly once.", "columns")
    if len(seen) == len(TABLE_COLUMNS) and positions != set(range(1, len(columns) + 1)):
        raise _Refusal("invalid_columns", "A complete manifest must use contiguous 1-based positions.", "columns")


class MainModel(BaseModel):
    """Complete SiteIndex state for study case CVT-2026-07."""

    current_time: str = Field(default="2026-07-20T16:00:00+00:00", description="Runtime clock, UTC ISO-8601.")
    event_seq: int = Field(default=5, ge=0, description="Last allocated audit event sequence.")
    brief_scopes: Dict[str, BriefScope] = Field(
        default_factory=_fixture_brief_scopes, description="Brief mirrors keyed case#brief_version#revision."
    )
    sites: Dict[str, Site] = Field(default_factory=_fixture_sites, description="Draft site rows keyed by site_code.")
    columns: Dict[str, ColumnDefinition] = Field(
        default_factory=lambda: {c.column_name: c for c in _fixture_columns()},
        description="Draft column manifest keyed by column_name.",
    )
    drafts: Dict[str, TableDraft] = Field(
        default_factory=_fixture_drafts, description="Draft table header per case."
    )
    versions: Dict[str, ReferenceTableVersion] = Field(
        default_factory=_fixture_versions, description="Reference-table versions keyed by version_number."
    )
    events: Dict[str, VersionEvent] = Field(
        default_factory=_fixture_events, description="Append-only audit events keyed by event_id."
    )

    @model_validator(mode="after")
    def validate_manifests(self):
        try:
            for key, column in self.columns.items():
                if key != column.column_name:
                    raise ValueError(f"Column key {key!r} does not match column_name {column.column_name!r}.")
            # Row corrections can temporarily outgrow a draft's documented subset.
            # That is a readiness finding, not an invalid schema or unloadable state.
            _validate_column_manifest(self.columns.values(), (), complete=False)
            for draft in self.drafts.values():
                if draft.primary_key != "site_code":
                    raise ValueError("The declared primary key must be site_code.")
            for version in self.versions.values():
                _validate_column_manifest(version.columns, version.rows, complete=True)
        except _Refusal as exc:
            raise ValueError(exc.payload["error"]["message"]) from exc
        return self


DATABASE_SCHEMA = [
    BriefScope,
    Site,
    ColumnDefinition,
    TableDraft,
    VersionRow,
    VersionColumn,
    ReferenceTableVersion,
    ChangedField,
    VersionEvent,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/brief_scopes", "/sites", "/columns", "/drafts", "/versions"],
    "advance": [],
    "protected": ["/current_time", "/event_seq", "/events"],
    "collections": {
        "/sites": {"key": "site_code"},
        "/columns": {"key": "column_name"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of this member's state."""
    model = MainModel.model_validate(after)
    if mode == "seed":
        try:
            _validate_column_manifest(model.columns.values(), model.sites.values(), complete=False)
        except _Refusal as exc:
            raise ValueError(exc.payload["error"]["message"]) from exc
    sites = after.get("sites") or {}
    for key, row in sites.items():
        code = row.get("site_code")
        if code != key:
            raise ValueError(f"Site row key {key!r} does not match site_code {code!r}.")
        if code not in SITE_CODE_CATALOG:
            raise ValueError(f"Site {code!r} is outside the shared S01-S12 catalog.")
        if row.get("zone_code") not in ZONE_CODE_SET:
            raise ValueError(f"Site {code!r} zone_code {row.get('zone_code')!r} is not Z1, Z2 or Z3.")
        if row.get("site_type_code") not in SITE_TYPE_CODES:
            raise ValueError(f"Site {code!r} site_type_code {row.get('site_type_code')!r} is not in the catalog.")
        if row.get("boarding_band_code") not in BOARDING_BAND_CODE_SET:
            raise ValueError(f"Site {code!r} boarding_band_code {row.get('boarding_band_code')!r} is not in the catalog.")
        if row.get("site_status") not in SITE_STATUS_CODES:
            raise ValueError(f"Site {code!r} site_status {row.get('site_status')!r} is not in the catalog.")


    scopes = after.get("brief_scopes") or {}
    current_counts: Dict[str, int] = {}
    for key, scope in scopes.items():
        if scope.get("case_reference") != CASE_REFERENCE:
            raise ValueError(f"Brief mirror {key!r} names case {scope.get('case_reference')!r}; only {CASE_REFERENCE} is held.")
        for code in scope.get("site_scope") or []:
            if code not in SITE_CODE_CATALOG:
                raise ValueError(f"Brief mirror {key!r} site_scope entry {code!r} is outside S01-S12.")
        for zone in scope.get("zone_scope") or []:
            if zone not in ZONE_CODE_SET:
                raise ValueError(f"Brief mirror {key!r} zone_scope entry {zone!r} is not Z1, Z2 or Z3.")
        if scope.get("status") == "CURRENT":
            ident = f"{scope.get('case_reference')}#{scope.get('brief_version')}"
            current_counts[ident] = current_counts.get(ident, 0) + 1
    for ident, count in current_counts.items():
        if count > 1:
            raise ValueError(f"Brief version {ident} has {count} CURRENT mirror revisions; exactly one is allowed.")

    versions = after.get("versions") or {}
    published: Dict[str, int] = {}
    for key, version in versions.items():
        number = version.get("version_number")
        if str(number) != str(key):
            raise ValueError(f"Version key {key!r} does not match version_number {number!r}.")
        rows = version.get("rows") or []
        cols = version.get("columns") or []
        if version.get("site_count") != len(rows):
            raise ValueError(f"Version {number} site_count {version.get('site_count')!r} does not match its {len(rows)} frozen rows.")
        if version.get("column_count") != len(cols):
            raise ValueError(f"Version {number} column_count {version.get('column_count')!r} does not match its {len(cols)} frozen columns.")
        zones = {r.get("zone_code") for r in rows}
        if version.get("zone_count") != len(zones):
            raise ValueError(f"Version {number} zone_count {version.get('zone_count')!r} does not match its {len(zones)} distinct zone codes.")
        for row in rows:
            if row.get("site_code") not in SITE_CODE_CATALOG:
                raise ValueError(f"Version {number} freezes site code {row.get('site_code')!r}, outside S01-S12.")
            if row.get("zone_code") not in ZONE_CODE_SET:
                raise ValueError(f"Version {number} freezes site {row.get('site_code')} in zone {row.get('zone_code')!r}.")
        case = version.get("case_reference")
        if case != CASE_REFERENCE:
            raise ValueError(f"Version {number} names case {case!r}; only {CASE_REFERENCE} is held.")
        brief_ident = f"{case}#{version.get('cited_brief_version')}"
        if not any(k.startswith(brief_ident + "#") for k in scopes):
            raise ValueError(
                f"Version {number} cites brief version {version.get('cited_brief_version')}, which has no mirrored brief scope."
            )
        if version.get("status") == "PUBLISHED":
            published[case] = published.get(case, 0) + 1
        predecessor = version.get("supersedes_version_number")
        if predecessor is not None:
            prior = versions.get(str(predecessor))
            if prior is None:
                raise ValueError(f"Version {number} supersedes version {predecessor}, which does not exist.")
            if prior.get("superseded_by_version_number") != number:
                raise ValueError(
                    f"Version {predecessor} must record superseded_by_version_number {number} to match version {number}'s supersedes link."
                )
    for case, count in published.items():
        if count > 1:
            raise ValueError(f"Case {case} has {count} PUBLISHED versions; exactly one is allowed.")


def _optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _require_text(value, field)


def _render(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, list):
        return ",".join(str(item) for item in value)
    return str(value)


def _append_event(
    state: MainModel,
    event_type: str,
    case_reference: str,
    version_number: Optional[int] = None,
    brief_version: Optional[int] = None,
    brief_revision: Optional[int] = None,
    site_code: Optional[str] = None,
    reason_code: Optional[str] = None,
    changed_fields: Optional[List[ChangedField]] = None,
    note: Optional[str] = None,
) -> VersionEvent:
    """Append one audit event to a state object and bump its event counter."""
    seq = state.event_seq
    while f"EV-{seq + 1:06d}" in state.events:
        seq += 1
    event_id = f"EV-{seq + 1:06d}"
    state.event_seq = seq + 1
    event = VersionEvent(
        event_id=event_id,
        event_type=event_type,
        case_reference=case_reference,
        version_number=version_number,
        brief_version=brief_version,
        brief_revision=brief_revision,
        site_code=site_code,
        at=state.current_time,
        reason_code=reason_code,
        changed_fields=list(changed_fields or []),
        note=note,
    )
    state.events[event_id] = event
    return event


class SiteIndex:
    """Versioned site reference table for Tilden Survey's data steward."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- helpers ---------------------------------------------------------

    def _require_case(self, case_reference) -> str:
        text = _require_text(case_reference, "case_reference", "invalid_case_reference")
        if text != CASE_REFERENCE:
            raise _Refusal(
                "unknown_case_reference",
                f"Case {text} is not held by this reference-table registry; only {CASE_REFERENCE} is.",
                "case_reference",
            )
        return text

    def _current_scope(self, case_reference: str, brief_version: int) -> Optional[BriefScope]:
        for key in sorted(self.config.brief_scopes):
            scope = self.config.brief_scopes[key]
            if (
                scope.case_reference == case_reference
                and scope.brief_version == brief_version
                and scope.status == "CURRENT"
            ):
                return scope
        return None

    def _add_event(
        self,
        event_type: str,
        case_reference: str,
        version_number: Optional[int] = None,
        brief_version: Optional[int] = None,
        brief_revision: Optional[int] = None,
        site_code: Optional[str] = None,
        reason_code: Optional[str] = None,
        changed_fields: Optional[List[ChangedField]] = None,
        note: Optional[str] = None,
    ) -> VersionEvent:
        return _append_event(
            self.config,
            event_type,
            case_reference,
            version_number=version_number,
            brief_version=brief_version,
            brief_revision=brief_revision,
            site_code=site_code,
            reason_code=reason_code,
            changed_fields=changed_fields,
            note=note,
        )

    def _draft_rows(self) -> List[Site]:
        return [self.config.sites[key] for key in sorted(self.config.sites)]

    def _draft_columns(self) -> List[ColumnDefinition]:
        return sorted(self.config.columns.values(), key=lambda c: (c.position, c.column_name))

    def _row_dict(self, row) -> dict:
        return {
            "site_code": row.site_code,
            "site_name": row.site_name,
            "zone_code": row.zone_code,
            "site_type_code": row.site_type_code,
            "boarding_band_code": row.boarding_band_code,
            "site_status": row.site_status,
            "note": row.note,
        }

    def _column_dict(self, column) -> dict:
        return {
            "column_name": column.column_name,
            "position": column.position,
            "data_type": column.data_type,
            "semantic_role": column.semantic_role,
            "allowed_values": list(column.allowed_values) if column.allowed_values is not None else None,
            "required": column.required,
            "unique": column.unique,
            "filterable": column.filterable,
            "description": column.description,
        }

    def _current_version(self, case_reference: str) -> Optional[ReferenceTableVersion]:
        found: Optional[ReferenceTableVersion] = None
        for key in sorted(self.config.versions, key=lambda k: int(k)):
            version = self.config.versions[key]
            if version.case_reference == case_reference and version.status == "PUBLISHED":
                found = version
        return found

    def _version(self, case_reference: str, version_number) -> ReferenceTableVersion:
        number = _require_int(version_number, "version_number")
        version = self.config.versions.get(str(number))
        if version is None or version.case_reference != case_reference:
            raise _Refusal(
                "unknown_version",
                f"Case {case_reference} has no reference-table version {number}.",
                "version_number",
            )
        return version

    def _scope_dict(self, scope: BriefScope) -> dict:
        return {
            "case_reference": scope.case_reference,
            "brief_version": scope.brief_version,
            "revision_number": scope.revision_number,
            "status": scope.status,
            "client_name": scope.client_name,
            "study_title": scope.study_title,
            "brief_issued_on": scope.brief_issued_on,
            "fieldwork_window_start": scope.fieldwork_window_start,
            "fieldwork_window_end": scope.fieldwork_window_end,
            "site_scope": list(scope.site_scope),
            "zone_scope": list(scope.zone_scope),
            "superseded_by_revision": scope.superseded_by_revision,
            "reason_code": scope.reason_code,
            "note": scope.note,
            "recorded_at": scope.recorded_at,
            "updated_at": scope.updated_at,
        }

    # -- closed catalogs -------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Read every closed catalog this registry accepts, before any write or pin.

        Returns:
            The shared site-code, zone, site-type, boarding-band and site-status catalogs, the six
            documented table columns, allowed data types, semantic roles, version statuses, reason
            codes and the checksum algorithm, so callers pass only valid codes.
        """
        return {
            "case_reference_default": CASE_REFERENCE,
            "time_zone": TIME_ZONE,
            "checksum_algorithm": CHECKSUM_ALGORITHM,
            "site_code_catalog": list(SITE_CODE_CATALOG),
            "zone_codes": [dict(zone) for zone in ZONE_CODES],
            "site_type_codes": list(SITE_TYPE_CODES),
            "boarding_band_codes": [dict(band) for band in BOARDING_BAND_CODES],
            "site_status_codes": list(SITE_STATUS_CODES),
            "table_columns": list(TABLE_COLUMNS),
            "data_types": list(DATA_TYPES),
            "semantic_roles": list(SEMANTIC_ROLES),
            "version_statuses": list(VERSION_STATUSES),
            "supersession_reason_codes": list(SUPERSESSION_REASON_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "brief_correction_reason_codes": list(BRIEF_CORRECTION_REASON_CODES),
        }

    # -- brief mirror ----------------------------------------------------

    @tool
    def record_brief_scope(
        self,
        case_reference: str,
        brief_version: int,
        client_name: str,
        study_title: str,
        brief_issued_on: str,
        fieldwork_window_start: str,
        fieldwork_window_end: str,
        site_scope: List[str],
        zone_scope: List[str],
        note: Optional[str] = None,
    ) -> dict:
        """Mirror an issued brief version so publications cite a concrete scope.

        Args:
            case_reference: Study case the brief covers; CVT-2026-07.
            brief_version: Positive brief version number issued by the engagement manager; 2 at opening.
            client_name: Client organization named on the brief.
            study_title: Study title as issued on the brief.
            brief_issued_on: Issue date, YYYY-MM-DD.
            fieldwork_window_start: First fieldwork date, YYYY-MM-DD.
            fieldwork_window_end: Last fieldwork date, YYYY-MM-DD.
            site_scope: Ordered site codes in scope, each S01-S12, no repeats.
            zone_scope: Ordered zone codes in scope, each Z1-Z3, no repeats.
            note: Optional short note stored on the mirror and its audit event.

        Returns:
            The stored mirror revision 1 with status CURRENT, its window, scopes and recorded_at.
            Refuses with brief_scope_exists when the brief version is already mirrored.
        """
        try:
            case = self._require_case(case_reference)
            version = _require_int(brief_version, "brief_version", "invalid_brief_version")
            if version < 1:
                raise _Refusal("invalid_brief_version", "brief_version must be a positive integer.", "brief_version")
            if self._current_scope(case, version) is not None or any(
                s.case_reference == case and s.brief_version == version for s in self.config.brief_scopes.values()
            ):
                raise _Refusal(
                    "brief_scope_exists",
                    f"Brief version {version} is already mirrored for case {case}; use correct_brief_scope to record a correction.",
                    "brief_version",
                )
            client = _require_text(client_name, "client_name")
            title = _require_text(study_title, "study_title")
            issued = _require_date(brief_issued_on, "brief_issued_on")
            start = _require_date(fieldwork_window_start, "fieldwork_window_start")
            end = _require_date(fieldwork_window_end, "fieldwork_window_end")
            if end < start:
                raise _Refusal(
                    "invalid_fieldwork_window",
                    f"fieldwork_window_end {end} precedes fieldwork_window_start {start}.",
                    "fieldwork_window_end",
                )
            if issued > start:
                raise _Refusal(
                    "invalid_fieldwork_window",
                    f"brief_issued_on {issued} is after fieldwork_window_start {start}.",
                    "brief_issued_on",
                )
            sites = _require_text_list(site_scope, "site_scope", SITE_CODE_CATALOG)
            zones = _require_text_list(zone_scope, "zone_scope", ZONE_CODE_SET)
            note_text = _optional_text(note, "note")
            scope = BriefScope(
                case_reference=case,
                client_name=client,
                study_title=title,
                brief_version=version,
                brief_issued_on=issued,
                fieldwork_window_start=start,
                fieldwork_window_end=end,
                site_scope=sites,
                zone_scope=zones,
                revision_number=1,
                status="CURRENT",
                superseded_by_revision=None,
                reason_code=None,
                note=note_text,
                recorded_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            self.config.brief_scopes[_brief_key(case, version, 1)] = scope
            self._add_event(
                "BRIEF_SCOPE_RECORDED", case, brief_version=version, brief_revision=1, note=note_text
            )
            return self._scope_dict(scope)
        except _Refusal as exc:
            return exc.payload

    @tool
    def correct_brief_scope(
        self,
        case_reference: str,
        brief_version: int,
        reason_code: str,
        note: str,
        fieldwork_window_start: Optional[str] = None,
        fieldwork_window_end: Optional[str] = None,
        site_scope: Optional[List[str]] = None,
        zone_scope: Optional[List[str]] = None,
        client_name: Optional[str] = None,
        study_title: Optional[str] = None,
    ) -> dict:
        """Append a corrected mirror revision, keeping the earlier revision readable.

        Args:
            case_reference: Study case of the mirror to correct; CVT-2026-07.
            brief_version: Mirrored brief version being corrected; 2 at opening.
            reason_code: WINDOW_CORRECTED, SITE_SCOPE_CORRECTED, ZONE_SCOPE_CORRECTED or CLIENT_DETAIL_CORRECTED.
            note: Short explanation stored on the new revision and its audit event.
            fieldwork_window_start: Replacement first fieldwork date, YYYY-MM-DD; omit to keep.
            fieldwork_window_end: Replacement last fieldwork date, YYYY-MM-DD; omit to keep.
            site_scope: Replacement ordered site codes S01-S12; omit to keep. Replaces the whole list.
            zone_scope: Replacement ordered zone codes Z1-Z3; omit to keep. Replaces the whole list.
            client_name: Replacement client organization name; omit to keep.
            study_title: Replacement study title; omit to keep.

        Returns:
            The new CURRENT revision with supersedes_revision_number, the merged window and scopes,
            reason_code and recorded_at. Publications that cited the earlier revision are untouched.
        """
        try:
            case = self._require_case(case_reference)
            version = _require_int(brief_version, "brief_version", "invalid_brief_version")
            current = self._current_scope(case, version)
            if current is None:
                raise _Refusal(
                    "brief_scope_not_found",
                    f"No mirror exists for brief version {version} of case {case}; record it with record_brief_scope.",
                    "brief_version",
                )
            reason = _require_catalog(reason_code, "reason_code", BRIEF_CORRECTION_REASON_CODES, "invalid_reason_code")
            note_text = _require_text(note, "note")
            supplied = [
                fieldwork_window_start, fieldwork_window_end, site_scope,
                zone_scope, client_name, study_title,
            ]
            if all(value is None for value in supplied):
                raise _Refusal(
                    "no_fields_supplied",
                    "Supply at least one of fieldwork_window_start, fieldwork_window_end, site_scope, zone_scope, client_name or study_title.",
                    "note",
                )
            start = current.fieldwork_window_start
            end = current.fieldwork_window_end
            sites = list(current.site_scope)
            zones = list(current.zone_scope)
            client = current.client_name
            title = current.study_title
            changed: List[ChangedField] = []
            if fieldwork_window_start is not None:
                new_start = _require_date(fieldwork_window_start, "fieldwork_window_start")
                if new_start != start:
                    changed.append(ChangedField(field="fieldwork_window_start", previous=start, new=new_start))
                start = new_start
            if fieldwork_window_end is not None:
                new_end = _require_date(fieldwork_window_end, "fieldwork_window_end")
                if new_end != end:
                    changed.append(ChangedField(field="fieldwork_window_end", previous=end, new=new_end))
                end = new_end
            if end < start:
                raise _Refusal(
                    "invalid_fieldwork_window",
                    f"fieldwork_window_end {end} precedes fieldwork_window_start {start}.",
                    "fieldwork_window_end",
                )
            if current.brief_issued_on > start:
                raise _Refusal(
                    "invalid_fieldwork_window",
                    f"The brief issue date {current.brief_issued_on} is after fieldwork_window_start {start}.",
                    "fieldwork_window_start",
                )
            if site_scope is not None:
                new_sites = _require_text_list(site_scope, "site_scope", SITE_CODE_CATALOG)
                if new_sites != sites:
                    changed.append(ChangedField(field="site_scope", previous=_render(sites), new=_render(new_sites)))
                sites = new_sites
            if zone_scope is not None:
                new_zones = _require_text_list(zone_scope, "zone_scope", ZONE_CODE_SET)
                if new_zones != zones:
                    changed.append(ChangedField(field="zone_scope", previous=_render(zones), new=_render(new_zones)))
                zones = new_zones
            if client_name is not None:
                new_client = _require_text(client_name, "client_name")
                if new_client != client:
                    changed.append(ChangedField(field="client_name", previous=client, new=new_client))
                client = new_client
            if study_title is not None:
                new_title = _require_text(study_title, "study_title")
                if new_title != title:
                    changed.append(ChangedField(field="study_title", previous=title, new=new_title))
                title = new_title
            if not changed:
                raise _Refusal(
                    "no_changes",
                    "The supplied values match the current revision; nothing to correct.",
                    "note",
                )
            revision = current.revision_number + 1
            new_scope = BriefScope(
                case_reference=case,
                client_name=client,
                study_title=title,
                brief_version=version,
                brief_issued_on=current.brief_issued_on,
                fieldwork_window_start=start,
                fieldwork_window_end=end,
                site_scope=sites,
                zone_scope=zones,
                revision_number=revision,
                status="CURRENT",
                superseded_by_revision=None,
                reason_code=reason,
                note=note_text,
                recorded_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            prior = current.model_copy(update={"status": "SUPERSEDED", "superseded_by_revision": revision})
            self.config.brief_scopes[_brief_key(case, version, current.revision_number)] = prior
            self.config.brief_scopes[_brief_key(case, version, revision)] = new_scope
            self._add_event(
                "BRIEF_SCOPE_CORRECTED",
                case,
                brief_version=version,
                brief_revision=revision,
                reason_code=reason,
                changed_fields=changed,
                note=note_text,
            )
            payload = self._scope_dict(new_scope)
            payload["supersedes_revision_number"] = current.revision_number
            return payload
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_brief_scopes(
        self,
        case_reference: str,
        brief_version: Optional[int] = None,
        include_superseded: Optional[bool] = True,
    ) -> dict:
        """List mirrored brief revisions so a citation can be traced to the scope used.

        Args:
            case_reference: Study case to list mirrors for; CVT-2026-07.
            brief_version: Restrict to one brief version number; omit for every mirrored version.
            include_superseded: Include SUPERSEDED revisions; defaults to true.

        Returns:
            items newest brief version first and newest revision first, each with status, window,
            site_scope_count, zone_scope, reason_code, superseded_by_revision and recorded_at, plus total.
        """
        try:
            case = self._require_case(case_reference)
            include = True if include_superseded is None else _require_bool(include_superseded, "include_superseded")
            wanted: Optional[int] = None
            if brief_version is not None:
                wanted = _require_int(brief_version, "brief_version", "invalid_brief_version")
            rows = [
                scope
                for scope in self.config.brief_scopes.values()
                if scope.case_reference == case and (wanted is None or scope.brief_version == wanted)
            ]
            if not include:
                rows = [scope for scope in rows if scope.status == "CURRENT"]
            rows.sort(key=lambda s: (s.brief_version, s.revision_number), reverse=True)
            items = [
                {
                    "case_reference": scope.case_reference,
                    "brief_version": scope.brief_version,
                    "revision_number": scope.revision_number,
                    "status": scope.status,
                    "fieldwork_window_start": scope.fieldwork_window_start,
                    "fieldwork_window_end": scope.fieldwork_window_end,
                    "site_scope_count": len(scope.site_scope),
                    "zone_scope": list(scope.zone_scope),
                    "reason_code": scope.reason_code,
                    "superseded_by_revision": scope.superseded_by_revision,
                    "recorded_at": scope.recorded_at,
                }
                for scope in rows
            ]
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.payload

    # -- draft ---------------------------------------------------------

    def _draft_citation(self) -> tuple:
        candidates = [
            scope
            for scope in self.config.brief_scopes.values()
            if scope.case_reference == CASE_REFERENCE and scope.status == "CURRENT"
        ]
        if not candidates:
            return (None, None)
        candidates.sort(key=lambda s: (s.brief_version, s.revision_number))
        latest = candidates[-1]
        return (latest.brief_version, latest.revision_number)

    @tool
    def get_table_draft(self, case_reference: str) -> dict:
        """Read the mutable draft the next publication would freeze.

        Args:
            case_reference: Study case whose draft is read; CVT-2026-07.

        Returns:
            primary_key, cited_brief_version and cited_brief_revision the draft would cite, the current
            published version number, counts, rows_saved_at, columns_saved_at, the site rows in
            site_code order and the ordered column manifest, so the steward sees exactly what the next
            publication would freeze.
        """
        try:
            case = self._require_case(case_reference)
            draft = self.config.drafts.get(case) or TableDraft(primary_key="site_code")
            rows = self._draft_rows()
            columns = self._draft_columns()
            current = self._current_version(case)
            brief_version, brief_revision = self._draft_citation()
            return {
                "case_reference": case,
                "primary_key": draft.primary_key,
                "cited_brief_version": brief_version,
                "cited_brief_revision": brief_revision,
                "current_published_version_number": current.version_number if current else None,
                "site_count": len(rows),
                "zone_count": len({row.zone_code for row in rows}),
                "rows_saved_at": draft.rows_saved_at,
                "columns_saved_at": draft.columns_saved_at,
                "rows": [self._row_dict(row) for row in rows],
                "columns": [self._column_dict(column) for column in columns],
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def register_site(
        self,
        case_reference: str,
        site_code: str,
        site_name: str,
        zone_code: str,
        site_type_code: str,
        boarding_band_code: str,
        site_status: str,
        note: Optional[str] = None,
    ) -> dict:
        """Add one site row to the draft for a shared site code.

        Args:
            case_reference: Study case whose draft receives the row; CVT-2026-07.
            site_code: Shared site code from S01-S12 (pattern ^S[0-9]{2}$); the primary and join key.
            site_name: Display name of the stop or station.
            zone_code: Z1 (North), Z2 (Central) or Z3 (South).
            site_type_code: TRANSIT_CENTER, INTERMODAL_HUB, PARK_AND_RIDE, SHELTERED_STOP or CURBSIDE_STOP.
            boarding_band_code: HIGH (>=1000), MEDIUM (400-999) or LOW (<400) weekday boardings.
            site_status: ACTIVE, TEMPORARILY_CLOSED or RETIRED; RETIRED in the cited brief scope blocks publication.
            note: Optional short steward note included in the checksummed content.

        Returns:
            The stored draft row with created_at and updated_at plus draft_site_count. Published versions
            are unchanged. The opening draft holds S01-S11, so S12 is registered here before the next
            publication can freeze a complete S01-S12 lookup; refuses with site_already_in_draft when the
            code already has a draft row.
        """
        try:
            case = self._require_case(case_reference)
            code = _require_text(site_code, "site_code", "invalid_site_code")
            if not re.fullmatch(r"S[0-9]{2}", code) or code not in SITE_CODE_CATALOG:
                raise _Refusal(
                    "invalid_site_code",
                    f"site_code {code} is not one of the shared codes {', '.join(SITE_CODE_CATALOG)}.",
                    "site_code",
                )
            if code in self.config.sites:
                raise _Refusal(
                    "site_already_in_draft",
                    f"Site code {code} already exists in the draft; use correct_site to change its attributes.",
                    "site_code",
                )
            name = _require_text(site_name, "site_name")
            zone = _require_catalog(zone_code, "zone_code", ZONE_CODE_SET, "invalid_zone_code")
            stype = _require_catalog(site_type_code, "site_type_code", SITE_TYPE_CODES, "invalid_site_type_code")
            band = _require_catalog(
                boarding_band_code, "boarding_band_code", BOARDING_BAND_CODE_SET, "invalid_boarding_band_code"
            )
            status = _require_catalog(site_status, "site_status", SITE_STATUS_CODES, "invalid_site_status")
            note_text = _optional_text(note, "note")
            row = Site(
                site_code=code,
                site_name=name,
                zone_code=zone,
                site_type_code=stype,
                boarding_band_code=band,
                site_status=status,
                note=note_text,
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            self.config.sites[code] = row
            draft = self.config.drafts.get(case) or TableDraft(primary_key="site_code")
            draft.rows_saved_at = self.config.current_time
            self.config.drafts[case] = draft
            self._add_event("SITE_REGISTERED", case, site_code=code, note=note_text)
            payload = self._row_dict(row)
            payload["case_reference"] = case
            payload["created_at"] = row.created_at
            payload["updated_at"] = row.updated_at
            payload["draft_site_count"] = len(self.config.sites)
            return payload
        except _Refusal as exc:
            return exc.payload

    @tool
    def correct_site(
        self,
        case_reference: str,
        site_code: str,
        reason_code: str,
        site_name: Optional[str] = None,
        zone_code: Optional[str] = None,
        site_type_code: Optional[str] = None,
        boarding_band_code: Optional[str] = None,
        site_status: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Correct attributes of an existing draft site row, keeping published versions intact.

        Args:
            case_reference: Study case whose draft row is corrected; CVT-2026-07.
            site_code: Site code of the draft row to correct, from S01-S12.
            reason_code: Short reason code recorded on the audit event, e.g. SITE_ATTRIBUTE_CORRECTED.
            site_name: Replacement display name; omit to keep the current value.
            zone_code: Replacement zone code Z1, Z2 or Z3; omit to keep the current value.
            site_type_code: Replacement site type code from the closed catalog; omit to keep.
            boarding_band_code: Replacement band HIGH, MEDIUM or LOW; omit to keep.
            site_status: Replacement status ACTIVE, TEMPORARILY_CLOSED or RETIRED; omit to keep.
            note: Replacement steward note; omit to keep the current value.

        Returns:
            The corrected draft row, updated_at and changed_fields with old and new values. Frozen rows in
            published versions keep their original values and checksums; correcting a RETIRED row's status
            back to ACTIVE (or TEMPORARILY_CLOSED) is the reactivation leg of the publication block.
        """
        try:
            case = self._require_case(case_reference)
            code = _require_text(site_code, "site_code", "invalid_site_code")
            row = self.config.sites.get(code)
            if row is None:
                raise _Refusal(
                    "site_not_in_draft",
                    f"Site code {code} is not in the draft; register it with register_site first.",
                    "site_code",
                )
            reason = _require_text(reason_code, "reason_code", "invalid_reason_code")
            if all(
                value is None
                for value in (site_name, zone_code, site_type_code, boarding_band_code, site_status, note)
            ):
                raise _Refusal(
                    "no_fields_supplied",
                    "Supply at least one of site_name, zone_code, site_type_code, boarding_band_code, site_status or note.",
                    "site_code",
                )
            updates: Dict[str, Optional[str]] = {}
            changed: List[ChangedField] = []
            if site_name is not None:
                updates["site_name"] = _require_text(site_name, "site_name")
            if zone_code is not None:
                updates["zone_code"] = _require_catalog(zone_code, "zone_code", ZONE_CODE_SET, "invalid_zone_code")
            if site_type_code is not None:
                updates["site_type_code"] = _require_catalog(
                    site_type_code, "site_type_code", SITE_TYPE_CODES, "invalid_site_type_code"
                )
            if boarding_band_code is not None:
                updates["boarding_band_code"] = _require_catalog(
                    boarding_band_code, "boarding_band_code", BOARDING_BAND_CODE_SET, "invalid_boarding_band_code"
                )
            if site_status is not None:
                updates["site_status"] = _require_catalog(
                    site_status, "site_status", SITE_STATUS_CODES, "invalid_site_status"
                )
            if note is not None:
                updates["note"] = _require_text(note, "note")
            for field, value in updates.items():
                previous = getattr(row, field)
                if previous != value:
                    changed.append(ChangedField(field=field, previous=_render(previous), new=_render(value)))
            if not changed:
                raise _Refusal(
                    "no_changes",
                    f"The supplied values match the current attributes of site {code}; nothing to correct.",
                    "site_code",
                )
            candidate = row.model_copy(update={**updates, "updated_at": self.config.current_time})
            Site(**candidate.model_dump())
            self.config.sites[code] = candidate
            draft = self.config.drafts.get(case) or TableDraft(primary_key="site_code")
            draft.rows_saved_at = self.config.current_time
            self.config.drafts[case] = draft
            self._add_event(
                "SITE_CORRECTED", case, site_code=code, reason_code=reason, changed_fields=changed, note=note
            )
            payload = self._row_dict(candidate)
            payload["case_reference"] = case
            payload["updated_at"] = candidate.updated_at
            payload["changed_fields"] = [item.model_dump() for item in changed]
            return payload
        except _Refusal as exc:
            return exc.payload

    @tool
    def retire_site(self, case_reference: str, site_code: str, reason_code: str, note: str) -> dict:
        """Mark a draft site RETIRED with a stated reason, keeping the row readable.

        Args:
            case_reference: Study case whose draft row is retired; CVT-2026-07.
            site_code: Site code of the draft row to retire, from S01-S12.
            reason_code: Reason for retirement recorded on the audit event, e.g. STOP_DECOMMISSIONED.
            note: Short explanation stored on the audit event and shown with the row history.

        Returns:
            site_code, site_status RETIRED, reason_code, note and updated_at. Publication is refused while
            that code remains in the cited brief's site scope.
        """
        try:
            case = self._require_case(case_reference)
            code = _require_text(site_code, "site_code", "invalid_site_code")
            row = self.config.sites.get(code)
            if row is None:
                raise _Refusal(
                    "site_not_in_draft",
                    f"Site code {code} is not in the draft; nothing to retire.",
                    "site_code",
                )
            if row.site_status == "RETIRED":
                raise _Refusal(
                    "site_already_retired",
                    f"Site code {code} is already RETIRED in the draft.",
                    "site_code",
                )
            reason = _require_text(reason_code, "reason_code", "invalid_reason_code")
            note_text = _require_text(note, "note")
            candidate = row.model_copy(
                update={"site_status": "RETIRED", "updated_at": self.config.current_time}
            )
            Site(**candidate.model_dump())
            self.config.sites[code] = candidate
            draft = self.config.drafts.get(case) or TableDraft(primary_key="site_code")
            draft.rows_saved_at = self.config.current_time
            self.config.drafts[case] = draft
            self._add_event("SITE_RETIRED", case, site_code=code, reason_code=reason, note=note_text)
            return {
                "case_reference": case,
                "site_code": code,
                "site_status": candidate.site_status,
                "reason_code": reason,
                "note": note_text,
                "updated_at": candidate.updated_at,
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def save_table_columns(
        self,
        case_reference: str,
        primary_key: str,
        columns: List[Dict[str, Union[str, bool, int, None, List[str]]]],
    ) -> dict:
        """Replace the draft's ordered column manifest and declared primary key.

        Args:
            case_reference: Study case whose draft manifest is replaced; CVT-2026-07.
            primary_key: Declared primary key of the table; must be site_code.
            columns: Ordered manifest. Each item needs column_name, data_type
                (string|integer|boolean|date), semantic_role (JOIN_KEY|GROUPING_LABEL|ATTRIBUTE|DISPLAY),
                allowed_values (non-empty catalog subset for zone_code, site_type_code,
                boarding_band_code and site_status; null for site_code and site_name),
                required, unique, filterable and description. Catalog lists cannot contain
                duplicate or unknown values. The S01-S12 key catalog still applies even
                though site_code's allowed_values metadata is null.

        Returns:
            primary_key, column_count, columns_saved_at and the stored manifest with 1-based positions.
            Positions come from array order; a manifest that omits a table column or holds a value
            outside its allowed_values is refused with a coded error naming the column.
        """
        try:
            case = self._require_case(case_reference)
            key = _require_text(primary_key, "primary_key", "invalid_primary_key")
            if key != "site_code":
                raise _Refusal(
                    "primary_key_not_site_code",
                    f"primary_key must be site_code; {key} is not the join key of this table.",
                    "primary_key",
                )
            if not isinstance(columns, list) or not columns:
                raise _Refusal("invalid_columns", "columns must be a non-empty list of column definitions.", "columns")
            parsed: List[ColumnDefinition] = []
            for index, raw in enumerate(columns, start=1):
                if not isinstance(raw, dict):
                    raise _Refusal("invalid_columns", f"columns[{index - 1}] must be an object.", "columns")
                name = _require_text(raw.get("column_name"), "column_name", "invalid_columns")
                data_type = _require_catalog(raw.get("data_type"), "data_type", DATA_TYPES, "invalid_data_type")
                role = _require_catalog(
                    raw.get("semantic_role"), "semantic_role", SEMANTIC_ROLES, "invalid_semantic_role"
                )
                allowed_raw = raw.get("allowed_values")
                if allowed_raw is None:
                    allowed: Optional[List[str]] = None
                elif isinstance(allowed_raw, list) and all(isinstance(v, str) for v in allowed_raw):
                    allowed = list(allowed_raw)
                else:
                    raise _Refusal(
                        "invalid_allowed_values",
                        f"allowed_values for column {name} must be a list of strings or null.",
                        "columns",
                    )
                required = _require_bool(raw.get("required"), "required", "invalid_columns")
                unique = _require_bool(raw.get("unique"), "unique", "invalid_columns")
                filterable = _require_bool(raw.get("filterable"), "filterable", "invalid_columns")
                description = _require_text(raw.get("description"), "description", "invalid_columns")
                parsed.append(
                    ColumnDefinition(
                        column_name=name,
                        position=index,
                        data_type=data_type,
                        semantic_role=role,
                        allowed_values=allowed,
                        required=required,
                        unique=unique,
                        filterable=filterable,
                        description=description,
                    )
                )
            _validate_column_manifest(parsed, self.config.sites.values(), complete=True)
            self.config.columns = {column.column_name: column for column in parsed}
            draft = self.config.drafts.get(case) or TableDraft(primary_key="site_code")
            draft.primary_key = key
            draft.columns_saved_at = self.config.current_time
            self.config.drafts[case] = draft
            self._add_event("COLUMNS_SAVED", case)
            return {
                "case_reference": case,
                "primary_key": draft.primary_key,
                "column_count": len(parsed),
                "columns_saved_at": draft.columns_saved_at,
                "columns": [self._column_dict(column) for column in parsed],
            }
        except _Refusal as exc:
            return exc.payload

    # -- readiness and publication ---------------------------------------

    def _readiness(self, case: str, brief_version: int, supersedes: Optional[int]) -> tuple:
        scope = self._current_scope(case, brief_version)
        findings: List[dict] = []
        if scope is None:
            findings.append(
                _finding(
                    "brief_scope_missing",
                    "brief_scope_missing",
                    f"No CURRENT mirror exists for brief version {brief_version}; record it with record_brief_scope.",
                )
            )
        rows = self._draft_rows()
        if not rows:
            findings.append(_finding("draft_empty", "draft_empty", "The draft holds no site rows."))
        codes = [row.site_code for row in rows]
        duplicates = sorted({code for code in codes if codes.count(code) > 1})
        for code in duplicates:
            findings.append(
                _finding("duplicate_site_code", "duplicate_site_code", f"Site code {code} appears more than once in the draft.", site_code=code)
            )
        draft_codes = set(codes)
        in_scope: List[str] = list(scope.site_scope) if scope is not None else []
        for code in in_scope:
            if code not in draft_codes:
                findings.append(
                    _finding(
                        "site_missing_from_draft",
                        "site_missing_from_draft",
                        f"Site {code} is in the cited brief site scope but has no draft row.",
                        site_code=code,
                    )
                )
        for row in rows:
            # A RETIRED row that has been dropped from the brief's site scope is no longer
            # part of the lookup: narrowing the mirror scope is a legitimate recovery, so
            # only live rows outside the scope are flagged.
            if (
                scope is not None
                and row.site_code not in in_scope
                and row.site_status != "RETIRED"
            ):
                findings.append(
                    _finding(
                        "site_not_in_brief_scope",
                        "site_not_in_brief_scope",
                        f"Site {row.site_code} is in the draft but not in the cited brief site scope.",
                        site_code=row.site_code,
                    )
                )
            if row.site_status == "RETIRED" and row.site_code in in_scope:
                findings.append(
                    _finding(
                        "retired_in_scope_site",
                        "retired_in_scope_site",
                        f"Site {row.site_code} is RETIRED but still in the cited brief site scope.",
                        site_code=row.site_code,
                    )
                )
            if row.zone_code not in ZONE_CODE_SET:
                findings.append(
                    _finding(
                        "zone_code_out_of_catalog",
                        "zone_code_out_of_catalog",
                        f"Site {row.site_code} zone_code {row.zone_code} is not Z1, Z2 or Z3.",
                        site_code=row.site_code,
                    )
                )
            for field, catalog in (
                ("site_type_code", SITE_TYPE_CODES),
                ("boarding_band_code", BOARDING_BAND_CODE_SET),
                ("site_status", SITE_STATUS_CODES),
            ):
                if getattr(row, field) not in catalog:
                    findings.append(
                        _finding(
                            "site_attribute_out_of_catalog",
                            "site_attribute_out_of_catalog",
                            f"Site {row.site_code} {field} {getattr(row, field)} is not in the catalog.",
                            site_code=row.site_code,
                        )
                    )
        columns = self._draft_columns()
        documented = [column.column_name for column in columns]
        for name in TABLE_COLUMNS:
            if name not in documented:
                findings.append(
                    _finding(
                        "undocumented_column",
                        "undocumented_column",
                        f"Table column {name} is not documented in the draft manifest.",
                        column_name=name,
                    )
                )
        for name in documented:
            if name not in TABLE_COLUMNS:
                findings.append(
                    _finding(
                        "undocumented_column",
                        "undocumented_column",
                        f"Manifest column {name} is not a column of this table.",
                        column_name=name,
                    )
                )
        draft = self.config.drafts.get(case) or TableDraft(primary_key="site_code")
        if draft.primary_key != "site_code":
            findings.append(
                _finding(
                    "primary_key_not_site_code",
                    "primary_key_not_site_code",
                    f"The declared primary key is {draft.primary_key}; it must be site_code.",
                )
            )
        for column in columns:
            if column.allowed_values is None:
                continue
            for row in rows:
                value = getattr(row, column.column_name, None)
                if value is not None and value not in column.allowed_values:
                    findings.append(
                        _finding(
                            "column_values_outside_allowed",
                            "column_values_outside_allowed",
                            f"Draft row {row.site_code} holds {column.column_name} value {value}, outside its allowed_values.",
                            site_code=row.site_code,
                            column_name=column.column_name,
                        )
                    )
        if supersedes is None:
            current = self._current_version(case)
            if current is not None:
                findings.append(
                    _finding(
                        "supersedes_required",
                        "supersedes_required",
                        f"Version {current.version_number} is already PUBLISHED for case {case}; name it in supersedes_version_number so exactly one version stays current.",
                    )
                )
        if supersedes is not None:
            predecessor = self.config.versions.get(str(supersedes))
            if predecessor is None or predecessor.case_reference != case:
                findings.append(
                    _finding(
                        "predecessor_not_published",
                        "predecessor_not_published",
                        f"Case {case} has no reference-table version {supersedes} to supersede.",
                    )
                )
            elif predecessor.status != "PUBLISHED":
                findings.append(
                    _finding(
                        "predecessor_not_published",
                        "predecessor_not_published",
                        f"Version {supersedes} is {predecessor.status}; only a PUBLISHED version can be superseded.",
                    )
                )
        return scope, findings

    @tool
    def check_publication_readiness(
        self,
        case_reference: str,
        cited_brief_version: int,
        supersedes_version_number: Optional[int] = None,
    ) -> dict:
        """Dry run of the publication rules; never changes state.

        Args:
            case_reference: Study case to check; CVT-2026-07.
            cited_brief_version: Brief version the prospective publication would cite; its CURRENT mirror
                revision supplies the site scope.
            supersedes_version_number: Version the prospective publication would supersede; omit for a
                first publication.

        Returns:
            cited_brief_revision evaluated, ready (true only when findings is empty) and coded findings each
            with check, code, message and the offending site_code or column_name; a draft row missing from the
            brief site scope (site_missing_from_draft) or supersedes_required while another version is
            PUBLISHED must be repaired before publication.
        """
        try:
            case = self._require_case(case_reference)
            version = _require_int(cited_brief_version, "cited_brief_version", "invalid_brief_version")
            supersedes: Optional[int] = None
            if supersedes_version_number is not None:
                supersedes = _require_int(supersedes_version_number, "supersedes_version_number")
            scope, findings = self._readiness(case, version, supersedes)
            if scope is None:
                raise _Refusal(
                    "brief_scope_not_found",
                    f"No mirror exists for brief version {version} of case {case}; record it with record_brief_scope.",
                    "cited_brief_version",
                )
            return {
                "case_reference": case,
                "cited_brief_version": version,
                "cited_brief_revision": scope.revision_number if scope is not None else None,
                "supersedes_version_number": supersedes,
                "ready": not findings,
                "findings": findings,
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def publish_reference_table_version(
        self,
        case_reference: str,
        cited_brief_version: int,
        supersedes_version_number: Optional[int] = None,
        supersession_reason_code: Optional[str] = None,
        change_note: Optional[str] = None,
    ) -> dict:
        """Freeze the draft into the next numbered, checksummed reference-table version.

        Args:
            case_reference: Study case being published; CVT-2026-07.
            cited_brief_version: Brief version the publication cites; its CURRENT mirror revision supplies
                the site scope that readiness checks.
            supersedes_version_number: The PUBLISHED version this one replaces; required whenever the case
                already has a PUBLISHED version so exactly one stays citable.
            supersession_reason_code: Required when superseding: SITE_ATTRIBUTE_CORRECTED, SITE_ADDED,
                SITE_RETIRED, COLUMN_DOCUMENTATION_CORRECTED or BRIEF_SCOPE_CHANGED.
            change_note: Required when superseding: what changed relative to the predecessor.

        Returns:
            version_number, status, published instants, counts, content_sha256 and the supersession link, ready
            for an analyst to pin. Refuses with readiness_findings_unresolved while any finding remains and
            with supersedes_required when a PUBLISHED version exists and no predecessor is named.
        """
        try:
            case = self._require_case(case_reference)
            brief_version = _require_int(cited_brief_version, "cited_brief_version", "invalid_brief_version")
            supersedes: Optional[int] = None
            reason: Optional[str] = None
            note_text: Optional[str] = None
            if supersedes_version_number is not None:
                supersedes = _require_int(supersedes_version_number, "supersedes_version_number")
                reason = _require_catalog(
                    supersession_reason_code, "supersession_reason_code", SUPERSESSION_REASON_CODES,
                    "invalid_reason_code",
                )
                note_text = _require_text(change_note, "change_note")
            elif supersession_reason_code is not None or change_note is not None:
                raise _Refusal(
                    "supersession_requires_predecessor",
                    "supersession_reason_code and change_note require supersedes_version_number.",
                    "supersedes_version_number",
                )
            scope, findings = self._readiness(case, brief_version, supersedes)
            if scope is None:
                raise _Refusal(
                    "brief_scope_not_found",
                    f"No mirror exists for brief version {brief_version} of case {case}; record it with record_brief_scope.",
                    "cited_brief_version",
                )
            if findings:
                first = findings[0]
                target = first.get("site_code") or first.get("column_name") or "the draft"
                raise _Refusal(
                    "readiness_findings_unresolved",
                    f"Publication refused: {len(findings)} readiness finding(s) remain ({first['check']} on {target}).",
                    "case_reference",
                )
            remaining_published = [
                other.version_number
                for other in self.config.versions.values()
                if other.case_reference == case
                and other.status == "PUBLISHED"
                and other.version_number != supersedes
            ]
            if remaining_published:
                raise _Refusal(
                    "supersedes_required",
                    f"Case {case} already has PUBLISHED version(s) {sorted(remaining_published)}; name the current one in supersedes_version_number.",
                    "supersedes_version_number",
                )
            next_number = 0
            for key in self.config.versions:
                try:
                    next_number = max(next_number, int(key))
                except ValueError:
                    continue
            next_number += 1
            rows = [
                VersionRow(**self._row_dict(row))
                for row in sorted(self._draft_rows(), key=lambda r: r.site_code)
            ]
            columns = [
                VersionColumn(**self._column_dict(column)) for column in self._draft_columns()
            ]
            version = ReferenceTableVersion(
                version_number=next_number,
                case_reference=case,
                cited_brief_version=brief_version,
                cited_brief_revision=scope.revision_number,
                status="PUBLISHED",
                published_at=self.config.current_time,
                published_at_local=_to_local_iso(self.config.current_time),
                site_count=len(rows),
                column_count=len(columns),
                zone_count=len({row.zone_code for row in rows}),
                content_sha256=_compute_checksum(columns, rows),
                checksum_algorithm=CHECKSUM_ALGORITHM,
                supersedes_version_number=supersedes,
                superseded_by_version_number=None,
                supersession_reason_code=reason,
                change_note=note_text,
                rows=rows,
                columns=columns,
            )
            if supersedes is not None:
                prior = self.config.versions[str(supersedes)]
                self.config.versions[str(supersedes)] = prior.model_copy(
                    update={
                        "status": "SUPERSEDED",
                        "superseded_by_version_number": next_number,
                        "supersession_reason_code": reason,
                    }
                )
            self.config.versions[str(next_number)] = version
            self._add_event(
                "VERSION_PUBLISHED",
                case,
                version_number=next_number,
                brief_version=brief_version,
                brief_revision=scope.revision_number,
                reason_code=reason,
                note=note_text,
            )
            if supersedes is not None:
                self._add_event(
                    "VERSION_SUPERSEDED",
                    case,
                    version_number=supersedes,
                    reason_code=reason,
                    note=note_text,
                )
            return {
                "version_number": version.version_number,
                "case_reference": version.case_reference,
                "cited_brief_version": version.cited_brief_version,
                "cited_brief_revision": version.cited_brief_revision,
                "status": version.status,
                "published_at": version.published_at,
                "published_at_local": version.published_at_local,
                "site_count": version.site_count,
                "column_count": version.column_count,
                "zone_count": version.zone_count,
                "content_sha256": version.content_sha256,
                "checksum_algorithm": version.checksum_algorithm,
                "supersedes_version_number": version.supersedes_version_number,
                "supersession_reason_code": version.supersession_reason_code,
                "change_note": version.change_note,
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def withdraw_reference_table_version(
        self,
        case_reference: str,
        version_number: int,
        reason_code: str,
        note: str,
    ) -> dict:
        """Withdraw a PUBLISHED version that must never be cited, keeping it readable.

        Args:
            case_reference: Study case owning the version; CVT-2026-07.
            version_number: PUBLISHED version number to withdraw.
            reason_code: PUBLISHED_IN_ERROR, WRONG_BRIEF_SCOPE, DUPLICATE_VERSION or SUPERSEDED_BY_CORRECT_CASE.
            note: Short explanation of why the version must not be cited.

        Returns:
            version_number, status WITHDRAWN, withdrawal fields, withdrawn_at and current_version_number, which
            is null when no PUBLISHED version remains. Frozen rows and checksum stay readable.
        """
        try:
            case = self._require_case(case_reference)
            version = self._version(case, version_number)
            reason = _require_catalog(reason_code, "reason_code", WITHDRAWAL_REASON_CODES, "invalid_reason_code")
            note_text = _require_text(note, "note")
            if version.status != "PUBLISHED":
                raise _Refusal(
                    "version_not_published",
                    f"Version {version.version_number} is {version.status} and cannot be withdrawn.",
                    "version_number",
                )
            updated = version.model_copy(
                update={
                    "status": "WITHDRAWN",
                    "withdrawal_reason_code": reason,
                    "withdrawal_note": note_text,
                    "withdrawn_at": self.config.current_time,
                }
            )
            self.config.versions[str(version.version_number)] = updated
            self._add_event(
                "VERSION_WITHDRAWN",
                case,
                version_number=version.version_number,
                reason_code=reason,
                note=note_text,
            )
            current = self._current_version(case)
            return {
                "version_number": updated.version_number,
                "case_reference": case,
                "status": updated.status,
                "withdrawal_reason_code": updated.withdrawal_reason_code,
                "withdrawal_note": updated.withdrawal_note,
                "withdrawn_at": updated.withdrawn_at,
                "current_version_number": current.version_number if current else None,
            }
        except _Refusal as exc:
            return exc.payload

    # -- reads -----------------------------------------------------------

    @tool
    def describe_reference_table(self, case_reference: str, version_number: Optional[int] = None) -> dict:
        """Describe the documented columns and pinning identity of one reference-table version.

        Args:
            case_reference: Study case whose table is described; CVT-2026-07.
            version_number: Specific version to describe; omit to describe the current PUBLISHED version.

        Returns:
            version_number, status, published_at, counts, content_sha256, primary_key and the frozen ordered
            columns with allowed values and filterable flags. Refuses with no_current_version when the case
            has no PUBLISHED version and no version_number was named.
        """
        try:
            case = self._require_case(case_reference)
            if version_number is None:
                version = self._current_version(case)
                if version is None:
                    raise _Refusal(
                        "no_current_version",
                        f"Case {case} has no PUBLISHED version; name a version_number explicitly.",
                        "version_number",
                    )
            else:
                version = self._version(case, version_number)
            return {
                "case_reference": version.case_reference,
                "version_number": version.version_number,
                "status": version.status,
                "published_at": version.published_at,
                "published_at_local": version.published_at_local,
                "site_count": version.site_count,
                "column_count": version.column_count,
                "zone_count": version.zone_count,
                "content_sha256": version.content_sha256,
                "checksum_algorithm": version.checksum_algorithm,
                "primary_key": "site_code",
                "columns": [self._column_dict(column) for column in sorted(version.columns, key=lambda c: c.position)],
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_sites(
        self,
        case_reference: str,
        scope: Literal["draft", "version"],
        version_number: Optional[int] = None,
        zone_code: Optional[str] = None,
        site_type_code: Optional[str] = None,
        boarding_band_code: Optional[str] = None,
        site_status: Optional[str] = None,
        site_codes: Optional[List[str]] = None,
    ) -> dict:
        """Filtered read of site rows from the draft or one pinned version.

        Args:
            case_reference: Study case whose sites are listed; CVT-2026-07.
            scope: draft, or version to read a specific version's frozen rows.
            version_number: Version number to read when scope is version; required then.
            zone_code: Restrict to one zone code: Z1, Z2 or Z3.
            site_type_code: Restrict to one site type code from the closed catalog.
            boarding_band_code: Restrict to one boarding band code: HIGH, MEDIUM or LOW.
            site_status: Restrict to one site status: ACTIVE, TEMPORARILY_CLOSED or RETIRED.
            site_codes: Restrict to these shared site codes, e.g. ["S04","S09"]; omit for all.

        Returns:
            Scope identity (scope, version_number, version_status, published_at, content_sha256), the documented
            column names, matching rows in site_code order with zone_code exactly as stored, and total.
        """
        try:
            case = self._require_case(case_reference)
            mode = _require_catalog(scope, "scope", ["draft", "version"], "invalid_scope")
            filters: Dict[str, Optional[str]] = {
                "zone_code": None,
                "site_type_code": None,
                "boarding_band_code": None,
                "site_status": None,
            }
            if zone_code is not None:
                filters["zone_code"] = _require_catalog(zone_code, "zone_code", ZONE_CODE_SET, "invalid_zone_code")
            if site_type_code is not None:
                filters["site_type_code"] = _require_catalog(
                    site_type_code, "site_type_code", SITE_TYPE_CODES, "invalid_site_type_code"
                )
            if boarding_band_code is not None:
                filters["boarding_band_code"] = _require_catalog(
                    boarding_band_code, "boarding_band_code", BOARDING_BAND_CODE_SET, "invalid_boarding_band_code"
                )
            if site_status is not None:
                filters["site_status"] = _require_catalog(
                    site_status, "site_status", SITE_STATUS_CODES, "invalid_site_status"
                )
            wanted_codes: Optional[List[str]] = None
            if site_codes is not None:
                if not isinstance(site_codes, list) or not site_codes:
                    raise _Refusal("invalid_site_codes", "site_codes must be a non-empty list of site codes.", "site_codes")
                wanted_codes = []
                for item in site_codes:
                    code = _require_text(item, "site_codes", "invalid_site_codes")
                    if code not in SITE_CODE_CATALOG:
                        raise _Refusal(
                            "invalid_site_codes",
                            f"site_codes entry {code} is not one of {', '.join(SITE_CODE_CATALOG)}.",
                            "site_codes",
                        )
                    wanted_codes.append(code)
            if mode == "draft":
                if version_number is not None:
                    raise _Refusal(
                        "version_number_not_applicable",
                        "version_number applies only when scope is version.",
                        "version_number",
                    )
                draft = self.config.drafts.get(case) or TableDraft(primary_key="site_code")
                rows = [self._row_dict(row) for row in self._draft_rows()]
                columns = [column.column_name for column in self._draft_columns()]
                header = {
                    "scope": "draft",
                    "version_number": None,
                    "version_status": None,
                    "published_at": None,
                    "content_sha256": None,
                    "primary_key": draft.primary_key,
                }
            else:
                if version_number is None:
                    raise _Refusal(
                        "version_number_required",
                        "version_number is required when scope is version.",
                        "version_number",
                    )
                version = self._version(case, version_number)
                rows = [self._row_dict(row) for row in sorted(version.rows, key=lambda r: r.site_code)]
                columns = [column.column_name for column in sorted(version.columns, key=lambda c: c.position)]
                header = {
                    "scope": "version",
                    "version_number": version.version_number,
                    "version_status": version.status,
                    "published_at": version.published_at,
                    "content_sha256": version.content_sha256,
                    "primary_key": "site_code",
                }
            selected = []
            for row in rows:
                if any(filters[field] is not None and row[field] != filters[field] for field in filters):
                    continue
                if wanted_codes is not None and row["site_code"] not in wanted_codes:
                    continue
                selected.append(row)
            selected.sort(key=lambda r: r["site_code"])
            payload = {"case_reference": case}
            payload.update(header)
            payload["columns"] = columns
            payload["rows"] = selected
            payload["total"] = len(selected)
            return payload
        except _Refusal as exc:
            return exc.payload

    @tool
    def read_site_in_version(self, case_reference: str, version_number: int, site_code: str) -> dict:
        """Resolve one site code inside one pinned version, or report it as not_in_version.

        Args:
            case_reference: Study case owning the version; CVT-2026-07.
            version_number: Pinned version number to look the site code up in.
            site_code: Exact site code to resolve, matched case-sensitively against the frozen rows.

        Returns:
            version_number, version_status, content_sha256, site_code, found and the frozen row. An absent code
            returns found=false with finding not_in_version, row null and sites_present; no zone is substituted.
        """
        try:
            case = self._require_case(case_reference)
            version = self._version(case, version_number)
            code = _require_text(site_code, "site_code", "invalid_site_code")
            present = {row.site_code: row for row in version.rows}
            payload = {
                "case_reference": version.case_reference,
                "version_number": version.version_number,
                "version_status": version.status,
                "content_sha256": version.content_sha256,
                "site_code": code,
            }
            row = present.get(code)
            if row is None:
                payload["found"] = False
                payload["finding"] = "not_in_version"
                payload["row"] = None
                payload["sites_present"] = sorted(present)
                return payload
            payload["found"] = True
            payload["finding"] = None
            payload["row"] = self._row_dict(row)
            return payload
        except _Refusal as exc:
            return exc.payload

    @tool
    def get_reference_table_version(self, case_reference: str, version_number: int) -> dict:
        """Read one version in full, including superseded and withdrawn versions.

        Args:
            case_reference: Study case owning the version; CVT-2026-07.
            version_number: Version number to read in full, current or historical.

        Returns:
            The version header with cited brief version and revision, status, published instants, counts,
            content_sha256, predecessor/successor links, supersession and withdrawal fields, plus the frozen
            rows in site_code order and the frozen column manifest.
        """
        try:
            case = self._require_case(case_reference)
            version = self._version(case, version_number)
            return {
                "version_number": version.version_number,
                "case_reference": version.case_reference,
                "cited_brief_version": version.cited_brief_version,
                "cited_brief_revision": version.cited_brief_revision,
                "status": version.status,
                "published_at": version.published_at,
                "published_at_local": version.published_at_local,
                "site_count": version.site_count,
                "column_count": version.column_count,
                "zone_count": version.zone_count,
                "content_sha256": version.content_sha256,
                "checksum_algorithm": version.checksum_algorithm,
                "supersedes_version_number": version.supersedes_version_number,
                "superseded_by_version_number": version.superseded_by_version_number,
                "supersession_reason_code": version.supersession_reason_code,
                "change_note": version.change_note,
                "withdrawal_reason_code": version.withdrawal_reason_code,
                "withdrawal_note": version.withdrawal_note,
                "withdrawn_at": version.withdrawn_at,
                "rows": [self._row_dict(row) for row in sorted(version.rows, key=lambda r: r.site_code)],
                "columns": [self._column_dict(column) for column in sorted(version.columns, key=lambda c: c.position)],
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_reference_table_versions(
        self,
        case_reference: str,
        status: Optional[Literal["PUBLISHED", "SUPERSEDED", "WITHDRAWN"]] = None,
    ) -> dict:
        """List a case's reference-table versions newest first by version_number.

        Args:
            case_reference: Study case whose versions are listed; CVT-2026-07.
            status: Restrict to PUBLISHED, SUPERSEDED or WITHDRAWN; omit to list all.

        Returns:
            current_version_number (the PUBLISHED version, or null when the case has none) and items newest
            first, each with status, published_at, counts, content_sha256, predecessor/successor links and
            reason fields, plus total.
        """
        try:
            case = self._require_case(case_reference)
            wanted: Optional[str] = None
            if status is not None:
                wanted = _require_catalog(status, "status", VERSION_STATUSES, "invalid_status")
            versions = [
                version
                for version in self.config.versions.values()
                if version.case_reference == case and (wanted is None or version.status == wanted)
            ]
            versions.sort(key=lambda v: v.version_number, reverse=True)
            current = self._current_version(case)
            items = [
                {
                    "version_number": version.version_number,
                    "status": version.status,
                    "published_at": version.published_at,
                    "site_count": version.site_count,
                    "column_count": version.column_count,
                    "zone_count": version.zone_count,
                    "content_sha256": version.content_sha256,
                    "supersedes_version_number": version.supersedes_version_number,
                    "superseded_by_version_number": version.superseded_by_version_number,
                    "supersession_reason_code": version.supersession_reason_code,
                    "change_note": version.change_note,
                    "withdrawal_reason_code": version.withdrawal_reason_code,
                    "withdrawal_note": version.withdrawal_note,
                }
                for version in versions
            ]
            return {
                "case_reference": case,
                "current_version_number": current.version_number if current else None,
                "items": items,
                "total": len(items),
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_version_events(
        self,
        case_reference: str,
        version_number: Optional[int] = None,
        site_code: Optional[str] = None,
        event_type: Optional[str] = None,
        at_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        at_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Read the append-only audit trail of steward acts on a case, newest first.

        Args:
            case_reference: Study case whose audit trail is read; CVT-2026-07.
            version_number: Restrict to events touching one reference-table version number.
            site_code: Restrict to events touching one site code, e.g. S04.
            event_type: Restrict to one event type such as SITE_CORRECTED or VERSION_PUBLISHED.
            at_from: Inclusive lower bound on the event instant, ISO-8601 with offset.
            at_to: Inclusive upper bound on the event instant, ISO-8601 with offset.

        Returns:
            items newest first, each with event_id, event_type, case_reference, version_number, brief_version,
            brief_revision, site_code, at, reason_code, changed_fields (field, previous, new) and note, plus total.
        """
        try:
            case = self._require_case(case_reference)
            wanted_version: Optional[int] = None
            if version_number is not None:
                wanted_version = _require_int(version_number, "version_number")
            wanted_site: Optional[str] = None
            if site_code is not None:
                wanted_site = _require_text(site_code, "site_code", "invalid_site_code")
            wanted_type: Optional[str] = None
            if event_type is not None:
                wanted_type = _require_catalog(event_type, "event_type", EVENT_TYPES, "invalid_event_type")
            lower: Optional[datetime] = None
            upper: Optional[datetime] = None
            if at_from is not None:
                lower = _parse_instant(at_from, "at_from")
            if at_to is not None:
                upper = _parse_instant(at_to, "at_to")
            if lower is not None and upper is not None and lower > upper:
                raise _Refusal("invalid_time_window", "at_from must not be later than at_to.", "at_from")
            rows = []
            for event in self.config.events.values():
                if event.case_reference != case:
                    continue
                if wanted_version is not None and event.version_number != wanted_version:
                    continue
                if wanted_site is not None and event.site_code != wanted_site:
                    continue
                if wanted_type is not None and event.event_type != wanted_type:
                    continue
                instant = datetime.fromisoformat(event.at.replace("Z", "+00:00"))
                if instant.tzinfo is None:
                    instant = instant.replace(tzinfo=timezone.utc)
                instant = instant.astimezone(timezone.utc)
                if lower is not None and instant < lower:
                    continue
                if upper is not None and instant > upper:
                    continue
                rows.append(event)
            rows.sort(key=lambda e: (e.at, e.event_id), reverse=True)
            items = [
                {
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "case_reference": event.case_reference,
                    "version_number": event.version_number,
                    "brief_version": event.brief_version,
                    "brief_revision": event.brief_revision,
                    "site_code": event.site_code,
                    "at": event.at,
                    "reason_code": event.reason_code,
                    "changed_fields": [item.model_dump() for item in event.changed_fields],
                    "note": event.note,
                }
                for event in rows
            ]
            return {"case_reference": case, "items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.payload


TOOL_CLASS = SiteIndex

