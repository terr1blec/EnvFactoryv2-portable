"""FallRiverPermits — City of Fall River Building Department demolition permit desk.

Desk for the 2026 Hathaway Mill redevelopment (project HMR-2026, site SITE-HMR-14).
The permit reviewer imports Hathaway Mills' versioned demolition permit applications
and demolition completion notices, applies Massachusetts abatement-sequencing, scope
and validity checks against local references, and issues versioned permit decisions
and a separate final inspection result. The desk does not schedule abatement, take
site custody, analyze samples or own the project.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo ships with Python 3.9+
    from zoneinfo import ZoneInfo

    _NY_ZONE = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - fallback to the US Eastern DST rule
    _NY_ZONE = None


# --------------------------------------------------------------------------------------
# Constants and helpers
# --------------------------------------------------------------------------------------

DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

CLEARANCE_CONDITION = "Abatement clearance required before demolition"
COMPLETION_NOTICE_CONDITION = "Submit completion notice within 5 business days"

APPLICATION_STATUSES = ("SUBMITTED", "WITHDRAWN")
DECISION_STATUSES = ("APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN")
NOTICE_STATUSES = ("SUBMITTED", "CORRECTED")
INSPECTION_STATUSES = ("PASS", "FAIL", "WITHDRAWN")

# Simulator Massachusetts legal holidays for 2026 (business-day counting only).
MA_2026_HOLIDAYS = (
    "2026-01-01",
    "2026-01-19",
    "2026-02-16",
    "2026-04-20",
    "2026-05-25",
    "2026-06-19",
    "2026-07-03",
    "2026-09-07",
    "2026-10-12",
    "2026-11-11",
    "2026-11-26",
    "2026-12-25",
)

InstantStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
CalDateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]


class DeskRefusal(Exception):
    """Controlled refusal carrying the desk's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _validation_message(exc: ValidationError) -> str:
    parts: List[str] = []
    for err in exc.errors()[:3]:
        loc = ".".join(str(p) for p in err.get("loc", ()))
        parts.append(f"{loc}: {err.get('msg')}" if loc else str(err.get("msg")))
    return "; ".join(parts) or "invalid input"


def _parse_instant_text(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("must be an ISO-8601 date-time string")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("must include a timezone offset")
    return parsed


def _check_instant_text(value: object, field_name: str) -> str:
    try:
        _parse_instant_text(value)
    except (ValueError, TypeError):
        raise ValueError(f"{field_name} must be an ISO-8601 date-time with a timezone offset")
    return str(value)


def _check_date_text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        raise ValueError(f"{field_name} must be an ISO calendar date (YYYY-MM-DD)")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field_name} must be a real calendar date (YYYY-MM-DD)")
    return value


def _as_instant(value: object, field: str) -> datetime:
    try:
        return _parse_instant_text(value)
    except (ValueError, TypeError):
        raise DeskRefusal(
            "INVALID_ARGUMENT",
            f"{field} must be an ISO-8601 date-time string with a timezone offset.",
            field,
        )


def _as_date(value: object, field: str) -> date:
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        raise DeskRefusal(
            "INVALID_ARGUMENT", f"{field} must be an ISO calendar date (YYYY-MM-DD).", field
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise DeskRefusal(
            "INVALID_ARGUMENT", f"{field} must be a real calendar date (YYYY-MM-DD).", field
        )


def _as_str(value: object, field: str, non_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise DeskRefusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if non_empty and value == "":
        raise DeskRefusal("INVALID_ARGUMENT", f"{field} must not be empty.", field)
    return value


def _optional_str(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    return _as_str(value, field, False)


def _as_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DeskRefusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise DeskRefusal("INVALID_ARGUMENT", f"{field} must be >= {minimum}.", field)
    return value


def _as_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise DeskRefusal("INVALID_ARGUMENT", f"{field} must be a boolean.", field)
    return value


def _as_str_list(value: object, field: str) -> List[str]:
    if not isinstance(value, list):
        raise DeskRefusal("INVALID_ARGUMENT", f"{field} must be an array of strings.", field)
    out: List[str] = []
    for item in value:
        if not isinstance(item, str):
            raise DeskRefusal("INVALID_ARGUMENT", f"{field} must contain only strings.", field)
        out.append(item)
    return out


def _as_enum(value: object, allowed: tuple, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise DeskRefusal(
            "INVALID_ARGUMENT", f"{field} must be one of: {', '.join(allowed)}.", field
        )
    return value


def _rec_key(business_id: str, version: int) -> str:
    return f"{business_id}#{version}"


def _nth_sunday(year: int, month: int, n: int) -> int:
    first = date(year, month, 1)
    first_sunday = 1 + (6 - first.weekday()) % 7
    return first_sunday + 7 * (n - 1)


def _eastern_offset(utc_dt: datetime) -> timedelta:
    """US Eastern offset by the post-2007 DST rule (fallback when tzdata is absent)."""
    year = utc_dt.year
    start = datetime(year, 3, _nth_sunday(year, 3, 2), 7, 0, tzinfo=timezone.utc)
    end = datetime(year, 11, _nth_sunday(year, 11, 1), 6, 0, tzinfo=timezone.utc)
    if start <= utc_dt < end:
        return timedelta(hours=-4)
    return timedelta(hours=-5)


def _to_ny(dt: datetime) -> datetime:
    utc_dt = dt.astimezone(timezone.utc)
    if _NY_ZONE is not None:
        return utc_dt.astimezone(_NY_ZONE)
    return utc_dt + _eastern_offset(utc_dt)


def _ny_date(dt: datetime) -> date:
    return _to_ny(dt).date()


def _add_business_days(start: date, count: int) -> date:
    current = start
    added = 0
    while added < count:
        current += timedelta(days=1)
        if current.weekday() >= 5:
            continue
        if current.isoformat() in MA_2026_HOLIDAYS:
            continue
        added += 1
    return current


def _now(state: "FallRiverPermitsState") -> datetime:
    return _as_instant(state.current_time, "current_time")


# --------------------------------------------------------------------------------------
# Static reference entities
# --------------------------------------------------------------------------------------


class Project(BaseModel):
    """Static project reference row."""

    project_id: str = Field(description="Business project ID; HMR-2026.")
    name: str = Field(description="Project name.")
    municipality: str = Field(description="Municipality, e.g. Fall River, Massachusetts.")
    county: str = Field(description="County, e.g. Bristol County, Massachusetts.")
    state: str = Field(description="State code, e.g. MA.")


class Site(BaseModel):
    """Static site reference row."""

    site_id: str = Field(description="Business site ID; SITE-HMR-14.")
    project_id: str = Field(description="Owning project ID; HMR-2026.")
    address: str = Field(description="Street address of the site.")
    demolition_permit_type: Literal["DEMOLITION"] = Field(
        description="Permit type required at this site; DEMOLITION."
    )
    abatement_prerequisite_required: bool = Field(
        description="True when the site holds asbestos-containing material, so abatement must precede demolition."
    )


class Party(BaseModel):
    """Static party reference row."""

    party_id: str = Field(description="Business party ID, e.g. OWN-0014 or AHJ-FRB.")
    name: str = Field(description="Registered party name.")
    party_role: Literal["OWNER", "CONTRACTOR", "LABORATORY", "AHJ", "STATE_AUTHORITY"] = Field(
        description="Party role in the redevelopment."
    )


class PermitScope(BaseModel):
    """Static permit-scope catalog row."""

    scope: str = Field(description="Scope string, e.g. PARTIAL_DEMOLITION or FULL_DEMOLITION.")
    recognized: bool = Field(
        description="True when this scope may support an APPROVED or CONDITIONAL decision."
    )


class ReviewLimit(BaseModel):
    """Static desk review limit row."""

    code: Literal[
        "APPLICATION_ACTION_DAYS",
        "APPLICATION_ABANDONMENT_DAYS",
        "PERMIT_COMMENCEMENT_DAYS",
        "COMPLETION_NOTICE_BUSINESS_DAYS",
    ] = Field(description="Limit code.")
    value: int = Field(ge=0, description="Limit value; 30, 180, 180 or 5 respectively.")
    unit: Literal["calendar_days", "business_days"] = Field(description="Limit unit.")


# --------------------------------------------------------------------------------------
# Received and produced business records
# --------------------------------------------------------------------------------------


class DemolitionPermitApplication(BaseModel):
    """Immutable received Hathaway Mills demolition permit application version."""

    application_id: str = Field(description="Applicant business ID; DPA-2026-0014 in the shared wire.")
    version: int = Field(ge=1, description="Integer version starting at 1; currentness is the highest version.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Prior version this record replaces; null on version 1."
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="SUBMITTED or WITHDRAWN.")
    project_id: str = Field(description="Project reference; HMR-2026.")
    site_id: str = Field(description="Site reference; SITE-HMR-14.")
    applicant_party_id: str = Field(description="Applicant party reference; OWN-0014.")
    scope: str = Field(description="Ordinary work-scope string, checked against PermitScope.")
    abatement_required: bool = Field(description="Applicant assertion that abatement is required.")
    planned_demolition_start_date: str = Field(
        description="Planned demolition start date (America/New_York calendar date).",
        json_schema_extra={"format": "date"},
    )
    planned_demolition_end_date: str = Field(
        description="Planned demolition end date (America/New_York calendar date).",
        json_schema_extra={"format": "date"},
    )
    submitted_at: str = Field(
        description="Timezone-aware instant the applicant submitted the application.",
        json_schema_extra={"format": "date-time"},
    )

    @field_validator("planned_demolition_start_date", "planned_demolition_end_date")
    @classmethod
    def _validate_calendar_dates(cls, value: object, info) -> str:
        return _check_date_text(value, info.field_name)

    @field_validator("submitted_at")
    @classmethod
    def _validate_instant(cls, value: object, info) -> str:
        return _check_instant_text(value, info.field_name)


class PermitDecisionDraft(BaseModel):
    """Unsent local permit decision draft; invisible to peers until exported."""

    draft_id: str = Field(description="Desk-local draft identifier.")
    decision_id: str = Field(description="Business decision ID being created, corrected or withdrawn.")
    application_id: str = Field(description="Application ID being reviewed.")
    application_version: int = Field(ge=1, description="Exact application version being reviewed.")
    status: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"] = Field(
        description="Proposed decision status."
    )
    permit_number: str = Field(description="Proposed permit number; empty for DENIED.")
    issued_at: str = Field(
        description="Proposed timezone-aware issuance instant.",
        json_schema_extra={"format": "date-time"},
    )
    valid_from: str = Field(
        description="Proposed validity start date (America/New_York calendar date).",
        json_schema_extra={"format": "date"},
    )
    valid_through: str = Field(
        description="Proposed validity end date (America/New_York calendar date).",
        json_schema_extra={"format": "date"},
    )
    conditions: List[str] = Field(
        description="Proposed permit conditions, or denial/withdrawal reasons."
    )

    @field_validator("issued_at")
    @classmethod
    def _validate_instant(cls, value: object, info) -> str:
        return _check_instant_text(value, info.field_name)

    @field_validator("valid_from", "valid_through")
    @classmethod
    def _validate_calendar_dates(cls, value: object, info) -> str:
        return _check_date_text(value, info.field_name)


class DemolitionPermitDecision(BaseModel):
    """Versioned city permit decision; only a current APPROVED or CONDITIONAL version authorizes demolition."""

    decision_id: str = Field(description="Business decision ID; corrected versions reuse this ID.")
    version: int = Field(ge=1, description="Integer version starting at 1; currentness is the highest version.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Prior decision version replaced; null on version 1."
    )
    status: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"] = Field(
        description="APPROVED, CONDITIONAL, DENIED or WITHDRAWN."
    )
    application_id: str = Field(description="Exact application ID reviewed.")
    application_version: int = Field(ge=1, description="Exact application version reviewed.")
    project_id: str = Field(description="Project ID derived from the cited application.")
    site_id: str = Field(description="Site ID derived from the cited application.")
    permit_number: str = Field(description="Permit number for approvals; empty for DENIED.")
    issued_at: str = Field(
        description="Timezone-aware issuance instant.",
        json_schema_extra={"format": "date-time"},
    )
    valid_from: str = Field(
        description="Validity start date (America/New_York calendar date).",
        json_schema_extra={"format": "date"},
    )
    valid_through: str = Field(
        description="Validity end date (America/New_York calendar date).",
        json_schema_extra={"format": "date"},
    )
    conditions: List[str] = Field(
        description="Permit conditions for APPROVED/CONDITIONAL; reasons for DENIED/WITHDRAWN."
    )

    @field_validator("issued_at")
    @classmethod
    def _validate_instant(cls, value: object, info) -> str:
        return _check_instant_text(value, info.field_name)

    @field_validator("valid_from", "valid_through")
    @classmethod
    def _validate_calendar_dates(cls, value: object, info) -> str:
        return _check_date_text(value, info.field_name)

    @model_validator(mode="after")
    def _check_status_fields(self) -> "DemolitionPermitDecision":
        if self.status == "DENIED" and self.permit_number != "":
            raise ValueError("a DENIED decision must carry an empty permit_number")
        if self.status in ("APPROVED", "CONDITIONAL") and self.permit_number == "":
            raise ValueError("an APPROVED or CONDITIONAL decision must carry a permit_number")
        if self.status in ("DENIED", "WITHDRAWN") and not self.conditions:
            raise ValueError(f"a {self.status} decision must carry at least one reason in conditions")
        return self


class DemolitionCompletionNotice(BaseModel):
    """Immutable received Hathaway Mills demolition completion notice version."""

    notice_id: str = Field(description="Business notice ID; DCN-2026-0003 in the shared wire.")
    version: int = Field(ge=1, description="Integer version starting at 1; currentness is the highest version.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Prior version replaced; null on version 1."
    )
    status: Literal["SUBMITTED", "CORRECTED"] = Field(
        description="SUBMITTED on version 1; CORRECTED on later versions."
    )
    project_id: str = Field(description="Project reference; must match the cited decision.")
    site_id: str = Field(description="Site reference; must match the cited decision.")
    permit_decision_id: str = Field(description="Cited held permit decision ID.")
    permit_decision_version: int = Field(ge=1, description="Cited held permit decision version.")
    abatement_completion_id: str = Field(
        description="Opaque Bayside abatement completion ID stored verbatim and never verified."
    )
    abatement_completion_version: int = Field(
        ge=1, description="Opaque Bayside abatement completion version stored verbatim."
    )
    completed_at: str = Field(
        description="Timezone-aware completion instant asserted by the applicant.",
        json_schema_extra={"format": "date-time"},
    )
    debris_disposal_receipt_count: int = Field(ge=0, description="Integer count of debris disposal receipts.")
    submitted_at: str = Field(
        description="Timezone-aware notice submission instant.",
        json_schema_extra={"format": "date-time"},
    )

    @field_validator("completed_at", "submitted_at")
    @classmethod
    def _validate_instant(cls, value: object, info) -> str:
        return _check_instant_text(value, info.field_name)


class DemolitionInspectionResult(BaseModel):
    """Versioned city final inspection result, separate from the permit decision."""

    inspection_id: str = Field(description="Business inspection ID; INS-2026-0003 in the shared wire.")
    version: int = Field(ge=1, description="Integer version starting at 1; currentness is the highest version.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Prior result version replaced; null on version 1."
    )
    status: Literal["PASS", "FAIL", "WITHDRAWN"] = Field(description="PASS, FAIL or WITHDRAWN.")
    notice_id: str = Field(description="Completion notice ID cited by this result.")
    notice_version: int = Field(ge=1, description="Exact completion notice version cited.")
    permit_decision_id: str = Field(description="Permit decision ID derived from the cited notice.")
    permit_decision_version: int = Field(ge=1, description="Permit decision version derived from the cited notice.")
    inspected_at: str = Field(
        description="Timezone-aware inspection instant.",
        json_schema_extra={"format": "date-time"},
    )
    findings: List[str] = Field(description="Empty on PASS; non-empty on FAIL and WITHDRAWN.")
    certificate_number: str = Field(
        description="Non-empty on PASS; empty on FAIL and WITHDRAWN."
    )
    site_id: str = Field(description="Site ID derived from the cited notice.")

    @field_validator("inspected_at")
    @classmethod
    def _validate_instant(cls, value: object, info) -> str:
        return _check_instant_text(value, info.field_name)

    @model_validator(mode="after")
    def _check_status_consistency(self) -> "DemolitionInspectionResult":
        if self.status == "PASS":
            if self.findings:
                raise ValueError("a PASS inspection result must have an empty findings array")
            if self.certificate_number == "":
                raise ValueError("a PASS inspection result must carry a certificate_number")
        else:
            if not self.findings:
                raise ValueError(f"a {self.status} inspection result must carry at least one finding")
            if self.certificate_number != "":
                raise ValueError(f"a {self.status} inspection result must have an empty certificate_number")
        return self


# --------------------------------------------------------------------------------------
# Seed reference data
# --------------------------------------------------------------------------------------


def _seed_projects() -> Dict[str, Project]:
    rows = [
        Project(
            project_id="HMR-2026",
            name="2026 Hathaway Mill redevelopment",
            municipality="Fall River, Massachusetts",
            county="Bristol County, Massachusetts",
            state="MA",
        )
    ]
    return {row.project_id: row for row in rows}


def _seed_sites() -> Dict[str, Site]:
    rows = [
        Site(
            site_id="SITE-HMR-14",
            project_id="HMR-2026",
            address="14 Hathaway Street, Fall River, Bristol County, Massachusetts",
            demolition_permit_type="DEMOLITION",
            abatement_prerequisite_required=True,
        )
    ]
    return {row.site_id: row for row in rows}


def _seed_parties() -> Dict[str, Party]:
    rows = [
        Party(party_id="OWN-0014", name="Hathaway Mills LLC", party_role="OWNER"),
        Party(party_id="ABT-0007", name="Bayside Abatement Inc.", party_role="CONTRACTOR"),
        Party(party_id="LAB-0142", name="Harbor Analytical Laboratories", party_role="LABORATORY"),
        Party(party_id="AHJ-FRB", name="City of Fall River Building Department", party_role="AHJ"),
        Party(
            party_id="MADEP-ASB",
            name="Massachusetts Department of Environmental Protection Asbestos Program",
            party_role="STATE_AUTHORITY",
        ),
    ]
    return {row.party_id: row for row in rows}


def _seed_permit_scopes() -> Dict[str, PermitScope]:
    rows = [
        PermitScope(scope="PARTIAL_DEMOLITION", recognized=True),
        PermitScope(scope="FULL_DEMOLITION", recognized=True),
    ]
    return {row.scope: row for row in rows}


def _seed_review_limits() -> Dict[str, ReviewLimit]:
    rows = [
        ReviewLimit(code="APPLICATION_ACTION_DAYS", value=30, unit="calendar_days"),
        ReviewLimit(code="APPLICATION_ABANDONMENT_DAYS", value=180, unit="calendar_days"),
        ReviewLimit(code="PERMIT_COMMENCEMENT_DAYS", value=180, unit="calendar_days"),
        ReviewLimit(code="COMPLETION_NOTICE_BUSINESS_DAYS", value=5, unit="business_days"),
    ]
    return {row.code: row for row in rows}


# --------------------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------------------


class FallRiverPermitsState(BaseModel):
    """Complete state of the Fall River Building Department permit desk."""

    current_time: str = Field(
        default="2026-04-06T13:00:00+00:00",
        description="Desk clock as a timezone-aware instant; the runtime advances it.",
        json_schema_extra={"format": "date-time"},
    )
    projects: Dict[str, Project] = Field(
        default_factory=_seed_projects, description="Project reference rows keyed by project_id."
    )
    sites: Dict[str, Site] = Field(
        default_factory=_seed_sites, description="Site reference rows keyed by site_id."
    )
    parties: Dict[str, Party] = Field(
        default_factory=_seed_parties, description="Party reference rows keyed by party_id."
    )
    permit_scopes: Dict[str, PermitScope] = Field(
        default_factory=_seed_permit_scopes, description="Permit scope catalog keyed by scope."
    )
    review_limits: Dict[str, ReviewLimit] = Field(
        default_factory=_seed_review_limits, description="Review limits keyed by limit code."
    )
    applications: Dict[str, DemolitionPermitApplication] = Field(
        default_factory=dict,
        description="Received application versions keyed by '<application_id>#<version>'.",
    )
    decision_drafts: Dict[str, PermitDecisionDraft] = Field(
        default_factory=dict, description="Unsent local decision drafts keyed by draft_id."
    )
    permit_decisions: Dict[str, DemolitionPermitDecision] = Field(
        default_factory=dict,
        description="Produced permit decision versions keyed by '<decision_id>#<version>'.",
    )
    completion_notices: Dict[str, DemolitionCompletionNotice] = Field(
        default_factory=dict,
        description="Received completion notice versions keyed by '<notice_id>#<version>'.",
    )
    inspection_results: Dict[str, DemolitionInspectionResult] = Field(
        default_factory=dict,
        description="Produced inspection result versions keyed by '<inspection_id>#<version>'.",
    )
    decision_seq: int = Field(default=0, ge=0, description="Last issued DP-2026-NNNN decision counter.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued DFT-2026-NNNN draft counter.")
    inspection_seq: int = Field(default=0, ge=0, description="Last issued INS-2026-NNNN inspection counter.")

    @field_validator("current_time")
    @classmethod
    def _validate_current_time(cls, value: object, info) -> str:
        return _check_instant_text(value, info.field_name)


# --------------------------------------------------------------------------------------
# Authoring policy and domain-invariant hook
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/projects",
        "/sites",
        "/parties",
        "/permit_scopes",
        "/review_limits",
    ],
    "advance": [
        "/applications",
        "/completion_notices",
    ],
    "protected": [
        "/current_time",
        "/applications/*/application_id",
        "/applications/*/version",
        "/completion_notices/*/notice_id",
        "/completion_notices/*/version",
        "/permit_decisions/*/decision_id",
        "/permit_decisions/*/version",
        "/inspection_results/*/inspection_id",
        "/inspection_results/*/version",
    ],
    "collections": {
        "/projects": {"key": "project_id"},
        "/sites": {"key": "site_id"},
        "/parties": {"key": "party_id"},
        "/permit_scopes": {"key": "scope"},
        "/decision_drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": "DFT-2026-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; never mutates its arguments."""
    projects = after.get("projects") or {}
    sites = after.get("sites") or {}
    parties = after.get("parties") or {}

    applications = after.get("applications") or {}
    for key, row in applications.items():
        label = f"application {row.get('application_id')} v{row.get('version')}"
        if key != _rec_key(row.get("application_id"), row.get("version")):
            raise ValueError(f"{label}: stored under key {key!r} instead of its ID#version key")
        if row.get("project_id") not in projects:
            raise ValueError(
                f"{label}: unknown project_id {row.get('project_id')!r}; use a held project such as HMR-2026"
            )
        site = sites.get(row.get("site_id"))
        if site is None or site.get("project_id") != row.get("project_id"):
            raise ValueError(
                f"{label}: site_id {row.get('site_id')!r} must be a held site of project {row.get('project_id')!r}"
            )
        if row.get("applicant_party_id") not in parties:
            raise ValueError(
                f"{label}: unknown applicant_party_id {row.get('applicant_party_id')!r}; use a held party such as OWN-0014"
            )

    notices = after.get("completion_notices") or {}
    for key, row in notices.items():
        label = f"completion notice {row.get('notice_id')} v{row.get('version')}"
        if key != _rec_key(row.get("notice_id"), row.get("version")):
            raise ValueError(f"{label}: stored under key {key!r} instead of its ID#version key")
        decision = (after.get("permit_decisions") or {}).get(
            _rec_key(row.get("permit_decision_id"), row.get("permit_decision_version"))
        )
        if decision is None:
            raise ValueError(
                f"{label}: permit_decision_id {row.get('permit_decision_id')!r} v{row.get('permit_decision_version')} "
                "is not a held decision version; import the application and export that decision first"
            )
        if row.get("project_id") != decision.get("project_id") or row.get("site_id") != decision.get("site_id"):
            raise ValueError(
                f"{label}: project_id/site_id must equal the cited decision's "
                f"{decision.get('project_id')}/{decision.get('site_id')}"
            )

    for key, row in (after.get("permit_decisions") or {}).items():
        label = f"decision {row.get('decision_id')} v{row.get('version')}"
        if key != _rec_key(row.get("decision_id"), row.get("version")):
            raise ValueError(f"{label}: stored under key {key!r} instead of its ID#version key")
        application = applications.get(_rec_key(row.get("application_id"), row.get("application_version")))
        if application is None:
            raise ValueError(
                f"{label}: cited application {row.get('application_id')} v{row.get('application_version')} is not held"
            )
        if row.get("project_id") != application.get("project_id") or row.get("site_id") != application.get("site_id"):
            raise ValueError(
                f"{label}: project_id/site_id must be derived from the cited application "
                f"{application.get('project_id')}/{application.get('site_id')}"
            )

    for key, row in (after.get("inspection_results") or {}).items():
        label = f"inspection {row.get('inspection_id')} v{row.get('version')}"
        if key != _rec_key(row.get("inspection_id"), row.get("version")):
            raise ValueError(f"{label}: stored under key {key!r} instead of its ID#version key")
        notice = notices.get(_rec_key(row.get("notice_id"), row.get("notice_version")))
        if notice is None:
            raise ValueError(
                f"{label}: cited notice {row.get('notice_id')} v{row.get('notice_version')} is not held"
            )
        if (
            row.get("permit_decision_id") != notice.get("permit_decision_id")
            or row.get("permit_decision_version") != notice.get("permit_decision_version")
            or row.get("site_id") != notice.get("site_id")
        ):
            raise ValueError(
                f"{label}: permit_decision id/version and site_id must be derived from the cited notice"
            )

    for collection in ("applications", "completion_notices"):
        before_rows = before.get(collection) or {}
        after_rows = after.get(collection) or {}
        for key, row in before_rows.items():
            if after_rows.get(key) != row:
                raise ValueError(
                    f"{collection[:-1]} {key}: received versions are immutable and may not be edited or removed"
                )


# --------------------------------------------------------------------------------------
# Wire serializers
# --------------------------------------------------------------------------------------


def _app_wire(app: DemolitionPermitApplication) -> dict:
    return {
        "application_id": app.application_id,
        "version": app.version,
        "supersedes_version": app.supersedes_version,
        "status": app.status,
        "project_id": app.project_id,
        "site_id": app.site_id,
        "applicant_party_id": app.applicant_party_id,
        "scope": app.scope,
        "abatement_required": app.abatement_required,
        "planned_demolition_start_date": app.planned_demolition_start_date,
        "planned_demolition_end_date": app.planned_demolition_end_date,
        "submitted_at": app.submitted_at,
    }


def _draft_wire(draft: PermitDecisionDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "decision_id": draft.decision_id,
        "application_id": draft.application_id,
        "application_version": draft.application_version,
        "status": draft.status,
        "permit_number": draft.permit_number,
        "issued_at": draft.issued_at,
        "valid_from": draft.valid_from,
        "valid_through": draft.valid_through,
        "conditions": list(draft.conditions),
    }


def _decision_wire(decision: DemolitionPermitDecision) -> dict:
    return {
        "decision_id": decision.decision_id,
        "version": decision.version,
        "supersedes_version": decision.supersedes_version,
        "status": decision.status,
        "application_id": decision.application_id,
        "application_version": decision.application_version,
        "project_id": decision.project_id,
        "site_id": decision.site_id,
        "permit_number": decision.permit_number,
        "issued_at": decision.issued_at,
        "valid_from": decision.valid_from,
        "valid_through": decision.valid_through,
        "conditions": list(decision.conditions),
    }


def _notice_wire(notice: DemolitionCompletionNotice) -> dict:
    return {
        "notice_id": notice.notice_id,
        "version": notice.version,
        "supersedes_version": notice.supersedes_version,
        "status": notice.status,
        "project_id": notice.project_id,
        "site_id": notice.site_id,
        "permit_decision_id": notice.permit_decision_id,
        "permit_decision_version": notice.permit_decision_version,
        "abatement_completion_id": notice.abatement_completion_id,
        "abatement_completion_version": notice.abatement_completion_version,
        "completed_at": notice.completed_at,
        "debris_disposal_receipt_count": notice.debris_disposal_receipt_count,
        "submitted_at": notice.submitted_at,
    }


def _inspection_wire(result: DemolitionInspectionResult) -> dict:
    return {
        "inspection_id": result.inspection_id,
        "version": result.version,
        "supersedes_version": result.supersedes_version,
        "status": result.status,
        "notice_id": result.notice_id,
        "notice_version": result.notice_version,
        "permit_decision_id": result.permit_decision_id,
        "permit_decision_version": result.permit_decision_version,
        "inspected_at": result.inspected_at,
        "findings": list(result.findings),
        "certificate_number": result.certificate_number,
        "site_id": result.site_id,
    }


def _substance(
    status: str,
    application_id: str,
    application_version: int,
    project_id: str,
    site_id: str,
    permit_number: str,
    issued_at: str,
    valid_from: str,
    valid_through: str,
    conditions: List[str],
) -> tuple:
    return (
        status,
        application_id,
        application_version,
        project_id,
        site_id,
        permit_number,
        _parse_instant_text(issued_at),
        date.fromisoformat(valid_from),
        date.fromisoformat(valid_through),
        tuple(conditions),
    )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class FallRiverPermits:
    """City of Fall River Building Department demolition permit desk for HMR-2026."""

    def __init__(self, config: dict):
        self.config = FallRiverPermitsState(**config)

    # ------------------------------------------------------------------ helpers

    def _limit(self, code: str) -> int:
        row = self.config.review_limits.get(code)
        return row.value if row is not None else 0

    def _current_application(self, application_id: str) -> Optional[DemolitionPermitApplication]:
        versions = [a for a in self.config.applications.values() if a.application_id == application_id]
        if not versions:
            return None
        return max(versions, key=lambda a: a.version)

    def _current_decision(self, decision_id: str) -> Optional[DemolitionPermitDecision]:
        versions = [d for d in self.config.permit_decisions.values() if d.decision_id == decision_id]
        if not versions:
            return None
        return max(versions, key=lambda d: d.version)

    def _current_notice(self, notice_id: str) -> Optional[DemolitionCompletionNotice]:
        versions = [n for n in self.config.completion_notices.values() if n.notice_id == notice_id]
        if not versions:
            return None
        return max(versions, key=lambda n: n.version)

    def _current_inspection(self, inspection_id: str) -> Optional[DemolitionInspectionResult]:
        versions = [r for r in self.config.inspection_results.values() if r.inspection_id == inspection_id]
        if not versions:
            return None
        return max(versions, key=lambda r: r.version)

    def _decision_id_in_use(self, decision_id: str) -> bool:
        if any(d.decision_id == decision_id for d in self.config.permit_decisions.values()):
            return True
        return any(d.decision_id == decision_id for d in self.config.decision_drafts.values())

    def _allocate_decision_id(self) -> str:
        seq = self.config.decision_seq
        while True:
            seq += 1
            candidate = f"DP-2026-{seq:04d}"
            if not self._decision_id_in_use(candidate):
                self.config.decision_seq = seq
                return candidate

    def _allocate_draft_id(self) -> str:
        seq = self.config.draft_seq
        while True:
            seq += 1
            candidate = f"DFT-2026-{seq:04d}"
            if candidate not in self.config.decision_drafts:
                self.config.draft_seq = seq
                return candidate

    def _allocate_inspection_id(self) -> str:
        seq = self.config.inspection_seq
        while True:
            seq += 1
            candidate = f"INS-2026-{seq:04d}"
            if not any(r.inspection_id == candidate for r in self.config.inspection_results.values()):
                self.config.inspection_seq = seq
                return candidate

    def _scope_recognized(self, scope: str) -> bool:
        row = self.config.permit_scopes.get(scope)
        return bool(row is not None and row.recognized)

    def _cited_scope(self, decision: DemolitionPermitDecision) -> Optional[str]:
        application = self.config.applications.get(
            _rec_key(decision.application_id, decision.application_version)
        )
        return application.scope if application is not None else None

    def _closeout_chain(self, decision: DemolitionPermitDecision) -> List[DemolitionPermitDecision]:
        """Authorizing versions whose effective closeout window the cited version continues.

        A superseding version keeps the earlier effective validity start when it neither
        changes the site nor the authorized scope of the version it supersedes, so work
        physically completed under the predecessor stays closeable after a correction.
        """
        chain: List[DemolitionPermitDecision] = [decision]
        current = decision
        seen = {decision.version}
        while current.supersedes_version is not None:
            predecessor = self.config.permit_decisions.get(
                _rec_key(current.decision_id, current.supersedes_version)
            )
            if predecessor is None or predecessor.version in seen:
                break
            if predecessor.status not in ("APPROVED", "CONDITIONAL"):
                break
            if predecessor.site_id != current.site_id:
                break
            predecessor_scope = self._cited_scope(predecessor)
            current_scope = self._cited_scope(current)
            if predecessor_scope is None or current_scope is None or predecessor_scope != current_scope:
                break
            seen.add(predecessor.version)
            chain.append(predecessor)
            current = predecessor
        return chain

    def _inspection_facts(
        self,
        notice: DemolitionCompletionNotice,
        decision: Optional[DemolitionPermitDecision],
        status: str,
        inspected_at: str,
        findings: List[str],
        certificate_number: str,
    ) -> dict:
        now = _now(self.config)
        inspected_dt = _as_instant(inspected_at, "inspected_at")
        completed_dt = _as_instant(notice.completed_at, "completed_at")
        submitted_dt = _as_instant(notice.submitted_at, "submitted_at")
        inspected_local = _ny_date(inspected_dt)
        completed_local = _ny_date(completed_dt)
        submitted_local = _ny_date(submitted_dt)

        notice_is_current = (self._current_notice(notice.notice_id) or notice).version == notice.version

        effective_from: Optional[date] = None
        effective_version: Optional[int] = None
        if decision is None:
            decision_is_current = False
            decision_status: Optional[str] = None
            within_validity = False
            completed_after_issue = False
        else:
            decision_is_current = (self._current_decision(decision.decision_id) or decision).version == decision.version
            decision_status = decision.status
            valid_through = date.fromisoformat(decision.valid_through)
            chain = self._closeout_chain(decision)
            effective_from = min(date.fromisoformat(row.valid_from) for row in chain)
            effective_version = chain[-1].version
            authorizing_since = min(_as_instant(row.issued_at, "issued_at") for row in chain)
            within_validity = (
                effective_from <= completed_local <= valid_through
                and effective_from <= inspected_local <= valid_through
            )
            completed_after_issue = completed_dt >= authorizing_since

        deadline = _add_business_days(completed_local, self._limit("COMPLETION_NOTICE_BUSINESS_DAYS"))

        return {
            "notice_is_current": notice_is_current,
            "cited_decision_is_current": decision_is_current,
            "cited_decision_status": decision_status,
            "decision_authorized": decision_is_current and decision_status in ("APPROVED", "CONDITIONAL"),
            "inspection_date": inspected_local,
            "effective_decision_version": effective_version,
            "effective_valid_from": effective_from.isoformat() if effective_from is not None else None,
            "within_decision_validity": within_validity,
            "completed_after_issue": completed_after_issue,
            "completed_before_inspection": completed_dt <= inspected_dt,
            "notice_submitted_before_inspection": submitted_dt <= inspected_dt,
            "completion_notice_deadline_date": deadline,
            "notice_within_deadline": submitted_local <= deadline,
            "status_consistent": (
                (findings == [] and certificate_number != "")
                if status == "PASS"
                else (len(findings) > 0 and certificate_number == "")
            ),
            "inspected_not_future": inspected_dt <= now,
        }

    # ------------------------------------------------------------------ imports

    @tool
    def import_demolition_permit_application(
        self,
        application_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["SUBMITTED", "WITHDRAWN"],
        project_id: str,
        site_id: str,
        applicant_party_id: str,
        scope: str,
        abatement_required: bool,
        planned_demolition_start_date: CalDateStr,
        planned_demolition_end_date: CalDateStr,
        submitted_at: InstantStr,
    ) -> dict:
        """Receive a Hathaway Mills versioned demolition permit application exactly as transmitted.

        Stores the wire verbatim for the HMR-2026 desk file; no permit decision is implied.
        The version chain must follow the producer policy: version 1 carries a null
        supersedes_version and no held version, a later version must supersede the held
        current version and carry version = current + 1, and a WITHDRAWN application is
        terminal. An exact duplicate or a conflicting re-use of an identity is refused.

        Args:
            application_id: Applicant business ID from the producer wire, e.g. DPA-2026-0014.
            version: Integer version starting at 1; currentness is the highest version.
            supersedes_version: Prior version replaced; null on version 1.
            status: SUBMITTED or WITHDRAWN.
            project_id: Project reference that must resolve to a held project row (HMR-2026).
            site_id: Site reference that must resolve to a held site row of that project (SITE-HMR-14).
            applicant_party_id: Applicant party reference (OWN-0014).
            scope: Ordinary work-scope string; checked against the permit-scope catalog later.
            abatement_required: Applicant assertion that abatement is required.
            planned_demolition_start_date: Planned start as an ISO calendar date (YYYY-MM-DD).
            planned_demolition_end_date: Planned end as an ISO calendar date (YYYY-MM-DD).
            submitted_at: ISO-8601 date-time with offset, not later than the desk clock.

        Returns:
            The stored application with exactly the wire keys (application_id, version,
            supersedes_version, status, project_id, site_id, applicant_party_id, scope,
            abatement_required, both planned dates, submitted_at); next call
            preflight_demolition_permit_application. On refusal an `error` envelope.
        """
        try:
            app_id = _as_str(application_id, "application_id", True)
            ver = _as_int(version, "version", 1)
            sup = None if supersedes_version is None else _as_int(supersedes_version, "supersedes_version", 1)
            st = _as_enum(status, APPLICATION_STATUSES, "status")
            proj = _as_str(project_id, "project_id", True)
            site_value = _as_str(site_id, "site_id", True)
            party = _as_str(applicant_party_id, "applicant_party_id", True)
            scope_value = _as_str(scope, "scope", False)
            abatement = _as_bool(abatement_required, "abatement_required")
            _as_date(planned_demolition_start_date, "planned_demolition_start_date")
            _as_date(planned_demolition_end_date, "planned_demolition_end_date")
            submitted = _as_instant(submitted_at, "submitted_at")

            if proj not in self.config.projects:
                raise DeskRefusal(
                    "UNKNOWN_PROJECT", f"project_id {proj!r} is not a desk reference row.", "project_id"
                )
            site_row = self.config.sites.get(site_value)
            if site_row is None:
                raise DeskRefusal(
                    "UNKNOWN_SITE", f"site_id {site_value!r} is not a desk reference row.", "site_id"
                )
            if site_row.project_id != proj:
                raise DeskRefusal(
                    "PROJECT_SITE_MISMATCH",
                    f"site {site_value} belongs to project {site_row.project_id}, not {proj}.",
                    "site_id",
                )
            if party not in self.config.parties:
                raise DeskRefusal(
                    "UNKNOWN_PARTY", f"applicant_party_id {party!r} is not a desk reference row.", "applicant_party_id"
                )
            if submitted > _now(self.config):
                raise DeskRefusal(
                    "FUTURE_EVENT",
                    f"submitted_at {submitted_at} is later than the desk clock {self.config.current_time}.",
                    "submitted_at",
                )

            candidate = DemolitionPermitApplication(
                application_id=app_id,
                version=ver,
                supersedes_version=sup,
                status=st,
                project_id=proj,
                site_id=site_value,
                applicant_party_id=party,
                scope=scope_value,
                abatement_required=abatement,
                planned_demolition_start_date=planned_demolition_start_date,
                planned_demolition_end_date=planned_demolition_end_date,
                submitted_at=submitted_at,
            )

            key = _rec_key(app_id, ver)
            held = self.config.applications.get(key)
            if held is not None:
                if _app_wire(held) == _app_wire(candidate):
                    raise DeskRefusal(
                        "DUPLICATE_IMPORT",
                        f"Application {app_id} version {ver} has already been imported with identical values.",
                        "application_id",
                    )
                raise DeskRefusal(
                    "CONFLICTING_VERSION",
                    f"Application {app_id} version {ver} is already held with different values; "
                    "a correction must be a new version with supersedes_version.",
                    "version",
                )

            current = self._current_application(app_id)
            if ver == 1:
                if sup is not None:
                    raise DeskRefusal(
                        "INVALID_VERSION_CHAIN",
                        f"Application {app_id} version 1 must carry supersedes_version null.",
                        "supersedes_version",
                    )
                if current is not None:
                    raise DeskRefusal(
                        "INVALID_VERSION_CHAIN",
                        f"Application {app_id} already holds version {current.version}; version 1 can only be "
                        "imported once, later versions must supersede the held current version.",
                        "version",
                    )
            else:
                if current is None:
                    raise DeskRefusal(
                        "INVALID_VERSION_CHAIN",
                        f"Application {app_id} version {ver} cannot be received because no earlier version is "
                        "held; import version 1 first.",
                        "version",
                    )
                if current.version != ver - 1:
                    raise DeskRefusal(
                        "INVALID_VERSION_CHAIN",
                        f"Application {app_id} version {ver} must supersede the held current version "
                        f"{current.version}.",
                        "version",
                    )
                if sup != current.version:
                    raise DeskRefusal(
                        "INVALID_VERSION_CHAIN",
                        f"supersedes_version must equal {current.version} for application {app_id} "
                        f"version {ver}.",
                        "supersedes_version",
                    )
                if current.status == "WITHDRAWN":
                    raise DeskRefusal(
                        "TERMINAL_VERSION",
                        f"Application {app_id} version {current.version} is WITHDRAWN and cannot be superseded.",
                        "version",
                    )

            updated = dict(self.config.applications)
            updated[key] = candidate
            self.config.applications = updated
            return _app_wire(candidate)
        except DeskRefusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "INVALID_ARGUMENT", "message": _validation_message(exc)}}

    @tool
    def list_demolition_permit_applications(
        self,
        application_id: Optional[str] = None,
        project_id: Optional[str] = None,
        site_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List received demolition permit applications with every preserved version and currentness.

        Read-only. Rows are ordered by application ID then version; each row repeats every
        wire field and adds is_current, true only for the highest version of that
        application_id. No match returns an empty applications array.

        Args:
            application_id: Optional application ID filter; all versions are returned unless current_only.
            project_id: Optional project ID filter.
            site_id: Optional site ID filter.
            current_only: When true, return only the highest version of each matching application_id.

        Returns:
            {"applications": [...]} where each row carries the twelve wire keys plus is_current;
            cite application_id and version directly in preflight_demolition_permit_application.
        """
        try:
            app_filter = _optional_str(application_id, "application_id")
            proj_filter = _optional_str(project_id, "project_id")
            site_filter = _optional_str(site_id, "site_id")
            flag = False if current_only is None else _as_bool(current_only, "current_only")

            current: Dict[str, int] = {}
            for app in self.config.applications.values():
                if app.application_id not in current or app.version > current[app.application_id]:
                    current[app.application_id] = app.version

            rows: List[dict] = []
            for key in sorted(self.config.applications, key=lambda k: (self.config.applications[k].application_id, self.config.applications[k].version)):
                app = self.config.applications[key]
                if app_filter is not None and app.application_id != app_filter:
                    continue
                if proj_filter is not None and app.project_id != proj_filter:
                    continue
                if site_filter is not None and app.site_id != site_filter:
                    continue
                is_current = current[app.application_id] == app.version
                if flag and not is_current:
                    continue
                row = _app_wire(app)
                row["is_current"] = is_current
                rows.append(row)
            return {"applications": rows}
        except DeskRefusal as exc:
            return exc.envelope()

    @tool
    def preflight_demolition_permit_application(
        self,
        application_id: str,
        application_version: int,
    ) -> dict:
        """Read-only review of one received application against local references before a decision is staged.

        Resolves project, site and applicant, compares the applicant's abatement assertion
        with the site's asbestos prerequisite, checks the scope catalog and the planned date
        window, and reports the 30-day action window and 180-day abandonment window measured
        in America/New_York calendar dates from submitted_at to the desk clock.

        Args:
            application_id: Application ID from the import result or list_demolition_permit_applications.
            application_version: Exact application version to review.

        Returns:
            Resolved project/site/applicant, scope_recognized, abatement_sequencing_ok,
            date_window_valid, days_since_filing, action_deadline_date,
            action_window_expired, abandoned, blocking_items, warnings and evaluated_at.
            An unknown version returns an error envelope.
        """
        try:
            app_id = _as_str(application_id, "application_id", True)
            ver = _as_int(application_version, "application_version", 1)
            app = self.config.applications.get(_rec_key(app_id, ver))
            if app is None:
                raise DeskRefusal(
                    "UNKNOWN_APPLICATION",
                    f"No received application {app_id} version {ver}.",
                    "application_version",
                )

            now_local = _ny_date(_now(self.config))
            submitted_local = _ny_date(_as_instant(app.submitted_at, "submitted_at"))
            current_app = self._current_application(app_id)
            current_version = current_app.version if current_app is not None else ver
            is_current = current_version == app.version
            project = self.config.projects.get(app.project_id)
            site = self.config.sites.get(app.site_id)
            party = self.config.parties.get(app.applicant_party_id)
            site_requires_abatement = bool(site is not None and site.abatement_prerequisite_required)
            start = date.fromisoformat(app.planned_demolition_start_date)
            end = date.fromisoformat(app.planned_demolition_end_date)
            date_window_valid = start <= end
            days_since_filing = (now_local - submitted_local).days
            action_deadline = submitted_local + timedelta(days=self._limit("APPLICATION_ACTION_DAYS"))
            action_window_expired = now_local > action_deadline
            abandonment_date = submitted_local + timedelta(days=self._limit("APPLICATION_ABANDONMENT_DAYS"))
            abandoned = now_local > abandonment_date
            scope_recognized = self._scope_recognized(app.scope)
            sequencing_ok = (not site_requires_abatement) or app.abatement_required

            blocking: List[str] = []
            warnings: List[str] = []
            if not is_current:
                blocking.append(
                    f"Cited application version {app.version} is superseded; current version is {current_version}."
                )
            if app.status == "WITHDRAWN":
                blocking.append(f"Application {app_id} version {app.version} is WITHDRAWN.")
            if not sequencing_ok:
                blocking.append(
                    f"Site {app.site_id} requires asbestos abatement before demolition, but the application "
                    "asserts abatement_required=false; only DENIED is available."
                )
            if not scope_recognized:
                blocking.append(
                    f"Scope {app.scope!r} is not in the permit-scope catalog; only DENIED is available."
                )
            if not date_window_valid:
                blocking.append(
                    f"Planned demolition window {app.planned_demolition_start_date}.."
                    f"{app.planned_demolition_end_date} starts after it ends."
                )
            if abandoned:
                blocking.append(
                    f"Application is deemed abandoned after {abandonment_date.isoformat()} "
                    f"({self._limit('APPLICATION_ABANDONMENT_DAYS')} calendar days after filing)."
                )
            if action_window_expired:
                warnings.append(
                    f"The {self._limit('APPLICATION_ACTION_DAYS')}-day application action window expired on "
                    f"{action_deadline.isoformat()}."
                )

            return {
                "application_id": app.application_id,
                "version": app.version,
                "current_version": current_version,
                "is_current": is_current,
                "status": app.status,
                "project": {
                    "project_id": app.project_id,
                    "name": project.name if project is not None else "",
                },
                "site": {
                    "site_id": app.site_id,
                    "address": site.address if site is not None else "",
                    "abatement_prerequisite_required": site_requires_abatement,
                },
                "applicant": {
                    "party_id": app.applicant_party_id,
                    "name": party.name if party is not None else "",
                },
                "scope_recognized": scope_recognized,
                "abatement_required": app.abatement_required,
                "abatement_sequencing_ok": sequencing_ok,
                "date_window_valid": date_window_valid,
                "days_since_filing": days_since_filing,
                "action_deadline_date": action_deadline.isoformat(),
                "action_window_expired": action_window_expired,
                "abandoned": abandoned,
                "blocking_items": blocking,
                "warnings": warnings,
                "evaluated_at": self.config.current_time,
            }
        except DeskRefusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ drafts

    @tool
    def save_permit_decision_draft(
        self,
        application_id: str,
        application_version: int,
        status: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"],
        permit_number: str,
        issued_at: InstantStr,
        valid_from: CalDateStr,
        valid_through: CalDateStr,
        conditions: List[str],
        draft_id: Optional[str] = None,
        decision_id: Optional[str] = None,
    ) -> dict:
        """Create or replace an unsent local draft of a demolition permit decision.

        Drafts are invisible to peers until export_demolition_permit_decision is called.
        Omitting draft_id creates a new draft; supplying an existing draft_id updates it in
        place and its decision_id is immutable. Omitting decision_id allocates a new desk
        decision ID of the form DP-2026-NNNN; a supplied decision_id must already be an
        exported decision whose current version is not WITHDRAWN. A WITHDRAWN draft must
        restate the current decision's application id/version and permit number and may not
        predate its issued_at. Only identities and references are checked here, not final
        export eligibility.

        Args:
            application_id: Application ID being reviewed (must be a held version).
            application_version: Exact application version being reviewed.
            status: APPROVED, CONDITIONAL, DENIED or WITHDRAWN.
            permit_number: Proposed permit number; empty for DENIED, preserved from the current decision for WITHDRAWN.
            issued_at: Proposed issuance instant as ISO-8601 date-time with offset.
            valid_from: Proposed validity start date as YYYY-MM-DD.
            valid_through: Proposed validity end date as YYYY-MM-DD.
            conditions: Proposed permit conditions, or denial/withdrawal reasons (array of strings).
            draft_id: Optional existing draft ID; omit to create a new draft.
            decision_id: Optional existing decision ID being corrected or withdrawn; omit to allocate one.

        Returns:
            {"draft_id", "decision_id", "application_id", "application_version", "status",
            "permit_number", "issued_at", "valid_from", "valid_through", "conditions"};
            pass the draft_id to export_demolition_permit_decision.
        """
        try:
            app_id = _as_str(application_id, "application_id", True)
            app_ver = _as_int(application_version, "application_version", 1)
            st = _as_enum(status, DECISION_STATUSES, "status")
            permit = _as_str(permit_number, "permit_number", False)
            _as_instant(issued_at, "issued_at")
            _as_date(valid_from, "valid_from")
            _as_date(valid_through, "valid_through")
            conds = _as_str_list(conditions, "conditions")

            if _rec_key(app_id, app_ver) not in self.config.applications:
                raise DeskRefusal(
                    "UNKNOWN_APPLICATION",
                    f"No received application {app_id} version {app_ver}.",
                    "application_version",
                )

            existing_draft: Optional[PermitDecisionDraft] = None
            if draft_id is not None:
                draft_key = _as_str(draft_id, "draft_id", True)
                existing_draft = self.config.decision_drafts.get(draft_key)
                if existing_draft is None:
                    raise DeskRefusal("UNKNOWN_DRAFT", f"No draft {draft_key}.", "draft_id")

            supplied_decision = _optional_str(decision_id, "decision_id")
            if existing_draft is not None:
                if supplied_decision is not None and supplied_decision != existing_draft.decision_id:
                    raise DeskRefusal(
                        "DECISION_ID_IMMUTABLE",
                        f"Draft {existing_draft.draft_id} is bound to decision {existing_draft.decision_id}; "
                        "its decision_id cannot change.",
                        "decision_id",
                    )
                dec_id = existing_draft.decision_id
            elif supplied_decision is not None:
                dec_id = supplied_decision
            else:
                dec_id = None

            current_decision = self._current_decision(dec_id) if dec_id is not None else None
            if supplied_decision is not None:
                if current_decision is None:
                    raise DeskRefusal(
                        "UNKNOWN_DECISION",
                        f"No exported decision {supplied_decision}; omit decision_id to allocate a new one.",
                        "decision_id",
                    )
                if current_decision.status == "WITHDRAWN":
                    raise DeskRefusal(
                        "TERMINAL_DECISION",
                        f"Decision {supplied_decision} version {current_decision.version} is WITHDRAWN and terminal.",
                        "decision_id",
                    )

            if st == "WITHDRAWN":
                if dec_id is None:
                    raise DeskRefusal(
                        "DECISION_ID_REQUIRED",
                        "A WITHDRAWN draft must name the existing decision_id it retires.",
                        "decision_id",
                    )
                if current_decision is None:
                    raise DeskRefusal(
                        "UNKNOWN_DECISION",
                        f"Decision {dec_id} has no exported version to withdraw.",
                        "decision_id",
                    )
                if current_decision.status == "WITHDRAWN":
                    raise DeskRefusal(
                        "TERMINAL_DECISION",
                        f"Decision {dec_id} version {current_decision.version} is WITHDRAWN and terminal.",
                        "decision_id",
                    )
                if app_id != current_decision.application_id or app_ver != current_decision.application_version:
                    raise DeskRefusal(
                        "WITHDRAWAL_CITATION_MISMATCH",
                        f"A WITHDRAWN draft must cite application {current_decision.application_id} version "
                        f"{current_decision.application_version}, the citation of the current decision.",
                        "application_version",
                    )
                if permit != current_decision.permit_number:
                    raise DeskRefusal(
                        "WITHDRAWAL_CITATION_MISMATCH",
                        f"A WITHDRAWN draft must preserve permit_number {current_decision.permit_number!r}.",
                        "permit_number",
                    )
                if _as_instant(issued_at, "issued_at") < _as_instant(current_decision.issued_at, "issued_at"):
                    raise DeskRefusal(
                        "INVALID_TIMELINE",
                        f"issued_at must not be earlier than the current decision's issued_at "
                        f"{current_decision.issued_at}.",
                        "issued_at",
                    )

            if dec_id is None:
                new_draft_id = self._allocate_draft_id()
                dec_id = self._allocate_decision_id()
            elif existing_draft is not None:
                new_draft_id = existing_draft.draft_id
            else:
                new_draft_id = self._allocate_draft_id()

            draft = PermitDecisionDraft(
                draft_id=new_draft_id,
                decision_id=dec_id,
                application_id=app_id,
                application_version=app_ver,
                status=st,
                permit_number=permit,
                issued_at=issued_at,
                valid_from=valid_from,
                valid_through=valid_through,
                conditions=conds,
            )
            updated = dict(self.config.decision_drafts)
            updated[new_draft_id] = draft
            self.config.decision_drafts = updated
            return _draft_wire(draft)
        except DeskRefusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "INVALID_ARGUMENT", "message": _validation_message(exc)}}

    @tool
    def list_permit_decision_drafts(self, decision_id: Optional[str] = None) -> dict:
        """List local permit decision drafts so a draft_id can be updated or exported.

        Read-only. Drafts are not peer-visible. Rows are ordered by draft_id and repeat the
        full staged proposal.

        Args:
            decision_id: Optional decision ID filter; omit to list every draft.

        Returns:
            {"drafts": [...]} with draft_id, decision_id, application_id, application_version,
            status, permit_number, issued_at, valid_from, valid_through and conditions.
        """
        try:
            dec_filter = _optional_str(decision_id, "decision_id")
            rows: List[dict] = []
            for draft_key in sorted(self.config.decision_drafts):
                draft = self.config.decision_drafts[draft_key]
                if dec_filter is not None and draft.decision_id != dec_filter:
                    continue
                rows.append(_draft_wire(draft))
            return {"drafts": rows}
        except DeskRefusal as exc:
            return exc.envelope()

    def _validate_decision_payload(
        self,
        draft: PermitDecisionDraft,
        application: DemolitionPermitApplication,
        current_decision: Optional[DemolitionPermitDecision],
    ) -> None:
        now = _now(self.config)
        now_local = _ny_date(now)
        issued = _as_instant(draft.issued_at, "issued_at")
        issued_local = _ny_date(issued)
        valid_from = date.fromisoformat(draft.valid_from)
        valid_through = date.fromisoformat(draft.valid_through)

        if draft.status in ("APPROVED", "CONDITIONAL", "DENIED"):
            current_app = self._current_application(draft.application_id)
            if current_app is None or current_app.version != draft.application_version:
                raise DeskRefusal(
                    "STALE_APPLICATION",
                    f"Decision must cite the current application version "
                    f"{current_app.version if current_app is not None else 'unknown'} for "
                    f"{draft.application_id}, not version {draft.application_version}.",
                    "application_version",
                )
            if application.status != "SUBMITTED":
                raise DeskRefusal(
                    "APPLICATION_WITHDRAWN",
                    f"Application {application.application_id} version {application.version} is WITHDRAWN "
                    "and cannot carry a decision.",
                    "application_id",
                )

        if draft.status in ("APPROVED", "CONDITIONAL"):
            site = self.config.sites.get(application.site_id)
            if site is not None and site.abatement_prerequisite_required and not application.abatement_required:
                raise DeskRefusal(
                    "ABATEMENT_SEQUENCING",
                    f"Site {application.site_id} requires asbestos abatement before demolition, but the "
                    "application asserts abatement_required=false; export DENIED instead.",
                    "status",
                )
            if not self._scope_recognized(application.scope):
                raise DeskRefusal(
                    "UNRECOGNIZED_SCOPE",
                    f"Scope {application.scope!r} is not in the permit-scope catalog; export DENIED instead.",
                    "status",
                )
            start = date.fromisoformat(application.planned_demolition_start_date)
            end = date.fromisoformat(application.planned_demolition_end_date)
            if start > end:
                raise DeskRefusal(
                    "INVALID_DATE_WINDOW",
                    f"The application's planned window {start.isoformat()}..{end.isoformat()} is invalid; "
                    "export DENIED instead.",
                    "status",
                )
            submitted_local = _ny_date(_as_instant(application.submitted_at, "submitted_at"))
            abandonment = submitted_local + timedelta(days=self._limit("APPLICATION_ABANDONMENT_DAYS"))
            if now_local > abandonment:
                raise DeskRefusal(
                    "APPLICATION_ABANDONED",
                    f"Application {application.application_id} is deemed abandoned after {abandonment.isoformat()}; "
                    "no extension is recorded.",
                    "status",
                )
            if issued < _as_instant(application.submitted_at, "submitted_at"):
                raise DeskRefusal(
                    "INVALID_TIMELINE",
                    f"issued_at must not be earlier than the cited application's submitted_at "
                    f"{application.submitted_at}.",
                    "issued_at",
                )
            if issued > now:
                raise DeskRefusal(
                    "FUTURE_EVENT",
                    f"issued_at {draft.issued_at} is later than the desk clock {self.config.current_time}.",
                    "issued_at",
                )
            if draft.permit_number == "":
                raise DeskRefusal(
                    "PERMIT_NUMBER_REQUIRED",
                    "An APPROVED or CONDITIONAL decision must carry a non-empty permit_number.",
                    "permit_number",
                )
            if valid_from < issued_local:
                raise DeskRefusal(
                    "INVALID_VALIDITY_WINDOW",
                    f"valid_from {draft.valid_from} must be on or after the issuance local date "
                    f"{issued_local.isoformat()}.",
                    "valid_from",
                )
            if valid_through < end:
                raise DeskRefusal(
                    "INVALID_VALIDITY_WINDOW",
                    f"valid_through {draft.valid_through} must not be earlier than the planned demolition end "
                    f"date {end.isoformat()}.",
                    "valid_through",
                )
            commencement = issued_local + timedelta(days=self._limit("PERMIT_COMMENCEMENT_DAYS"))
            if valid_through > commencement:
                raise DeskRefusal(
                    "INVALID_VALIDITY_WINDOW",
                    f"valid_through {draft.valid_through} exceeds {commencement.isoformat()}, "
                    f"{self._limit('PERMIT_COMMENCEMENT_DAYS')} calendar days after the issuance local date.",
                    "valid_through",
                )
            missing = [c for c in (CLEARANCE_CONDITION, COMPLETION_NOTICE_CONDITION) if c not in draft.conditions]
            if missing:
                raise DeskRefusal(
                    "MISSING_CONDITION",
                    "An APPROVED or CONDITIONAL decision at this site must carry the conditions: "
                    + "; ".join(f"'{m}'" for m in missing),
                    "conditions",
                )

        elif draft.status == "DENIED":
            if draft.permit_number != "":
                raise DeskRefusal(
                    "PERMIT_NUMBER_NOT_ALLOWED",
                    "A DENIED decision must carry an empty permit_number.",
                    "permit_number",
                )
            if not draft.conditions:
                raise DeskRefusal(
                    "MISSING_REASON",
                    "A DENIED decision must carry at least one denial reason in conditions.",
                    "conditions",
                )
            if issued < _as_instant(application.submitted_at, "submitted_at"):
                raise DeskRefusal(
                    "INVALID_TIMELINE",
                    f"issued_at must not be earlier than the cited application's submitted_at "
                    f"{application.submitted_at}.",
                    "issued_at",
                )
            if issued > now:
                raise DeskRefusal(
                    "FUTURE_EVENT",
                    f"issued_at {draft.issued_at} is later than the desk clock {self.config.current_time}.",
                    "issued_at",
                )
            if valid_from > valid_through:
                raise DeskRefusal(
                    "INVALID_VALIDITY_WINDOW",
                    f"valid_from {draft.valid_from} must not be later than valid_through {draft.valid_through}.",
                    "valid_from",
                )

        elif draft.status == "WITHDRAWN":
            if current_decision is None:
                raise DeskRefusal(
                    "UNKNOWN_DECISION",
                    f"Decision {draft.decision_id} has no exported version to withdraw.",
                    "decision_id",
                )
            if (
                draft.application_id != current_decision.application_id
                or draft.application_version != current_decision.application_version
            ):
                raise DeskRefusal(
                    "WITHDRAWAL_CITATION_MISMATCH",
                    f"A WITHDRAWN version must cite application {current_decision.application_id} version "
                    f"{current_decision.application_version}.",
                    "application_version",
                )
            if draft.permit_number != current_decision.permit_number:
                raise DeskRefusal(
                    "WITHDRAWAL_CITATION_MISMATCH",
                    f"A WITHDRAWN version must preserve permit_number "
                    f"{current_decision.permit_number!r}.",
                    "permit_number",
                )
            if issued < _as_instant(current_decision.issued_at, "issued_at"):
                raise DeskRefusal(
                    "INVALID_TIMELINE",
                    f"issued_at must not be earlier than the current decision's issued_at "
                    f"{current_decision.issued_at}.",
                    "issued_at",
                )
            if issued > now:
                raise DeskRefusal(
                    "FUTURE_EVENT",
                    f"issued_at {draft.issued_at} is later than the desk clock {self.config.current_time}.",
                    "issued_at",
                )
            if not draft.conditions:
                raise DeskRefusal(
                    "MISSING_REASON",
                    "A WITHDRAWN decision must carry at least one withdrawal reason in conditions.",
                    "conditions",
                )
            if valid_from > valid_through:
                raise DeskRefusal(
                    "INVALID_VALIDITY_WINDOW",
                    f"valid_from {draft.valid_from} must not be later than valid_through {draft.valid_through}.",
                    "valid_from",
                )

    @tool
    def export_demolition_permit_decision(self, draft_id: str) -> dict:
        """Validate a staged decision draft and emit the versioned demolition permit decision wire.

        This is the only tool that creates a permit decision version. Re-exporting a draft
        whose substantive fields equal the current version returns that version unchanged as
        an exact re-transmission. Otherwise the new version is current+1 with
        supersedes_version naming the prior version; a WITHDRAWN current version is terminal.
        APPROVED/CONDITIONAL require the current SUBMITTED application version, the site's
        abatement prerequisite satisfied, a recognized scope, a valid planned window, an
        un-abandoned application, a non-empty permit number, a validity window starting on or
        after the issuance local date, ending on or after the planned demolition end date and
        no more than 180 days after issuance, plus the two required conditions. DENIED
        requires an empty permit number and at least one reason. WITHDRAWN restates the
        current decision's citations and permit number. project_id and site_id are derived
        from the cited application.

        Args:
            draft_id: Draft ID from save_permit_decision_draft or list_permit_decision_drafts.

        Returns:
            The decision wire: decision_id, version, supersedes_version, status,
            application_id, application_version, project_id, site_id, permit_number,
            issued_at, valid_from, valid_through and conditions. Refusals use an error envelope.
        """
        try:
            draft_key = _as_str(draft_id, "draft_id", True)
            draft = self.config.decision_drafts.get(draft_key)
            if draft is None:
                raise DeskRefusal("UNKNOWN_DRAFT", f"No draft {draft_key}.", "draft_id")
            application = self.config.applications.get(
                _rec_key(draft.application_id, draft.application_version)
            )
            if application is None:
                raise DeskRefusal(
                    "UNKNOWN_APPLICATION",
                    f"No received application {draft.application_id} version {draft.application_version}.",
                    "application_id",
                )

            current = self._current_decision(draft.decision_id)
            project_id = application.project_id
            site_id = application.site_id

            self._validate_decision_payload(draft, application, current)

            if current is not None:
                same = _substance(
                    draft.status,
                    draft.application_id,
                    draft.application_version,
                    project_id,
                    site_id,
                    draft.permit_number,
                    draft.issued_at,
                    draft.valid_from,
                    draft.valid_through,
                    draft.conditions,
                ) == _substance(
                    current.status,
                    current.application_id,
                    current.application_version,
                    current.project_id,
                    current.site_id,
                    current.permit_number,
                    current.issued_at,
                    current.valid_from,
                    current.valid_through,
                    current.conditions,
                )
                if same:
                    return _decision_wire(current)
                if current.status == "WITHDRAWN":
                    raise DeskRefusal(
                        "TERMINAL_DECISION",
                        f"Decision {current.decision_id} version {current.version} is WITHDRAWN and terminal.",
                        "decision_id",
                    )
                new_version = current.version + 1
                supersedes: Optional[int] = current.version
            else:
                if draft.status == "WITHDRAWN":
                    raise DeskRefusal(
                        "INVALID_WITHDRAWAL",
                        f"Decision {draft.decision_id} has no exported version; a permit decision can only be "
                        "withdrawn once an earlier version was exported.",
                        "status",
                    )
                new_version = 1
                supersedes = None

            decision = DemolitionPermitDecision(
                decision_id=draft.decision_id,
                version=new_version,
                supersedes_version=supersedes,
                status=draft.status,
                application_id=draft.application_id,
                application_version=draft.application_version,
                project_id=project_id,
                site_id=site_id,
                permit_number=draft.permit_number,
                issued_at=draft.issued_at,
                valid_from=draft.valid_from,
                valid_through=draft.valid_through,
                conditions=list(draft.conditions),
            )
            updated = dict(self.config.permit_decisions)
            updated[_rec_key(decision.decision_id, decision.version)] = decision
            self.config.permit_decisions = updated
            return _decision_wire(decision)
        except DeskRefusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "INVALID_ARGUMENT", "message": _validation_message(exc)}}

    @tool
    def list_demolition_permit_decisions(
        self,
        decision_id: Optional[str] = None,
        application_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List produced permit decisions with every preserved version, currentness and application staleness.

        Read-only. Rows are ordered by decision ID then version and repeat every wire field,
        adding is_current (highest version of that decision_id) and application_stale (the
        cited application_version is no longer the current version of application_id).

        Args:
            decision_id: Optional decision ID filter; all versions are returned unless current_only.
            application_id: Optional cited application ID filter.
            current_only: When true, return only the highest version of each matching decision_id.

        Returns:
            {"decisions": [...]} with the thirteen wire keys plus is_current and
            application_stale; cite the exact decision_id and version on a completion notice.
        """
        try:
            dec_filter = _optional_str(decision_id, "decision_id")
            app_filter = _optional_str(application_id, "application_id")
            flag = False if current_only is None else _as_bool(current_only, "current_only")

            current: Dict[str, int] = {}
            for dec in self.config.permit_decisions.values():
                if dec.decision_id not in current or dec.version > current[dec.decision_id]:
                    current[dec.decision_id] = dec.version

            rows: List[dict] = []
            for key in sorted(
                self.config.permit_decisions,
                key=lambda k: (self.config.permit_decisions[k].decision_id, self.config.permit_decisions[k].version),
            ):
                dec = self.config.permit_decisions[key]
                if dec_filter is not None and dec.decision_id != dec_filter:
                    continue
                if app_filter is not None and dec.application_id != app_filter:
                    continue
                is_current = current[dec.decision_id] == dec.version
                if flag and not is_current:
                    continue
                current_app = self._current_application(dec.application_id)
                row = _decision_wire(dec)
                row["is_current"] = is_current
                row["application_stale"] = current_app is None or current_app.version != dec.application_version
                rows.append(row)
            return {"decisions": rows}
        except DeskRefusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ notices

    @tool
    def import_demolition_completion_notice(
        self,
        notice_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["SUBMITTED", "CORRECTED"],
        project_id: str,
        site_id: str,
        permit_decision_id: str,
        permit_decision_version: int,
        abatement_completion_id: str,
        abatement_completion_version: int,
        completed_at: InstantStr,
        debris_disposal_receipt_count: int,
        submitted_at: InstantStr,
    ) -> dict:
        """Receive a Hathaway Mills versioned demolition completion notice exactly as transmitted.

        Version 1 must carry status SUBMITTED and a null supersedes_version with no held
        version; a later version must be status CORRECTED, supersede the held current version
        and carry version = current + 1. The cited permit_decision_id/permit_decision_version
        must resolve to a decision version this desk holds, and project_id/site_id must equal
        that decision's values. completed_at must not be later than submitted_at, and
        submitted_at must not be later than the desk clock. The abatement completion citation
        is opaque Bayside evidence: it is stored verbatim and never verified. An exact
        duplicate import or a conflicting re-use of an identity is refused.

        Args:
            notice_id: Business notice ID from the producer wire, e.g. DCN-2026-0003.
            version: Integer version starting at 1.
            supersedes_version: Prior version replaced; null on version 1.
            status: SUBMITTED on version 1; CORRECTED on later versions.
            project_id: Project reference; must equal the cited decision's project_id.
            site_id: Site reference; must equal the cited decision's site_id.
            permit_decision_id: Cited held permit decision ID.
            permit_decision_version: Cited held permit decision version.
            abatement_completion_id: Opaque Bayside abatement completion ID stored verbatim.
            abatement_completion_version: Opaque Bayside abatement completion version stored verbatim.
            completed_at: ISO-8601 date-time with offset asserted by the applicant.
            debris_disposal_receipt_count: Integer count of debris disposal receipts, >= 0.
            submitted_at: ISO-8601 date-time with offset, not later than the desk clock.

        Returns:
            The stored notice with exactly the wire keys (notice_id, version,
            supersedes_version, status, project_id, site_id, permit_decision_id,
            permit_decision_version, abatement_completion_id, abatement_completion_version,
            completed_at, debris_disposal_receipt_count, submitted_at).
        """
        try:
            notice_key_id = _as_str(notice_id, "notice_id", True)
            ver = _as_int(version, "version", 1)
            sup = None if supersedes_version is None else _as_int(supersedes_version, "supersedes_version", 1)
            st = _as_enum(status, NOTICE_STATUSES, "status")
            proj = _as_str(project_id, "project_id", True)
            site_value = _as_str(site_id, "site_id", True)
            dec_id = _as_str(permit_decision_id, "permit_decision_id", True)
            dec_ver = _as_int(permit_decision_version, "permit_decision_version", 1)
            comp_id = _as_str(abatement_completion_id, "abatement_completion_id", True)
            comp_ver = _as_int(abatement_completion_version, "abatement_completion_version", 1)
            completed = _as_instant(completed_at, "completed_at")
            receipts = _as_int(debris_disposal_receipt_count, "debris_disposal_receipt_count", 0)
            submitted = _as_instant(submitted_at, "submitted_at")

            decision = self.config.permit_decisions.get(_rec_key(dec_id, dec_ver))
            if decision is None:
                raise DeskRefusal(
                    "UNKNOWN_DECISION",
                    f"Permit decision {dec_id} version {dec_ver} is not held by this desk.",
                    "permit_decision_version",
                )
            if proj != decision.project_id:
                raise DeskRefusal(
                    "CITATION_MISMATCH",
                    f"project_id {proj} does not match the cited decision's project_id {decision.project_id}.",
                    "project_id",
                )
            if site_value != decision.site_id:
                raise DeskRefusal(
                    "CITATION_MISMATCH",
                    f"site_id {site_value} does not match the cited decision's site_id {decision.site_id}.",
                    "site_id",
                )
            if completed > submitted:
                raise DeskRefusal(
                    "INVALID_TIMELINE",
                    f"completed_at {completed_at} must not be later than submitted_at {submitted_at}.",
                    "completed_at",
                )
            if submitted > _now(self.config):
                raise DeskRefusal(
                    "FUTURE_EVENT",
                    f"submitted_at {submitted_at} is later than the desk clock {self.config.current_time}.",
                    "submitted_at",
                )

            candidate = DemolitionCompletionNotice(
                notice_id=notice_key_id,
                version=ver,
                supersedes_version=sup,
                status=st,
                project_id=proj,
                site_id=site_value,
                permit_decision_id=dec_id,
                permit_decision_version=dec_ver,
                abatement_completion_id=comp_id,
                abatement_completion_version=comp_ver,
                completed_at=completed_at,
                debris_disposal_receipt_count=receipts,
                submitted_at=submitted_at,
            )

            key = _rec_key(notice_key_id, ver)
            held = self.config.completion_notices.get(key)
            if held is not None:
                if _notice_wire(held) == _notice_wire(candidate):
                    raise DeskRefusal(
                        "DUPLICATE_IMPORT",
                        f"Completion notice {notice_key_id} version {ver} has already been imported with "
                        "identical values.",
                        "notice_id",
                    )
                raise DeskRefusal(
                    "CONFLICTING_VERSION",
                    f"Completion notice {notice_key_id} version {ver} is already held with different values; "
                    "a correction must be a new version with supersedes_version.",
                    "version",
                )

            current = self._current_notice(notice_key_id)
            if ver == 1:
                if sup is not None:
                    raise DeskRefusal(
                        "INVALID_VERSION_CHAIN",
                        f"Completion notice {notice_key_id} version 1 must carry supersedes_version null.",
                        "supersedes_version",
                    )
                if st != "SUBMITTED":
                    raise DeskRefusal(
                        "INVALID_VERSION_CHAIN",
                        f"Completion notice {notice_key_id} version 1 must carry status SUBMITTED.",
                        "status",
                    )
                if current is not None:
                    raise DeskRefusal(
                        "INVALID_VERSION_CHAIN",
                        f"Completion notice {notice_key_id} already holds version {current.version}; version 1 "
                        "can only be imported once.",
                        "version",
                    )
            else:
                if st != "CORRECTED":
                    raise DeskRefusal(
                        "INVALID_VERSION_CHAIN",
                        f"Completion notice {notice_key_id} version {ver} must carry status CORRECTED.",
                        "status",
                    )
                if current is None:
                    raise DeskRefusal(
                        "INVALID_VERSION_CHAIN",
                        f"Completion notice {notice_key_id} version {ver} cannot be received because no earlier "
                        "version is held; import version 1 first.",
                        "version",
                    )
                if current.version != ver - 1:
                    raise DeskRefusal(
                        "INVALID_VERSION_CHAIN",
                        f"Completion notice {notice_key_id} version {ver} must supersede the held current "
                        f"version {current.version}.",
                        "version",
                    )
                if sup != current.version:
                    raise DeskRefusal(
                        "INVALID_VERSION_CHAIN",
                        f"supersedes_version must equal {current.version} for completion notice "
                        f"{notice_key_id} version {ver}.",
                        "supersedes_version",
                    )

            updated = dict(self.config.completion_notices)
            updated[key] = candidate
            self.config.completion_notices = updated
            return _notice_wire(candidate)
        except DeskRefusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "INVALID_ARGUMENT", "message": _validation_message(exc)}}

    @tool
    def list_demolition_completion_notices(
        self,
        notice_id: Optional[str] = None,
        project_id: Optional[str] = None,
        site_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List received completion notices with every preserved version, currentness and citation staleness.

        Read-only. Rows are ordered by notice ID then version and repeat every wire field,
        adding is_current (highest version of that notice_id), citation_stale (the cited
        permit_decision_version is no longer the current version of permit_decision_id) and
        cited_decision_status taken from the held decision version.

        Args:
            notice_id: Optional notice ID filter; all versions are returned unless current_only.
            project_id: Optional project ID filter.
            site_id: Optional site ID filter.
            current_only: When true, return only the highest version of each matching notice_id.

        Returns:
            {"notices": [...]} with the thirteen wire keys plus is_current, citation_stale and
            cited_decision_status; cite notice_id and version in preflight_demolition_inspection.
        """
        try:
            notice_filter = _optional_str(notice_id, "notice_id")
            proj_filter = _optional_str(project_id, "project_id")
            site_filter = _optional_str(site_id, "site_id")
            flag = False if current_only is None else _as_bool(current_only, "current_only")

            current: Dict[str, int] = {}
            for notice in self.config.completion_notices.values():
                if notice.notice_id not in current or notice.version > current[notice.notice_id]:
                    current[notice.notice_id] = notice.version

            rows: List[dict] = []
            for key in sorted(
                self.config.completion_notices,
                key=lambda k: (
                    self.config.completion_notices[k].notice_id,
                    self.config.completion_notices[k].version,
                ),
            ):
                notice = self.config.completion_notices[key]
                if notice_filter is not None and notice.notice_id != notice_filter:
                    continue
                if proj_filter is not None and notice.project_id != proj_filter:
                    continue
                if site_filter is not None and notice.site_id != site_filter:
                    continue
                is_current = current[notice.notice_id] == notice.version
                if flag and not is_current:
                    continue
                cited = self._current_decision(notice.permit_decision_id)
                row = _notice_wire(notice)
                row["is_current"] = is_current
                row["citation_stale"] = cited is None or cited.version != notice.permit_decision_version
                cited_version = self.config.permit_decisions.get(
                    _rec_key(notice.permit_decision_id, notice.permit_decision_version)
                )
                row["cited_decision_status"] = cited_version.status if cited_version is not None else None
                rows.append(row)
            return {"notices": rows}
        except DeskRefusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ inspections

    @tool
    def preflight_demolition_inspection(
        self,
        notice_id: str,
        notice_version: int,
        proposed_status: Literal["PASS", "FAIL"],
        inspected_at: InstantStr,
        findings: List[str],
        certificate_number: str,
    ) -> dict:
        """Read-only preview of a proposed inspection result against the notice, decision and closeout deadline.

        Checks notice and cited-decision currentness, that the cited decision is APPROVED or
        CONDITIONAL and effective at both completed_at and inspected_at, that completion
        preceded inspection and the notice was submitted before inspection, the fifth
        business-day completion-notice deadline counted from completed_at's America/New_York
        date (skipping weekends and the simulator's Massachusetts 2026 holidays), and
        status/findings consistency. Effectiveness is judged on the closeout window: a
        superseding authorizing version that leaves the cited site and authorized scope
        unchanged inherits its predecessor's effective validity start, so work completed
        under the predecessor stays closeable; effective_decision_version and
        effective_valid_from report the window actually applied. PASS is exportable only when
        every requirement holds; FAIL may record stale, expired or late closeouts and reports
        them as warnings.

        Args:
            notice_id: Completion notice ID from list_demolition_completion_notices.
            notice_version: Exact completion notice version to inspect.
            proposed_status: PASS or FAIL; WITHDRAWN is handled by export_demolition_inspection_result.
            inspected_at: Proposed inspection instant as ISO-8601 date-time with offset.
            findings: Proposed findings array; empty for PASS, non-empty for FAIL.
            certificate_number: Proposed certificate number; non-empty for PASS, empty for FAIL.

        Returns:
            notice and cited-decision currentness and status, decision_authorized, inspection_date,
            effective_decision_version, effective_valid_from, within_decision_validity, both
            timing flags, completion_notice_deadline_date, notice_within_deadline,
            status_consistent, exportable, blocking_items, warnings and evaluated_at. No state
            changes.
        """
        try:
            notice_key_id = _as_str(notice_id, "notice_id", True)
            ver = _as_int(notice_version, "notice_version", 1)
            st = _as_enum(proposed_status, ("PASS", "FAIL"), "proposed_status")
            _as_instant(inspected_at, "inspected_at")
            finding_list = _as_str_list(findings, "findings")
            cert = _as_str(certificate_number, "certificate_number", False)

            notice = self.config.completion_notices.get(_rec_key(notice_key_id, ver))
            if notice is None:
                raise DeskRefusal(
                    "UNKNOWN_NOTICE",
                    f"No received completion notice {notice_key_id} version {ver}.",
                    "notice_version",
                )
            decision = self.config.permit_decisions.get(
                _rec_key(notice.permit_decision_id, notice.permit_decision_version)
            )
            facts = self._inspection_facts(notice, decision, st, inspected_at, finding_list, cert)

            blocking: List[str] = []
            warnings: List[str] = []
            stale_messages = []
            if not facts["notice_is_current"]:
                stale_messages.append(
                    f"Cited completion notice version {notice.version} is superseded by a corrected version."
                )
            if not facts["cited_decision_is_current"]:
                stale_messages.append(
                    f"Cited permit decision version {notice.permit_decision_version} is not the current version."
                )
            elif not facts["decision_authorized"]:
                stale_messages.append(
                    f"Cited permit decision status is {facts['cited_decision_status']}, which does not authorize "
                    "demolition."
                )
            if not facts["within_decision_validity"]:
                stale_messages.append(
                    "Completed_at and inspected_at are not both inside the cited decision's valid_from.."
                    "valid_through window."
                )
            if not facts["notice_within_deadline"]:
                stale_messages.append(
                    "Completion notice was submitted after the fifth business day following completed_at "
                    f"({facts['completion_notice_deadline_date'].isoformat()})."
                )

            if st == "PASS":
                checks = [
                    (
                        facts["notice_is_current"],
                        f"Cited completion notice version {notice.version} is not the current version.",
                    ),
                    (
                        facts["cited_decision_is_current"],
                        f"Cited permit decision version {notice.permit_decision_version} is not the current version.",
                    ),
                    (
                        facts["decision_authorized"],
                        f"Cited permit decision status is {facts['cited_decision_status']}; PASS requires a "
                        "current APPROVED or CONDITIONAL decision.",
                    ),
                    (
                        facts["within_decision_validity"],
                        "Completed_at and inspected_at must both fall inside the cited decision's validity window.",
                    ),
                    (
                        facts["completed_after_issue"],
                        "completed_at must not be earlier than the cited decision's issued_at.",
                    ),
                    (
                        facts["completed_before_inspection"],
                        "completed_at must not be later than inspected_at.",
                    ),
                    (
                        facts["notice_submitted_before_inspection"],
                        "The completion notice must be submitted no later than inspected_at.",
                    ),
                    (
                        facts["notice_within_deadline"],
                        "The completion notice must be submitted by the fifth business day after completed_at "
                        f"({facts['completion_notice_deadline_date'].isoformat()}).",
                    ),
                    (
                        facts["status_consistent"],
                        "PASS requires an empty findings array and a non-empty certificate_number.",
                    ),
                    (
                        facts["inspected_not_future"],
                        f"inspected_at must not be later than the desk clock {self.config.current_time}.",
                    ),
                ]
                for ok, message in checks:
                    if not ok:
                        blocking.append(message)
                exportable = not blocking
            else:
                checks = [
                    (facts["completed_before_inspection"], "completed_at must not be later than inspected_at."),
                    (
                        facts["notice_submitted_before_inspection"],
                        "The completion notice must be submitted no later than inspected_at.",
                    ),
                    (
                        facts["status_consistent"],
                        "FAIL requires a non-empty findings array and an empty certificate_number.",
                    ),
                    (
                        facts["inspected_not_future"],
                        f"inspected_at must not be later than the desk clock {self.config.current_time}.",
                    ),
                ]
                for ok, message in checks:
                    if not ok:
                        blocking.append(message)
                warnings.extend(stale_messages)
                exportable = not blocking

            return {
                "notice_id": notice.notice_id,
                "notice_version": notice.version,
                "notice_is_current": facts["notice_is_current"],
                "cited_decision_id": notice.permit_decision_id,
                "cited_decision_version": notice.permit_decision_version,
                "cited_decision_is_current": facts["cited_decision_is_current"],
                "cited_decision_status": facts["cited_decision_status"],
                "decision_authorized": facts["decision_authorized"],
                "inspection_date": facts["inspection_date"].isoformat(),
                "effective_decision_version": facts["effective_decision_version"],
                "effective_valid_from": facts["effective_valid_from"],
                "within_decision_validity": facts["within_decision_validity"],
                "completed_before_inspection": facts["completed_before_inspection"],
                "notice_submitted_before_inspection": facts["notice_submitted_before_inspection"],
                "completion_notice_deadline_date": facts["completion_notice_deadline_date"].isoformat(),
                "notice_within_deadline": facts["notice_within_deadline"],
                "status_consistent": facts["status_consistent"],
                "exportable": exportable,
                "blocking_items": blocking,
                "warnings": warnings,
                "evaluated_at": self.config.current_time,
            }
        except DeskRefusal as exc:
            return exc.envelope()

    @tool
    def export_demolition_inspection_result(
        self,
        status: Literal["PASS", "FAIL", "WITHDRAWN"],
        inspected_at: InstantStr,
        findings: List[str],
        certificate_number: str,
        inspection_id: Optional[str] = None,
        notice_id: Optional[str] = None,
        notice_version: Optional[int] = None,
    ) -> dict:
        """Create or withdraw a versioned final inspection result for a completion notice.

        Omit inspection_id to create a new result: status must be PASS or FAIL and
        notice_id/notice_version must resolve to a held notice version; a new INS-2026-NNNN
        inspection ID, version 1 and a null supersedes_version are allocated, and the permit
        decision citation and site_id are derived from the notice. PASS requires the current
        notice, a current APPROVED or CONDITIONAL decision effective at both completed_at and
        inspected_at (a superseding authorizing version that leaves the cited site and
        authorized scope unchanged inherits its predecessor's effective validity start, so a
        correction made after physical completion still closes out the completed work),
        completed_at at or after that effective authorization and no later than
        inspected_at, notice submission no later than inspected_at and within the fifth
        business day after completed_at, empty findings, a non-empty certificate number and
        inspected_at not later than the desk clock. FAIL only requires the timeline, findings
        and certificate consistency, and may record a stale, expired or late closeout.
        Supplying inspection_id withdraws the current non-withdrawn version: status must be
        WITHDRAWN, citations must match, inspected_at must equal the prior instant, findings
        must be non-empty and certificate_number empty; that version is terminal.

        Args:
            status: PASS or FAIL for a new result; WITHDRAWN only for an existing current result.
            inspected_at: Inspection instant as ISO-8601 date-time with offset.
            findings: Empty for PASS; non-empty for FAIL and WITHDRAWN.
            certificate_number: Non-empty for PASS; empty for FAIL and WITHDRAWN.
            inspection_id: Optional existing current inspection ID to withdraw.
            notice_id: Completion notice ID; required for a new result, must match the prior citation when withdrawing.
            notice_version: Exact completion notice version; required for a new result, must match when withdrawing.

        Returns:
            The inspection-result wire: inspection_id, version, supersedes_version, status,
            notice_id, notice_version, permit_decision_id, permit_decision_version,
            inspected_at, findings, certificate_number and site_id.
        """
        try:
            st = _as_enum(status, INSPECTION_STATUSES, "status")
            inspected_dt = _as_instant(inspected_at, "inspected_at")
            finding_list = _as_str_list(findings, "findings")
            cert = _as_str(certificate_number, "certificate_number", False)
            notice_filter = _optional_str(notice_id, "notice_id")
            notice_ver = None if notice_version is None else _as_int(notice_version, "notice_version", 1)

            if inspection_id is None:
                if st not in ("PASS", "FAIL"):
                    raise DeskRefusal(
                        "INVALID_STATUS",
                        "A new inspection result must be PASS or FAIL; WITHDRAWN retires an existing result.",
                        "status",
                    )
                if notice_filter is None or notice_ver is None:
                    raise DeskRefusal(
                        "MISSING_ARGUMENT",
                        "notice_id and notice_version are required when creating a new inspection result.",
                        "notice_id",
                    )
                notice = self.config.completion_notices.get(_rec_key(notice_filter, notice_ver))
                if notice is None:
                    raise DeskRefusal(
                        "UNKNOWN_NOTICE",
                        f"No received completion notice {notice_filter} version {notice_ver}.",
                        "notice_version",
                    )
                decision = self.config.permit_decisions.get(
                    _rec_key(notice.permit_decision_id, notice.permit_decision_version)
                )
                facts = self._inspection_facts(notice, decision, st, inspected_at, finding_list, cert)

                if st == "PASS":
                    problems: List[str] = []
                    if not facts["notice_is_current"]:
                        problems.append(
                            f"cited completion notice version {notice.version} is superseded"
                        )
                    if not facts["cited_decision_is_current"]:
                        problems.append(
                            f"cited permit decision version {notice.permit_decision_version} is not current"
                        )
                    if not facts["decision_authorized"]:
                        problems.append(
                            f"cited decision status is {facts['cited_decision_status']}, not a current "
                            "APPROVED or CONDITIONAL decision"
                        )
                    if not facts["within_decision_validity"]:
                        problems.append(
                            "completed_at and inspected_at are not both inside the decision validity window"
                        )
                    if not facts["completed_after_issue"]:
                        problems.append("completed_at is earlier than the decision issued_at")
                    if not facts["completed_before_inspection"]:
                        problems.append("completed_at is later than inspected_at")
                    if not facts["notice_submitted_before_inspection"]:
                        problems.append("the notice was submitted after inspected_at")
                    if not facts["notice_within_deadline"]:
                        problems.append(
                            "the notice missed the fifth business day deadline "
                            f"{facts['completion_notice_deadline_date'].isoformat()}"
                        )
                    if not facts["status_consistent"]:
                        problems.append(
                            "PASS requires empty findings and a non-empty certificate_number"
                        )
                    if not facts["inspected_not_future"]:
                        problems.append(
                            f"inspected_at is later than the desk clock {self.config.current_time}"
                        )
                    if problems:
                        raise DeskRefusal(
                            "INSPECTION_NOT_PASSABLE",
                            "The completion notice cannot be closed with PASS: " + "; ".join(problems) + ".",
                            "status",
                        )
                else:
                    problems = []
                    if not facts["completed_before_inspection"]:
                        problems.append("completed_at is later than inspected_at")
                    if not facts["notice_submitted_before_inspection"]:
                        problems.append("the notice was submitted after inspected_at")
                    if not facts["status_consistent"]:
                        problems.append("FAIL requires a non-empty findings array and an empty certificate_number")
                    if not facts["inspected_not_future"]:
                        problems.append(f"inspected_at is later than the desk clock {self.config.current_time}")
                    if problems:
                        raise DeskRefusal(
                            "INSPECTION_NOT_RECORDABLE",
                            "The inspection result cannot be recorded: " + "; ".join(problems) + ".",
                            "status",
                        )

                new_id = self._allocate_inspection_id()
                result = DemolitionInspectionResult(
                    inspection_id=new_id,
                    version=1,
                    supersedes_version=None,
                    status=st,
                    notice_id=notice.notice_id,
                    notice_version=notice.version,
                    permit_decision_id=notice.permit_decision_id,
                    permit_decision_version=notice.permit_decision_version,
                    inspected_at=inspected_at,
                    findings=finding_list,
                    certificate_number=cert,
                    site_id=notice.site_id,
                )
                updated = dict(self.config.inspection_results)
                updated[_rec_key(result.inspection_id, result.version)] = result
                self.config.inspection_results = updated
                return _inspection_wire(result)

            existing_id = _as_str(inspection_id, "inspection_id", True)
            current = self._current_inspection(existing_id)
            if current is None:
                raise DeskRefusal(
                    "UNKNOWN_INSPECTION", f"No inspection result {existing_id}.", "inspection_id"
                )
            if st != "WITHDRAWN":
                raise DeskRefusal(
                    "INVALID_STATUS",
                    f"Inspection {existing_id} already exists; pass status WITHDRAWN to retire its current "
                    "version, or omit inspection_id to start a new inspection.",
                    "status",
                )
            if current.status == "WITHDRAWN":
                raise DeskRefusal(
                    "TERMINAL_INSPECTION",
                    f"Inspection {existing_id} version {current.version} is WITHDRAWN and terminal; start a new "
                    "inspection with a new inspection_id.",
                    "inspection_id",
                )
            if notice_filter is not None and notice_filter != current.notice_id:
                raise DeskRefusal(
                    "CITATION_MISMATCH",
                    f"Inspection {existing_id} cites notice {current.notice_id}, not {notice_filter}.",
                    "notice_id",
                )
            if notice_ver is not None and notice_ver != current.notice_version:
                raise DeskRefusal(
                    "CITATION_MISMATCH",
                    f"Inspection {existing_id} cites notice version {current.notice_version}, not {notice_ver}.",
                    "notice_version",
                )
            if inspected_dt != _as_instant(current.inspected_at, "inspected_at"):
                raise DeskRefusal(
                    "INVALID_TIMELINE",
                    f"inspected_at must equal the prior inspection instant {current.inspected_at}.",
                    "inspected_at",
                )
            if not finding_list:
                raise DeskRefusal(
                    "MISSING_REASON",
                    "A WITHDRAWN inspection result must carry at least one withdrawal reason in findings.",
                    "findings",
                )
            if cert != "":
                raise DeskRefusal(
                    "INVALID_ARGUMENT",
                    "A WITHDRAWN inspection result must carry an empty certificate_number.",
                    "certificate_number",
                )

            result = DemolitionInspectionResult(
                inspection_id=current.inspection_id,
                version=current.version + 1,
                supersedes_version=current.version,
                status="WITHDRAWN",
                notice_id=current.notice_id,
                notice_version=current.notice_version,
                permit_decision_id=current.permit_decision_id,
                permit_decision_version=current.permit_decision_version,
                inspected_at=current.inspected_at,
                findings=finding_list,
                certificate_number="",
                site_id=current.site_id,
            )
            updated = dict(self.config.inspection_results)
            updated[_rec_key(result.inspection_id, result.version)] = result
            self.config.inspection_results = updated
            return _inspection_wire(result)
        except DeskRefusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "INVALID_ARGUMENT", "message": _validation_message(exc)}}

    @tool
    def list_demolition_inspection_results(
        self,
        inspection_id: Optional[str] = None,
        notice_id: Optional[str] = None,
        permit_decision_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List produced inspection results with every preserved version, currentness and staleness.

        Read-only. Rows are ordered by inspection ID then version and repeat every wire
        field, adding is_current (highest version of that inspection_id), notice_stale (the
        cited notice_version is no longer the current version of notice_id) and
        decision_stale (the cited permit_decision_version is no longer current).

        Args:
            inspection_id: Optional inspection ID filter; all versions are returned unless current_only.
            notice_id: Optional cited completion notice ID filter.
            permit_decision_id: Optional cited permit decision ID filter.
            current_only: When true, return only the highest version of each matching inspection_id.

        Returns:
            {"inspection_results": [...]} with the twelve wire keys plus is_current,
            notice_stale and decision_stale.
        """
        try:
            ins_filter = _optional_str(inspection_id, "inspection_id")
            notice_filter = _optional_str(notice_id, "notice_id")
            dec_filter = _optional_str(permit_decision_id, "permit_decision_id")
            flag = False if current_only is None else _as_bool(current_only, "current_only")

            current: Dict[str, int] = {}
            for result in self.config.inspection_results.values():
                if result.inspection_id not in current or result.version > current[result.inspection_id]:
                    current[result.inspection_id] = result.version

            rows: List[dict] = []
            for key in sorted(
                self.config.inspection_results,
                key=lambda k: (
                    self.config.inspection_results[k].inspection_id,
                    self.config.inspection_results[k].version,
                ),
            ):
                result = self.config.inspection_results[key]
                if ins_filter is not None and result.inspection_id != ins_filter:
                    continue
                if notice_filter is not None and result.notice_id != notice_filter:
                    continue
                if dec_filter is not None and result.permit_decision_id != dec_filter:
                    continue
                is_current = current[result.inspection_id] == result.version
                if flag and not is_current:
                    continue
                current_notice = self._current_notice(result.notice_id)
                current_decision = self._current_decision(result.permit_decision_id)
                row = _inspection_wire(result)
                row["is_current"] = is_current
                row["notice_stale"] = current_notice is None or current_notice.version != result.notice_version
                row["decision_stale"] = (
                    current_decision is None or current_decision.version != result.permit_decision_version
                )
                rows.append(row)
            return {"inspection_results": rows}
        except DeskRefusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ references

    @tool
    def list_reference_records(
        self,
        reference_type: Literal["project", "site", "party", "permit_scope", "review_limit"],
        record_id: Optional[str] = None,
    ) -> dict:
        """Read the desk's static project, site, party, permit-scope and review-limit references.

        Read-only. These rows drive the import, preflight and export checks; unknown
        record_id values return an empty records array rather than an error.

        Args:
            reference_type: project, site, party, permit_scope or review_limit.
            record_id: Optional row identifier: project_id, site_id, party_id, scope or review-limit code.

        Returns:
            {"reference_type": ..., "records": [...]} where each row is type specific:
            project (project_id, name, municipality, county, state), site (site_id, project_id,
            address, demolition_permit_type, abatement_prerequisite_required), party (party_id,
            name, party_role), permit_scope (scope, recognized) or review_limit (code, value, unit).
        """
        try:
            ref_type = _as_enum(
                reference_type,
                ("project", "site", "party", "permit_scope", "review_limit"),
                "reference_type",
            )
            if ref_type not in ("project", "site", "party", "permit_scope", "review_limit"):
                raise DeskRefusal(
                    "UNKNOWN_REFERENCE_TYPE",
                    "reference_type must be project, site, party, permit_scope or review_limit.",
                    "reference_type",
                )
            key = _optional_str(record_id, "record_id")
            rows: List[dict] = []
            if ref_type == "project":
                for project_key in sorted(self.config.projects):
                    row = self.config.projects[project_key]
                    if key is not None and row.project_id != key:
                        continue
                    rows.append(
                        {
                            "project_id": row.project_id,
                            "name": row.name,
                            "municipality": row.municipality,
                            "county": row.county,
                            "state": row.state,
                        }
                    )
            elif ref_type == "site":
                for site_key in sorted(self.config.sites):
                    row = self.config.sites[site_key]
                    if key is not None and row.site_id != key:
                        continue
                    rows.append(
                        {
                            "site_id": row.site_id,
                            "project_id": row.project_id,
                            "address": row.address,
                            "demolition_permit_type": row.demolition_permit_type,
                            "abatement_prerequisite_required": row.abatement_prerequisite_required,
                        }
                    )
            elif ref_type == "party":
                for party_key in sorted(self.config.parties):
                    row = self.config.parties[party_key]
                    if key is not None and row.party_id != key:
                        continue
                    rows.append(
                        {"party_id": row.party_id, "name": row.name, "party_role": row.party_role}
                    )
            elif ref_type == "permit_scope":
                for scope_key in sorted(self.config.permit_scopes):
                    row = self.config.permit_scopes[scope_key]
                    if key is not None and row.scope != key:
                        continue
                    rows.append({"scope": row.scope, "recognized": row.recognized})
            else:
                for limit_key in sorted(self.config.review_limits):
                    row = self.config.review_limits[limit_key]
                    if key is not None and row.code != key:
                        continue
                    rows.append({"code": row.code, "value": row.value, "unit": row.unit})
            return {"reference_type": ref_type, "records": rows}
        except DeskRefusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    Project,
    Site,
    Party,
    PermitScope,
    ReviewLimit,
    DemolitionPermitApplication,
    PermitDecisionDraft,
    DemolitionPermitDecision,
    DemolitionCompletionNotice,
    DemolitionInspectionResult,
    FallRiverPermitsState,
]

TOOL_CLASS = FallRiverPermits
