"""Glacier Design Studio — the project architect's millwork submittal desk.

CedarWorks network member for the Glacier Ridge Lodge Public Spaces Renovation
(OPP-2026-0017) in Montana's Flathead Valley.  The signed-in operator is the project
architect at Glacier Design Studio (GDS-014): it issues versioned millwork
specification packages, receives CedarWorks Millwork's versioned submittal packages
verbatim, and issues versioned shop-drawing / finish-sample reviews.
"""

import copy
import json
import re
from datetime import date, datetime, timedelta, tzinfo
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is present on modern interpreters
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


ARCHITECT_FIRM_ID = "GDS-014"
OPENING_TIME = "2026-04-06T15:00:00+00:00"
OPENING_OPPORTUNITY = "OPP-2026-0017"
OPENING_PROJECT_NAME = "Glacier Ridge Lodge Public Spaces Renovation"
OPENING_SCHEDULE = "FS-2026-03"
OPENING_FINISH_CODE = "CW-WHITE-OAK-03"

PACKAGE_STATUSES = ("ISSUED", "WITHDRAWN")
SUBMITTAL_STATUSES = ("SUBMITTED", "WITHDRAWN")
SUBMITTAL_TYPES = (
    "SHOP_DRAWINGS_AND_FINISH_SAMPLES",
    "SHOP_DRAWINGS_ONLY",
    "FINISH_SAMPLES_ONLY",
)
REVIEW_STATUSES = ("ISSUED", "VOID")
DECISIONS = ("APPROVED", "APPROVED_AS_NOTED", "REVISE_AND_RESUBMIT", "REJECTED")
APPROVING_DECISIONS = ("APPROVED", "APPROVED_AS_NOTED")
SAMPLE_BEARING_TYPES = ("SHOP_DRAWINGS_AND_FINISH_SAMPLES", "FINISH_SAMPLES_ONLY")


# ---------------------------------------------------------------------------
# Time helpers (America/Denver calendar dates, timezone-aware instants)
# ---------------------------------------------------------------------------


class _MountainTime(tzinfo):
    """US Mountain Time with post-2007 DST rules; fallback when tzdata is unavailable."""

    def _is_dst(self, naive: datetime) -> bool:
        year = naive.year
        march = date(year, 3, 8)
        while march.weekday() != 6:
            march += timedelta(days=1)
        november = date(year, 11, 1)
        while november.weekday() != 6:
            november += timedelta(days=1)
        start = datetime(march.year, march.month, march.day, 2)
        end = datetime(november.year, november.month, november.day, 2)
        return start <= naive < end

    def utcoffset(self, dt: Optional[datetime]) -> timedelta:
        if dt is None:
            return timedelta(hours=-7)
        return timedelta(hours=-6) if self._is_dst(dt.replace(tzinfo=None)) else timedelta(hours=-7)

    def dst(self, dt: Optional[datetime]) -> timedelta:
        if dt is None:
            return timedelta(0)
        return timedelta(hours=1) if self._is_dst(dt.replace(tzinfo=None)) else timedelta(0)

    def tzname(self, dt: Optional[datetime]) -> str:
        if dt is None:
            return "MST"
        return "MDT" if self._is_dst(dt.replace(tzinfo=None)) else "MST"


_DENVER_CACHE: Optional[tzinfo] = None


def _denver() -> tzinfo:
    """Return the America/Denver timezone, falling back to fixed US DST rules."""
    global _DENVER_CACHE
    if _DENVER_CACHE is None:
        zone = None
        if ZoneInfo is not None:
            try:
                zone = ZoneInfo("America/Denver")
            except Exception:  # pragma: no cover - missing tzdata
                zone = None
        _DENVER_CACHE = zone if zone is not None else _MountainTime()
    return _DENVER_CACHE


_CALENDAR_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_calendar_date(value) -> Optional[date]:
    """Parse a strict YYYY-MM-DD America/Denver calendar date; None when malformed."""
    if not isinstance(value, str) or not _CALENDAR_DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _parse_instant(value) -> Optional[datetime]:
    """Parse a timezone-aware ISO 8601 instant; None when malformed or naive."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    candidate = text[:-1] + "+00:00" if text[-1] in ("Z", "z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _denver_date_of(instant: datetime) -> date:
    return instant.astimezone(_denver()).date()


def _current_denver_date(current_time: str) -> Optional[date]:
    instant = _parse_instant(current_time)
    if instant is None:
        return None
    return _denver_date_of(instant)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _error(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _invalid_filter(message: str, field: str) -> dict:
    return _error("INVALID_FILTER", message, field)


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class ProjectContext(BaseModel):
    """Shared project reference for the Glacier Ridge Lodge opportunity (read-only)."""

    opportunity_id: str = Field(
        default="",
        description="Shared opportunity identifier; OPP-2026-0017 at opening.",
    )
    account_id: str = Field(default="", description="Shared account identifier; CW-0142 at opening.")
    account_name: str = Field(default="", description="Account display name; Glacier Ridge Lodge at opening.")
    project_name: str = Field(default="", description="Project display name.")
    site_address: str = Field(
        default="",
        description="Project site; 2450 Big Mountain Road, Whitefish, MT 59937 at opening.",
    )
    architect_firm_id: str = Field(
        default=ARCHITECT_FIRM_ID,
        description="Architect firm party ID that owns this practice; GDS-014.",
    )


class FinishSchedule(BaseModel):
    """Architect-owned finish schedule binding the millwork scope to finish designations."""

    finish_schedule_ref: str = Field(default="", description="Finish schedule identifier; FS-2026-03 at opening.")
    opportunity_id: str = Field(default="", description="Opportunity the schedule belongs to.")
    project_name: str = Field(default="", description="Project display name.")
    issue_date: str = Field(
        default="",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/Denver calendar date the schedule was issued (YYYY-MM-DD).",
    )
    scope_description: str = Field(default="", description="Description of the scope covered by the schedule.")
    assigned_finish_codes: List[str] = Field(
        default_factory=list,
        description="Finish codes assigned by the schedule; contains CW-WHITE-OAK-03 at opening.",
    )


class FinishCode(BaseModel):
    """Architect-owned finish designation; the only valid source for an approved finish code."""

    finish_code: str = Field(default="", description="Finish designation identifier; CW-WHITE-OAK-03 at opening.")
    finish_schedule_ref: str = Field(default="", description="Finish schedule that contains this designation.")
    description: str = Field(default="", description="Human-readable finish designation.")
    grade: str = Field(default="", description="Woodwork grade component of the finish designation.")
    color: str = Field(default="", description="Designated color or toner component.")
    sheen: str = Field(default="", description="Sheen or gloss class component.")
    surface_effect: str = Field(default="", description="Surface-effect component of the finish designation.")
    awi_system: str = Field(default="", description="AWI finishing system number and name component.")
    owner_firm_id: str = Field(default=ARCHITECT_FIRM_ID, description="Architect firm that owns this designation; GDS-014.")


class SpecificationPackage(BaseModel):
    """Architect-owned outbound record of the millwork scope issued for bid."""

    record_key: str = Field(default="", description="Local storage key: '<package_id>#<version>'.")
    package_id: str = Field(default="", description="Business identifier; a higher version is a correction or withdrawal.")
    version: int = Field(default=1, ge=1, description="Positive integer; currentness is the highest version.")
    predecessor_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Null for version 1, otherwise the immediately prior version of the same package_id.",
    )
    status: Literal["ISSUED", "WITHDRAWN"] = Field(
        default="ISSUED", description="ISSUED or WITHDRAWN; WITHDRAWN is terminal when it is the highest version."
    )
    opportunity_id: str = Field(default="", description="Shared opportunity ID; must exist in the project reference.")
    architect_firm_id: str = Field(default=ARCHITECT_FIRM_ID, description="Always GDS-014 for this architect.")
    project_name: str = Field(default="", description="Verbatim project name; must match the project reference.")
    issue_date: str = Field(
        default="",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/Denver calendar issue date (YYYY-MM-DD).",
    )
    bid_due_date: str = Field(
        default="",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/Denver calendar bid due date (YYYY-MM-DD).",
    )
    product_scope: str = Field(default="", description="Free-text millwork scope.")
    finish_schedule_ref: str = Field(default="", description="Finish schedule reference for the same opportunity.")
    sample_required: bool = Field(
        default=False, description="Whether bidders must include physical finish samples with their submittal."
    )


class SubmittalPackage(BaseModel):
    """Manufacturer-owned submittal package version received by the architect, preserved verbatim."""

    record_key: str = Field(default="", description="Local storage key: '<submittal_id>#<version>'.")
    submittal_id: str = Field(default="", description="Manufacturer business identifier for the submittal item.")
    version: int = Field(default=1, ge=1, description="Positive integer; currentness is the highest version.")
    predecessor_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Null for version 1, otherwise the immediately prior version of the same submittal_id.",
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        default="SUBMITTED", description="SUBMITTED or WITHDRAWN; a highest WITHDRAWN version is terminal."
    )
    order_id: str = Field(default="", description="CedarWorks sales order identifier cited by the manufacturer.")
    opportunity_id: str = Field(default="", description="Shared opportunity ID cited by the manufacturer.")
    spec_package_id: str = Field(default="", description="Specification package business ID cited by the submittal.")
    spec_package_version: int = Field(
        default=1, ge=1, description="Exact specification package version the submittal is made against."
    )
    submittal_type: Literal[
        "SHOP_DRAWINGS_AND_FINISH_SAMPLES", "SHOP_DRAWINGS_ONLY", "FINISH_SAMPLES_ONLY"
    ] = Field(default="SHOP_DRAWINGS_ONLY", description="Which submittal evidence the package carries.")
    drawing_sheet_count: int = Field(default=0, ge=0, description="Non-negative count of drawing sheets.")
    finish_code: str = Field(default="", description="Finish code proposed by the manufacturer.")
    submitted_at: str = Field(default="", description="Timezone-aware ISO 8601 instant of submission.")
    review_due_date: str = Field(
        default="",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/Denver target review date (YYYY-MM-DD); overdue does not block a review.",
    )


class SubmittalReview(BaseModel):
    """Architect-owned outbound review decision authorizing one exact submittal version."""

    record_key: str = Field(default="", description="Local storage key: '<review_id>#<version>'.")
    review_id: str = Field(default="", description="Architect business identifier for the review action.")
    version: int = Field(default=1, ge=1, description="Positive integer; currentness is the highest version.")
    predecessor_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Null for version 1, otherwise the immediately prior version of the same review_id.",
    )
    status: Literal["ISSUED", "VOID"] = Field(
        default="ISSUED", description="ISSUED or VOID; VOID authorizes nothing."
    )
    submittal_id: str = Field(default="", description="Received submittal business ID that the review names.")
    submittal_version: int = Field(default=1, ge=1, description="Exact received submittal version the review names.")
    decision: Literal[
        "APPROVED", "APPROVED_AS_NOTED", "REVISE_AND_RESUBMIT", "REJECTED"
    ] = Field(default="REVISE_AND_RESUBMIT", description="Architect review decision for the named submittal version.")
    approved_finish_code: Optional[str] = Field(
        default=None,
        description="Null unless the decision is APPROVED or APPROVED_AS_NOTED; otherwise an architect-owned finish code.",
    )
    reviewed_at: str = Field(default="", description="Timezone-aware ISO 8601 instant of the review or void action.")
    resubmittal_required: bool = Field(
        default=False, description="Caller-controlled flag; an approving review with true still does not release work."
    )
    comments: Optional[str] = Field(default=None, description="Nullable design-review comments.")


def _default_project_contexts() -> Dict[str, ProjectContext]:
    return {
        OPENING_OPPORTUNITY: ProjectContext(
            opportunity_id=OPENING_OPPORTUNITY,
            account_id="CW-0142",
            account_name="Glacier Ridge Lodge",
            project_name=OPENING_PROJECT_NAME,
            site_address="2450 Big Mountain Road, Whitefish, MT 59937",
            architect_firm_id=ARCHITECT_FIRM_ID,
        )
    }


def _default_finish_schedules() -> Dict[str, FinishSchedule]:
    return {
        OPENING_SCHEDULE: FinishSchedule(
            finish_schedule_ref=OPENING_SCHEDULE,
            opportunity_id=OPENING_OPPORTUNITY,
            project_name=OPENING_PROJECT_NAME,
            issue_date="2026-04-03",
            scope_description="Lobby and lounge custom cedar millwork",
            assigned_finish_codes=[OPENING_FINISH_CODE],
        )
    }


def _default_finish_codes() -> Dict[str, FinishCode]:
    return {
        OPENING_FINISH_CODE: FinishCode(
            finish_code=OPENING_FINISH_CODE,
            finish_schedule_ref=OPENING_SCHEDULE,
            description="White oak custom-grade factory finish",
            grade="Custom",
            color="Designated white-oak color and toner",
            sheen="Sheen class per approved sample",
            surface_effect="Surface effect per approved sample",
            awi_system="AWI factory finishing system as scheduled",
            owner_firm_id=ARCHITECT_FIRM_ID,
        )
    }


def _default_specification_packages() -> Dict[str, SpecificationPackage]:
    row = SpecificationPackage(
        record_key="SPEC-2026-0007#1",
        package_id="SPEC-2026-0007",
        version=1,
        predecessor_version=None,
        status="ISSUED",
        opportunity_id=OPENING_OPPORTUNITY,
        architect_firm_id=ARCHITECT_FIRM_ID,
        project_name=OPENING_PROJECT_NAME,
        issue_date="2026-04-03",
        bid_due_date="2026-04-17",
        product_scope="Custom cedar casework, reception desk, and wall paneling for lobby and lounge",
        finish_schedule_ref=OPENING_SCHEDULE,
        sample_required=True,
    )
    return {row.record_key: row}


class GlacierDesignStudioState(BaseModel):
    """Complete state of the architect's submittal desk."""

    current_time: str = Field(
        default=OPENING_TIME,
        description="Current instant as a timezone-aware ISO 8601 string; the runtime owns and advances it.",
    )
    project_contexts: Dict[str, ProjectContext] = Field(
        default_factory=_default_project_contexts,
        description="Shared project references keyed by opportunity_id.",
    )
    finish_schedules: Dict[str, FinishSchedule] = Field(
        default_factory=_default_finish_schedules,
        description="Architect-owned finish schedules keyed by finish_schedule_ref.",
    )
    finish_codes: Dict[str, FinishCode] = Field(
        default_factory=_default_finish_codes,
        description="Architect-owned finish designations keyed by finish_code.",
    )
    specification_packages: Dict[str, SpecificationPackage] = Field(
        default_factory=_default_specification_packages,
        description="Issued specification package versions keyed by '<package_id>#<version>'.",
    )
    submittal_packages: Dict[str, SubmittalPackage] = Field(
        default_factory=dict,
        description="Received manufacturer submittal versions keyed by '<submittal_id>#<version>'.",
    )
    submittal_reviews: Dict[str, SubmittalReview] = Field(
        default_factory=dict,
        description="Issued review versions keyed by '<review_id>#<version>'.",
    )


DATABASE_SCHEMA = [
    ProjectContext,
    FinishSchedule,
    FinishCode,
    SpecificationPackage,
    SubmittalPackage,
    SubmittalReview,
    GlacierDesignStudioState,
]


# ---------------------------------------------------------------------------
# Authoring policy and local authoring invariants
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/project_contexts",
        "/finish_schedules",
        "/finish_codes",
        "/specification_packages",
        "/submittal_packages",
        "/submittal_reviews",
    ],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {
        "/project_contexts": {"key": "opportunity_id"},
        "/finish_schedules": {"key": "finish_schedule_ref"},
        "/finish_codes": {"key": "finish_code"},
        "/specification_packages": {"key": "record_key"},
        "/submittal_packages": {"key": "record_key"},
        "/submittal_reviews": {"key": "record_key"},
    },
}

_COLLECTIONS = (
    "project_contexts",
    "finish_schedules",
    "finish_codes",
    "specification_packages",
    "submittal_packages",
    "submittal_reviews",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a Seed/Advance edit against the architect's submittal invariants.

    Committed versions stay immutable and readable; specification packages, finish
    designations and reviews keep their cross-record links intact.
    """
    if mode not in ("seed", "advance"):
        raise ValueError(f"Unknown authoring mode {mode!r}; expected 'seed' or 'advance'.")
    before = before or {}
    after = after or {}

    for name in _COLLECTIONS:
        old = before.get(name) or {}
        new = after.get(name) or {}
        for key, row in old.items():
            if key not in new:
                raise ValueError(
                    f"{name}[{key}] would be removed; committed versions must stay readable. "
                    f"Re-add the row unchanged, or add a higher version instead."
                )
            if new[key] != row:
                raise ValueError(
                    f"{name}[{key}] would be rewritten; committed versions are immutable. "
                    f"Publish a new version with predecessor_version naming the prior version instead."
                )

    projects = after.get("project_contexts") or {}
    schedules = after.get("finish_schedules") or {}
    codes = after.get("finish_codes") or {}
    packages = after.get("specification_packages") or {}
    submittals = after.get("submittal_packages") or {}

    for key, schedule in schedules.items():
        ref = schedule.get("finish_schedule_ref")
        if schedule.get("opportunity_id") not in projects:
            raise ValueError(
                f"finish_schedules[{key}].opportunity_id {schedule.get('opportunity_id')!r} is not a known "
                f"project context; accepted values are {sorted(projects)}."
            )
        for code in schedule.get("assigned_finish_codes") or []:
            if code not in codes:
                raise ValueError(
                    f"finish_schedules[{key}].assigned_finish_codes references unknown finish code {code!r}; "
                    f"add the FinishCode to /finish_codes first."
                )
            if codes[code].get("finish_schedule_ref") != ref:
                raise ValueError(
                    f"finish_schedules[{key}].assigned_finish_codes includes {code!r} but that FinishCode "
                    f"belongs to schedule {codes[code].get('finish_schedule_ref')!r}; set finish_schedule_ref "
                    f"to {ref!r} on the code instead."
                )

    for key, code in codes.items():
        ref = code.get("finish_schedule_ref")
        if ref not in schedules:
            raise ValueError(
                f"finish_codes[{key}].finish_schedule_ref {ref!r} is not a known finish schedule; "
                f"accepted values are {sorted(schedules)}."
            )
        if code.get("owner_firm_id") != ARCHITECT_FIRM_ID:
            raise ValueError(
                f"finish_codes[{key}].owner_firm_id must be {ARCHITECT_FIRM_ID!r}; "
                f"received {code.get('owner_firm_id')!r}."
            )

    for key, package in packages.items():
        _validate_version_chain("specification_packages", key, package)
        opportunity = package.get("opportunity_id")
        if opportunity not in projects:
            raise ValueError(
                f"specification_packages[{key}].opportunity_id {opportunity!r} is not a known project "
                f"context; accepted values are {sorted(projects)}."
            )
        if package.get("project_name") != projects[opportunity].get("project_name"):
            raise ValueError(
                f"specification_packages[{key}].project_name must match the project reference "
                f"{projects[opportunity].get('project_name')!r}; received {package.get('project_name')!r}."
            )
        if package.get("architect_firm_id") != ARCHITECT_FIRM_ID:
            raise ValueError(
                f"specification_packages[{key}].architect_firm_id must be {ARCHITECT_FIRM_ID!r}; "
                f"received {package.get('architect_firm_id')!r}."
            )
        ref = package.get("finish_schedule_ref")
        if ref not in schedules:
            raise ValueError(
                f"specification_packages[{key}].finish_schedule_ref {ref!r} is not a known finish schedule; "
                f"accepted values are {sorted(schedules)}."
            )
        if schedules[ref].get("opportunity_id") != opportunity:
            raise ValueError(
                f"specification_packages[{key}] cites schedule {ref!r} for opportunity {opportunity!r}, but "
                f"that schedule belongs to opportunity {schedules[ref].get('opportunity_id')!r}."
            )

    for key, submittal in submittals.items():
        _validate_version_chain("submittal_packages", key, submittal)

    for key, review in (after.get("submittal_reviews") or {}).items():
        _validate_version_chain("submittal_reviews", key, review)
        sub_key = f"{review.get('submittal_id')}#{review.get('submittal_version')}"
        if sub_key not in submittals:
            raise ValueError(
                f"submittal_reviews[{key}] names submittal {sub_key!r}, which has not been received; "
                f"import that exact submittal version first."
            )
        approving = review.get("decision") in APPROVING_DECISIONS
        approved = review.get("approved_finish_code")
        if not approving and approved is not None:
            raise ValueError(
                f"submittal_reviews[{key}].approved_finish_code must be null when decision is "
                f"{review.get('decision')!r}; only APPROVED or APPROVED_AS_NOTED carry a finish code."
            )
        if approving and approved is None and submittals[sub_key].get("submittal_type") in SAMPLE_BEARING_TYPES:
            raise ValueError(
                f"submittal_reviews[{key}] approves submittal {sub_key!r} that includes finish samples, so "
                f"approved_finish_code must name an existing finish code from {sorted(codes)}."
            )
        if approved is not None and approved not in codes:
            raise ValueError(
                f"submittal_reviews[{key}].approved_finish_code {approved!r} is not an architect-owned finish "
                f"code; accepted values are {sorted(codes)}."
            )


def _validate_version_chain(collection: str, key: str, row: dict) -> None:
    version = row.get("version")
    predecessor = row.get("predecessor_version")
    if not _is_int(version) or version < 1:
        raise ValueError(f"{collection}[{key}].version must be a positive integer; received {version!r}.")
    if version == 1:
        if predecessor is not None:
            raise ValueError(
                f"{collection}[{key}].predecessor_version must be null for version 1; "
                f"received {predecessor!r}."
            )
    elif predecessor != version - 1:
        raise ValueError(
            f"{collection}[{key}].predecessor_version must be {version - 1} for version {version}; "
            f"received {predecessor!r}."
        )


def advance(state: dict, new_time: str) -> dict:
    """Advance the architect's clock to ``new_time``; no time-driven domain effect is stored."""
    instant = _parse_instant(new_time)
    if instant is None:
        raise ValueError("new_time must be a timezone-aware ISO 8601 instant.")
    updated = copy.deepcopy(state or {})
    updated["current_time"] = new_time
    return updated


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class GlacierDesignStudio:
    """Project architect's submittal desk for the Glacier Ridge Lodge renovation."""

    def __init__(self, config: dict):
        self.config = GlacierDesignStudioState(**(config or {}))

    # -- helpers ----------------------------------------------------------

    def _commit(self, candidate: GlacierDesignStudioState) -> None:
        """Validate and serialize the complete candidate state before installing it."""
        reloaded = GlacierDesignStudioState(**candidate.model_dump())
        json.dumps(reloaded.model_dump())
        self.config = reloaded

    def _candidate(self) -> GlacierDesignStudioState:
        return self.config.model_copy(deep=True)

    def _package_versions(self, package_id: str) -> List[SpecificationPackage]:
        return [row for row in self.config.specification_packages.values() if row.package_id == package_id]

    def _submittal_versions(self, submittal_id: str) -> List[SubmittalPackage]:
        return [row for row in self.config.submittal_packages.values() if row.submittal_id == submittal_id]

    def _review_versions(self, review_id: str) -> List[SubmittalReview]:
        return [row for row in self.config.submittal_reviews.values() if row.review_id == review_id]

    def _spec_package_resolved(self, row: SubmittalPackage) -> bool:
        return f"{row.spec_package_id}#{row.spec_package_version}" in self.config.specification_packages

    def _submittal_max_version(self, submittal_id: str) -> Optional[int]:
        versions = [row.version for row in self.config.submittal_packages.values() if row.submittal_id == submittal_id]
        return max(versions) if versions else None

    @staticmethod
    def _package_wire(row: SpecificationPackage) -> dict:
        return {
            "package_id": row.package_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "status": row.status,
            "opportunity_id": row.opportunity_id,
            "architect_firm_id": row.architect_firm_id,
            "project_name": row.project_name,
            "issue_date": row.issue_date,
            "bid_due_date": row.bid_due_date,
            "product_scope": row.product_scope,
            "finish_schedule_ref": row.finish_schedule_ref,
            "sample_required": row.sample_required,
        }

    @staticmethod
    def _submittal_wire(row: SubmittalPackage) -> dict:
        return {
            "submittal_id": row.submittal_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "status": row.status,
            "order_id": row.order_id,
            "opportunity_id": row.opportunity_id,
            "spec_package_id": row.spec_package_id,
            "spec_package_version": row.spec_package_version,
            "submittal_type": row.submittal_type,
            "drawing_sheet_count": row.drawing_sheet_count,
            "finish_code": row.finish_code,
            "submitted_at": row.submitted_at,
            "review_due_date": row.review_due_date,
        }

    @staticmethod
    def _review_wire(row: SubmittalReview) -> dict:
        return {
            "review_id": row.review_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "status": row.status,
            "submittal_id": row.submittal_id,
            "submittal_version": row.submittal_version,
            "decision": row.decision,
            "approved_finish_code": row.approved_finish_code,
            "reviewed_at": row.reviewed_at,
            "resubmittal_required": row.resubmittal_required,
            "comments": row.comments,
        }

    # -- outbound: specification package ----------------------------------

    @tool
    def export_specification_package(
        self,
        package_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["ISSUED", "WITHDRAWN"],
        opportunity_id: str,
        architect_firm_id: str,
        project_name: str,
        issue_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        bid_due_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        product_scope: str,
        finish_schedule_ref: str,
        sample_required: bool,
    ) -> dict:
        """Issue or withdraw a versioned millwork specification package for CedarWorks Millwork.

        Preconditions: the opportunity exists locally with the same project name, the
        architect firm is GDS-014, the finish schedule exists for that opportunity, and
        issue_date is on or before bid_due_date and the current America/Denver date. A
        new package_id must start at version 1 with status ISSUED; an existing package_id
        must use current max + 1 with predecessor_version naming that max. A WITHDRAWN
        version must repeat every descriptive field of the prior version and is terminal
        for the package_id. Nothing is written when the call is refused.

        Args:
            package_id: Business package identifier; a new ID is a separate package.
            version: Positive integer; 1 for a new package_id, otherwise current max + 1.
            predecessor_version: Null for version 1, otherwise the immediately prior version.
            status: ISSUED or WITHDRAWN; WITHDRAWN retires the package for bid purposes.
            opportunity_id: Shared opportunity ID, e.g. OPP-2026-0017.
            architect_firm_id: Must be GDS-014.
            project_name: Verbatim project name matching the project reference.
            issue_date: America/Denver issue date, YYYY-MM-DD.
            bid_due_date: America/Denver bid due date, YYYY-MM-DD, on or after issue_date.
            product_scope: Free-text millwork scope.
            finish_schedule_ref: Existing finish schedule for the same opportunity, e.g. FS-2026-03.
            sample_required: Whether bidders must include physical finish samples.

        Returns:
            The stored package wire object (package_id, version, predecessor_version, status,
            opportunity_id, architect_firm_id, project_name, issue_date, bid_due_date,
            product_scope, finish_schedule_ref, sample_required), or an error envelope.
        """
        if not isinstance(package_id, str) or not package_id.strip():
            return _error("INVALID_ARGUMENT", "package_id must be a non-empty string.", "package_id")
        if not _is_int(version) or version < 1:
            return _error("INVALID_ARGUMENT", "version must be a positive integer.", "version")
        if predecessor_version is not None and (not _is_int(predecessor_version) or predecessor_version < 1):
            return _error(
                "INVALID_ARGUMENT",
                "predecessor_version must be null for version 1 or a positive integer otherwise.",
                "predecessor_version",
            )
        if status not in PACKAGE_STATUSES:
            return _error("INVALID_ARGUMENT", f"status must be one of {list(PACKAGE_STATUSES)}.", "status")
        if not isinstance(opportunity_id, str) or not opportunity_id.strip():
            return _error("INVALID_ARGUMENT", "opportunity_id must be a non-empty string.", "opportunity_id")
        if not isinstance(architect_firm_id, str):
            return _error("INVALID_ARGUMENT", "architect_firm_id must be the string GDS-014.", "architect_firm_id")
        if not isinstance(project_name, str) or not project_name.strip():
            return _error("INVALID_ARGUMENT", "project_name must be a non-empty string.", "project_name")
        if not isinstance(product_scope, str) or not product_scope.strip():
            return _error("INVALID_ARGUMENT", "product_scope must be a non-empty string.", "product_scope")
        if not isinstance(finish_schedule_ref, str) or not finish_schedule_ref.strip():
            return _error(
                "INVALID_ARGUMENT", "finish_schedule_ref must be a non-empty string.", "finish_schedule_ref"
            )
        if not isinstance(sample_required, bool):
            return _error("INVALID_ARGUMENT", "sample_required must be a boolean.", "sample_required")

        issue = _parse_calendar_date(issue_date)
        if issue is None:
            return _error("INVALID_ARGUMENT", "issue_date must be a YYYY-MM-DD calendar date.", "issue_date")
        due = _parse_calendar_date(bid_due_date)
        if due is None:
            return _error("INVALID_ARGUMENT", "bid_due_date must be a YYYY-MM-DD calendar date.", "bid_due_date")
        if issue > due:
            return _error(
                "INVALID_ARGUMENT",
                f"issue_date {issue_date} is later than bid_due_date {bid_due_date}; issue_date must be on or before it.",
                "issue_date",
            )

        project = self.config.project_contexts.get(opportunity_id)
        if project is None:
            return _error(
                "NOT_FOUND",
                f"No project reference matches opportunity_id {opportunity_id!r}; "
                f"known opportunities are {sorted(self.config.project_contexts)}.",
                "opportunity_id",
            )
        if project.project_name != project_name:
            return _error(
                "INVALID_ARGUMENT",
                f"project_name must match the project reference {project.project_name!r}; received {project_name!r}.",
                "project_name",
            )
        if architect_firm_id != ARCHITECT_FIRM_ID or architect_firm_id != project.architect_firm_id:
            return _error(
                "INVALID_ARGUMENT",
                f"architect_firm_id must be {ARCHITECT_FIRM_ID!r} for this architect.",
                "architect_firm_id",
            )
        schedule = self.config.finish_schedules.get(finish_schedule_ref)
        if schedule is None:
            return _error(
                "NOT_FOUND",
                f"No finish schedule matches {finish_schedule_ref!r}; "
                f"known schedules are {sorted(self.config.finish_schedules)}.",
                "finish_schedule_ref",
            )
        if schedule.opportunity_id != opportunity_id:
            return _error(
                "INVALID_ARGUMENT",
                f"finish schedule {finish_schedule_ref!r} belongs to opportunity {schedule.opportunity_id!r}, "
                f"not {opportunity_id!r}.",
                "finish_schedule_ref",
            )

        today = _current_denver_date(self.config.current_time)
        if today is not None and issue > today:
            return _error(
                "INVALID_ARGUMENT",
                f"issue_date {issue_date} is later than the current America/Denver date {today.isoformat()}.",
                "issue_date",
            )

        existing = self._package_versions(package_id)
        if not existing:
            if version != 1:
                return _error(
                    "SPEC_VERSION_CONFLICT",
                    f"Package {package_id} has no versions; a new package_id must start at version 1.",
                    "version",
                )
            if predecessor_version is not None:
                return _error(
                    "SPEC_VERSION_CONFLICT",
                    f"Version 1 of package {package_id} must have predecessor_version null.",
                    "predecessor_version",
                )
            if status != "ISSUED":
                return _error(
                    "INVALID_ARGUMENT",
                    f"A new package_id must be issued with status ISSUED; received {status!r}.",
                    "status",
                )
        else:
            current_max = max(row.version for row in existing)
            current_row = next(row for row in existing if row.version == current_max)
            if current_row.status == "WITHDRAWN":
                return _error(
                    "SPEC_VERSION_CONFLICT",
                    f"Package {package_id} v{current_max} is WITHDRAWN and terminal; issue a new package_id instead.",
                    "package_id",
                )
            if version == current_max:
                return _error(
                    "SPEC_VERSION_CONFLICT",
                    f"Version {current_max} of package {package_id} already exists; "
                    f"issue version {current_max + 1} (predecessor_version {current_max}) instead.",
                    "version",
                )
            if version != current_max + 1:
                return _error(
                    "SPEC_VERSION_CONFLICT",
                    f"Version {version} of package {package_id} is not the next version; "
                    f"the next version is {current_max + 1} with predecessor_version {current_max}.",
                    "version",
                )
            if predecessor_version != current_max:
                return _error(
                    "SPEC_VERSION_CONFLICT",
                    f"predecessor_version must be {current_max} for version {version} of package {package_id}.",
                    "predecessor_version",
                )
            if status == "WITHDRAWN":
                repeated = {
                    "opportunity_id": opportunity_id,
                    "architect_firm_id": architect_firm_id,
                    "project_name": project_name,
                    "issue_date": issue_date,
                    "bid_due_date": bid_due_date,
                    "product_scope": product_scope,
                    "finish_schedule_ref": finish_schedule_ref,
                    "sample_required": sample_required,
                }
                for name, value in repeated.items():
                    original = getattr(current_row, name)
                    if value != original:
                        return _error(
                            "INVALID_ARGUMENT",
                            f"A WITHDRAWN version must repeat {name} from v{current_max} ({original!r}); "
                            f"only version, predecessor_version and status change. Received {value!r}.",
                            name,
                        )

        record_key = f"{package_id}#{version}"
        if record_key in self.config.specification_packages:
            return _error(
                "SPEC_VERSION_CONFLICT",
                f"Version {version} of package {package_id} already exists; issue a higher version or a new package_id.",
                "version",
            )

        try:
            row = SpecificationPackage(
                record_key=record_key,
                package_id=package_id,
                version=version,
                predecessor_version=predecessor_version,
                status=status,
                opportunity_id=opportunity_id,
                architect_firm_id=architect_firm_id,
                project_name=project_name,
                issue_date=issue_date,
                bid_due_date=bid_due_date,
                product_scope=product_scope,
                finish_schedule_ref=finish_schedule_ref,
                sample_required=sample_required,
            )
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", f"The package values were not accepted: {exc.errors()[0]['msg']}.", "version")

        candidate = self._candidate()
        candidate.specification_packages[record_key] = row
        response = self._package_wire(row)
        try:
            json.dumps(response)
            self._commit(candidate)
        except (ValidationError, TypeError, ValueError) as exc:
            return _error("INVALID_ARGUMENT", f"The package values were not accepted: {exc}.", "version")
        return response

    # -- inbound: submittal package ---------------------------------------

    @tool
    def import_submittal_package(
        self,
        submittal_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["SUBMITTED", "WITHDRAWN"],
        order_id: str,
        opportunity_id: str,
        spec_package_id: str,
        spec_package_version: int,
        submittal_type: Literal[
            "SHOP_DRAWINGS_AND_FINISH_SAMPLES", "SHOP_DRAWINGS_ONLY", "FINISH_SAMPLES_ONLY"
        ],
        drawing_sheet_count: int,
        finish_code: str,
        submitted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        review_due_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
    ) -> dict:
        """Receive a CedarWorks Millwork submittal package version verbatim for architect review.

        Accepts every legal producer version, including out-of-order, superseded and
        WITHDRAWN versions. The wire is stored unchanged even when the cited
        specification package version or opportunity is unknown locally; those citations
        are surfaced on readback instead of rejecting the peer record. An existing
        (submittal_id, version) is refused with no write, including an exact duplicate.

        Args:
            submittal_id: Manufacturer submittal business identifier, e.g. SUB-2026-0024.
            version: Positive integer; currentness is the highest version.
            predecessor_version: Null for version 1, otherwise version - 1.
            status: SUBMITTED or WITHDRAWN.
            order_id: CedarWorks sales order identifier cited by the manufacturer.
            opportunity_id: Shared opportunity ID cited by the manufacturer.
            spec_package_id: Specification package business ID cited by the submittal.
            spec_package_version: Exact specification package version the submittal is against.
            submittal_type: SHOP_DRAWINGS_AND_FINISH_SAMPLES, SHOP_DRAWINGS_ONLY or FINISH_SAMPLES_ONLY.
            drawing_sheet_count: Non-negative integer sheet count.
            finish_code: Finish code proposed by the manufacturer.
            submitted_at: Timezone-aware ISO 8601 instant, not later than the current time.
            review_due_date: America/Denver target review date, YYYY-MM-DD.

        Returns:
            The stored submittal wire object plus is_current, spec_package_resolved and
            opportunity_resolved, or an error envelope with no write.
        """
        if not isinstance(submittal_id, str) or not submittal_id.strip():
            return _error("INVALID_ARGUMENT", "submittal_id must be a non-empty string.", "submittal_id")
        if not _is_int(version) or version < 1:
            return _error("INVALID_ARGUMENT", "version must be a positive integer.", "version")
        if predecessor_version is not None and not _is_int(predecessor_version):
            return _error(
                "INVALID_ARGUMENT",
                "predecessor_version must be null for version 1 or an integer otherwise.",
                "predecessor_version",
            )
        if version == 1 and predecessor_version is not None:
            return _error(
                "INVALID_ARGUMENT",
                f"Version 1 of submittal {submittal_id} must have predecessor_version null.",
                "predecessor_version",
            )
        if version > 1 and predecessor_version != version - 1:
            return _error(
                "INVALID_ARGUMENT",
                f"predecessor_version must be {version - 1} for version {version} of submittal {submittal_id}.",
                "predecessor_version",
            )
        if status not in SUBMITTAL_STATUSES:
            return _error("INVALID_ARGUMENT", f"status must be one of {list(SUBMITTAL_STATUSES)}.", "status")
        if not isinstance(order_id, str) or not order_id.strip():
            return _error("INVALID_ARGUMENT", "order_id must be a non-empty string.", "order_id")
        if not isinstance(opportunity_id, str) or not opportunity_id.strip():
            return _error("INVALID_ARGUMENT", "opportunity_id must be a non-empty string.", "opportunity_id")
        if not isinstance(spec_package_id, str) or not spec_package_id.strip():
            return _error("INVALID_ARGUMENT", "spec_package_id must be a non-empty string.", "spec_package_id")
        if not _is_int(spec_package_version) or spec_package_version < 1:
            return _error(
                "INVALID_ARGUMENT", "spec_package_version must be a positive integer.", "spec_package_version"
            )
        if submittal_type not in SUBMITTAL_TYPES:
            return _error("INVALID_ARGUMENT", f"submittal_type must be one of {list(SUBMITTAL_TYPES)}.", "submittal_type")
        if not _is_int(drawing_sheet_count) or drawing_sheet_count < 0:
            return _error(
                "INVALID_ARGUMENT", "drawing_sheet_count must be a non-negative integer.", "drawing_sheet_count"
            )
        if not isinstance(finish_code, str) or not finish_code.strip():
            return _error("INVALID_ARGUMENT", "finish_code must be a non-empty string.", "finish_code")
        submitted = _parse_instant(submitted_at)
        if submitted is None:
            return _error(
                "INVALID_ARGUMENT", "submitted_at must be a timezone-aware ISO 8601 instant.", "submitted_at"
            )
        if _parse_calendar_date(review_due_date) is None:
            return _error("INVALID_ARGUMENT", "review_due_date must be a YYYY-MM-DD calendar date.", "review_due_date")

        now = _parse_instant(self.config.current_time)
        if now is not None and submitted > now:
            return _error(
                "INVALID_ARGUMENT",
                f"submitted_at {submitted_at} is later than the current time {self.config.current_time}.",
                "submitted_at",
            )

        record_key = f"{submittal_id}#{version}"
        if record_key in self.config.submittal_packages:
            return _error(
                "DUPLICATE_IMPORT",
                f"Submittal {submittal_id} version {version} already exists; no write was made.",
                "submittal_id",
            )

        try:
            row = SubmittalPackage(
                record_key=record_key,
                submittal_id=submittal_id,
                version=version,
                predecessor_version=predecessor_version,
                status=status,
                order_id=order_id,
                opportunity_id=opportunity_id,
                spec_package_id=spec_package_id,
                spec_package_version=spec_package_version,
                submittal_type=submittal_type,
                drawing_sheet_count=drawing_sheet_count,
                finish_code=finish_code,
                submitted_at=submitted_at,
                review_due_date=review_due_date,
            )
        except ValidationError as exc:
            return _error(
                "INVALID_ARGUMENT", f"The submittal values were not accepted: {exc.errors()[0]['msg']}.", "version"
            )

        candidate = self._candidate()
        candidate.submittal_packages[record_key] = row
        response = self._submittal_wire(row)
        response["is_current"] = version == max(
            r.version for r in candidate.submittal_packages.values() if r.submittal_id == submittal_id
        )
        response["spec_package_resolved"] = (
            f"{spec_package_id}#{spec_package_version}" in candidate.specification_packages
        )
        response["opportunity_resolved"] = opportunity_id in candidate.project_contexts
        try:
            json.dumps(response)
            self._commit(candidate)
        except (ValidationError, TypeError, ValueError) as exc:
            return _error("INVALID_ARGUMENT", f"The submittal values were not accepted: {exc}.", "version")
        return response

    # -- outbound: submittal review ---------------------------------------

    @tool
    def export_submittal_review(
        self,
        review_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["ISSUED", "VOID"],
        submittal_id: str,
        submittal_version: int,
        decision: Literal["APPROVED", "APPROVED_AS_NOTED", "REVISE_AND_RESUBMIT", "REJECTED"],
        approved_finish_code: Optional[str],
        reviewed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        resubmittal_required: bool,
        comments: Optional[str],
    ) -> dict:
        """Issue or void a versioned architect review for one exact received submittal version.

        Preconditions: the named submittal version has been received with status
        SUBMITTED and its submittal item is not withdrawn; reviewed_at is timezone-aware,
        not later than the current time and not earlier than the submittal's
        submitted_at. A new review_id starts at version 1 with status ISSUED; an existing
        review_id uses current max + 1 with predecessor_version naming that max, and a
        highest VOID review is terminal. approved_finish_code is null unless the decision
        is APPROVED or APPROVED_AS_NOTED, must be an architect-owned finish code, and is
        required when the submittal includes finish samples. Approving is refused for a
        SHOP_DRAWINGS_ONLY submittal whose cited specification version requires samples
        and for a WITHDRAWN cited specification version. Nothing is written when refused.

        Args:
            review_id: Architect review business identifier, e.g. SRV-2026-0016.
            version: Positive integer; 1 for a new review_id, otherwise current max + 1.
            predecessor_version: Null for version 1, otherwise the immediately prior version.
            status: ISSUED or VOID; VOID authorizes nothing.
            submittal_id: Received submittal business ID the review names.
            submittal_version: Exact received submittal version the review authorizes.
            decision: APPROVED, APPROVED_AS_NOTED, REVISE_AND_RESUBMIT or REJECTED.
            approved_finish_code: Null unless approving; must be an architect-owned finish code.
            reviewed_at: Timezone-aware ISO 8601 instant of the review or void action.
            resubmittal_required: Caller-controlled flag; true on an approving review still does not release work.
            comments: Nullable design-review comments explaining notes, corrections or the void.

        Returns:
            The stored review wire object (review_id, version, predecessor_version, status,
            submittal_id, submittal_version, decision, approved_finish_code, reviewed_at,
            resubmittal_required, comments), or an error envelope.
        """
        if not isinstance(review_id, str) or not review_id.strip():
            return _error("INVALID_ARGUMENT", "review_id must be a non-empty string.", "review_id")
        if not _is_int(version) or version < 1:
            return _error("INVALID_ARGUMENT", "version must be a positive integer.", "version")
        if predecessor_version is not None and (not _is_int(predecessor_version) or predecessor_version < 1):
            return _error(
                "INVALID_ARGUMENT",
                "predecessor_version must be null for version 1 or a positive integer otherwise.",
                "predecessor_version",
            )
        if status not in REVIEW_STATUSES:
            return _error("INVALID_ARGUMENT", f"status must be one of {list(REVIEW_STATUSES)}.", "status")
        if not isinstance(submittal_id, str) or not submittal_id.strip():
            return _error("INVALID_ARGUMENT", "submittal_id must be a non-empty string.", "submittal_id")
        if not _is_int(submittal_version) or submittal_version < 1:
            return _error("INVALID_ARGUMENT", "submittal_version must be a positive integer.", "submittal_version")
        if decision not in DECISIONS:
            return _error("REVIEW_NOT_ALLOWED", f"decision must be one of {list(DECISIONS)}.", "decision")
        if approved_finish_code is not None and (
            not isinstance(approved_finish_code, str) or not approved_finish_code.strip()
        ):
            return _error(
                "INVALID_ARGUMENT",
                "approved_finish_code must be null or a non-empty finish code string.",
                "approved_finish_code",
            )
        reviewed = _parse_instant(reviewed_at)
        if reviewed is None:
            return _error(
                "INVALID_ARGUMENT", "reviewed_at must be a timezone-aware ISO 8601 instant.", "reviewed_at"
            )
        if not isinstance(resubmittal_required, bool):
            return _error("INVALID_ARGUMENT", "resubmittal_required must be a boolean.", "resubmittal_required")
        if comments is not None and not isinstance(comments, str):
            return _error("INVALID_ARGUMENT", "comments must be null or a string.", "comments")

        submittal = self.config.submittal_packages.get(f"{submittal_id}#{submittal_version}")
        if submittal is None:
            return _error(
                "NOT_FOUND",
                f"Submittal {submittal_id} version {submittal_version} has not been received; "
                f"import that exact version before reviewing it.",
                "submittal_version",
            )
        if submittal.status != "SUBMITTED":
            return _error(
                "REVIEW_NOT_ALLOWED",
                f"Submittal {submittal_id} v{submittal_version} has status {submittal.status}; "
                f"only a SUBMITTED version can be reviewed.",
                "submittal_version",
            )
        highest = self._submittal_max_version(submittal_id)
        highest_row = next(
            (row for row in self._submittal_versions(submittal_id) if row.version == highest), None
        )
        if highest_row is not None and highest_row.status == "WITHDRAWN":
            return _error(
                "REVIEW_NOT_ALLOWED",
                f"Submittal {submittal_id} is WITHDRAWN at v{highest_row.version}; no new review may be issued "
                f"for this submittal item.",
                "submittal_id",
            )

        now = _parse_instant(self.config.current_time)
        if now is not None and reviewed > now:
            return _error(
                "INVALID_ARGUMENT",
                f"reviewed_at {reviewed_at} is later than the current time {self.config.current_time}.",
                "reviewed_at",
            )
        submitted_instant = _parse_instant(submittal.submitted_at)
        if submitted_instant is not None and reviewed < submitted_instant:
            return _error(
                "INVALID_ARGUMENT",
                f"reviewed_at {reviewed_at} is earlier than the submittal's submitted_at {submittal.submitted_at}.",
                "reviewed_at",
            )

        existing = self._review_versions(review_id)
        prior: Optional[SubmittalReview] = None
        if existing:
            current_max = max(row.version for row in existing)
            prior = next(row for row in existing if row.version == current_max)
            if prior.status == "VOID":
                return _error(
                    "REVIEW_NOT_ALLOWED",
                    f"Review {review_id} v{current_max} is VOID and terminal; issue a new review_id instead.",
                    "review_id",
                )
            if version == current_max:
                return _error(
                    "REVIEW_VERSION_CONFLICT",
                    f"Version {current_max} of review {review_id} already exists; "
                    f"issue version {current_max + 1} (predecessor_version {current_max}) instead.",
                    "version",
                )
            if version != current_max + 1:
                return _error(
                    "REVIEW_VERSION_CONFLICT",
                    f"Version {version} of review {review_id} is not the next version; "
                    f"the next version is {current_max + 1} with predecessor_version {current_max}.",
                    "version",
                )
            if predecessor_version != current_max:
                return _error(
                    "REVIEW_VERSION_CONFLICT",
                    f"predecessor_version must be {current_max} for version {version} of review {review_id}.",
                    "predecessor_version",
                )
            if prior.submittal_id != submittal_id or prior.submittal_version != submittal_version:
                return _error(
                    "REVIEW_NOT_ALLOWED",
                    f"Review {review_id} already names submittal {prior.submittal_id} v{prior.submittal_version}; "
                    f"a review of a different submittal version needs a new review_id.",
                    "submittal_version",
                )
            if status == "VOID":
                if decision != prior.decision or approved_finish_code != prior.approved_finish_code or (
                    resubmittal_required != prior.resubmittal_required
                ):
                    return _error(
                        "REVIEW_NOT_ALLOWED",
                        f"A VOID version must repeat decision ({prior.decision!r}), approved_finish_code "
                        f"({prior.approved_finish_code!r}) and resubmittal_required "
                        f"({prior.resubmittal_required!r}) from v{current_max}.",
                        "decision",
                    )
                prior_reviewed = _parse_instant(prior.reviewed_at)
                if prior_reviewed is not None and reviewed < prior_reviewed:
                    return _error(
                        "INVALID_ARGUMENT",
                        f"reviewed_at {reviewed_at} is earlier than the prior reviewed_at {prior.reviewed_at}.",
                        "reviewed_at",
                    )
        else:
            if version != 1:
                return _error(
                    "REVIEW_VERSION_CONFLICT",
                    f"Review {review_id} has no versions; a new review_id must start at version 1.",
                    "version",
                )
            if predecessor_version is not None:
                return _error(
                    "REVIEW_VERSION_CONFLICT",
                    f"Version 1 of review {review_id} must have predecessor_version null.",
                    "predecessor_version",
                )
            if status != "ISSUED":
                return _error(
                    "INVALID_ARGUMENT",
                    f"A new review_id must be issued with status ISSUED; received {status!r}.",
                    "status",
                )

        approving = decision in APPROVING_DECISIONS
        if approving and submittal.submittal_type in SAMPLE_BEARING_TYPES and approved_finish_code is None:
            return _error(
                "REVIEW_NOT_ALLOWED",
                f"Submittal {submittal.submittal_type} includes finish samples, so an approving decision "
                f"requires approved_finish_code.",
                "approved_finish_code",
            )
        if not approving and approved_finish_code is not None:
            return _error(
                "REVIEW_NOT_ALLOWED",
                f"approved_finish_code must be null when decision is {decision}; only APPROVED or "
                f"APPROVED_AS_NOTED carry an approved finish code.",
                "approved_finish_code",
            )
        cited = self.config.specification_packages.get(f"{submittal.spec_package_id}#{submittal.spec_package_version}")
        if approved_finish_code is not None:
            code = self.config.finish_codes.get(approved_finish_code)
            if code is None:
                return _error(
                    "NOT_FOUND",
                    f"{approved_finish_code!r} is not an architect-owned finish code; "
                    f"accepted values are {sorted(self.config.finish_codes)}.",
                    "approved_finish_code",
                )
            if cited is not None and code.finish_schedule_ref != cited.finish_schedule_ref:
                return _error(
                    "REVIEW_NOT_ALLOWED",
                    f"{approved_finish_code!r} belongs to finish schedule {code.finish_schedule_ref!r}, but the "
                    f"submittal cites {submittal.spec_package_id} v{submittal.spec_package_version} with schedule "
                    f"{cited.finish_schedule_ref!r}.",
                    "approved_finish_code",
                )
        if approving and cited is not None:
            if cited.status == "WITHDRAWN":
                return _error(
                    "REVIEW_NOT_ALLOWED",
                    f"Specification package {cited.package_id} v{cited.version} is WITHDRAWN; "
                    f"only a non-approving decision may be issued against it.",
                    "decision",
                )
            if cited.sample_required and submittal.submittal_type == "SHOP_DRAWINGS_ONLY":
                return _error(
                    "REVIEW_NOT_ALLOWED",
                    f"Specification package {cited.package_id} v{cited.version} requires finish samples, so a "
                    f"SHOP_DRAWINGS_ONLY submittal cannot be approved; use REVISE_AND_RESUBMIT or REJECTED.",
                    "decision",
                )

        record_key = f"{review_id}#{version}"
        if record_key in self.config.submittal_reviews:
            return _error(
                "REVIEW_VERSION_CONFLICT",
                f"Version {version} of review {review_id} already exists; issue a higher version or a new review_id.",
                "version",
            )

        try:
            row = SubmittalReview(
                record_key=record_key,
                review_id=review_id,
                version=version,
                predecessor_version=predecessor_version,
                status=status,
                submittal_id=submittal_id,
                submittal_version=submittal_version,
                decision=decision,
                approved_finish_code=approved_finish_code,
                reviewed_at=reviewed_at,
                resubmittal_required=resubmittal_required,
                comments=comments,
            )
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", f"The review values were not accepted: {exc.errors()[0]['msg']}.", "version")

        candidate = self._candidate()
        candidate.submittal_reviews[record_key] = row
        response = self._review_wire(row)
        try:
            json.dumps(response)
            self._commit(candidate)
        except (ValidationError, TypeError, ValueError) as exc:
            return _error("INVALID_ARGUMENT", f"The review values were not accepted: {exc}.", "version")
        return response

    # -- readback ---------------------------------------------------------

    @tool
    def list_specification_packages(
        self,
        package_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["ISSUED", "WITHDRAWN"]] = None,
        current_only: Optional[bool] = False,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """Read the architect's specification package versions with a currentness marker.

        Returns every matching version ordered by package_id then version ascending; a
        package is current when it carries the highest version for that package_id.
        Read-only: no status or expiry is persisted.

        Args:
            package_id: Optional exact package ID filter.
            version: Optional exact version filter.
            status: Optional ISSUED or WITHDRAWN filter.
            current_only: When true, return only the highest version per package_id. Default false.
            limit: Maximum rows to return; default 50, must be at least 1.
            offset: Zero-based row offset; default 0.

        Returns:
            {"packages": [...], "total", "limit", "offset"} where each row carries every
            package wire key plus is_current, or an INVALID_FILTER error envelope.
        """
        if package_id is not None and not isinstance(package_id, str):
            return _invalid_filter("package_id must be a string.", "package_id")
        if version is not None and (not _is_int(version) or version < 1):
            return _invalid_filter("version must be a positive integer.", "version")
        if status is not None and status not in PACKAGE_STATUSES:
            return _invalid_filter(f"status must be one of {list(PACKAGE_STATUSES)}.", "status")
        if current_only is not None and not isinstance(current_only, bool):
            return _invalid_filter("current_only must be a boolean.", "current_only")
        paging = self._check_paging(limit, offset)
        if paging is not None:
            return paging
        limit_value, offset_value = self._paging_values(limit, offset)

        rows = list(self.config.specification_packages.values())
        maxima: Dict[str, int] = {}
        for row in rows:
            if row.package_id not in maxima or row.version > maxima[row.package_id]:
                maxima[row.package_id] = row.version
        if package_id is not None:
            rows = [row for row in rows if row.package_id == package_id]
        if version is not None:
            rows = [row for row in rows if row.version == version]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if current_only:
            rows = [row for row in rows if row.version == maxima.get(row.package_id)]
        rows.sort(key=lambda row: (row.package_id, row.version))

        total = len(rows)
        page = rows[offset_value: offset_value + limit_value]
        packages = []
        for row in page:
            wire = self._package_wire(row)
            wire["is_current"] = row.version == maxima.get(row.package_id)
            packages.append(wire)
        return {"packages": packages, "total": total, "limit": limit_value, "offset": offset_value}

    @tool
    def list_submittal_packages(
        self,
        submittal_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        review_due_on_or_before: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        current_only: Optional[bool] = False,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """Read received manufacturer submittal versions with citation-resolution flags.

        Returns every matching version ordered by submittal_id then version ascending,
        each with all received wire values unchanged plus is_current,
        spec_package_resolved and opportunity_resolved. An overdue review_due_date is
        reported as-is; nothing is recomputed or persisted.

        Args:
            submittal_id: Optional exact submittal ID filter.
            version: Optional exact version filter.
            status: Optional SUBMITTED or WITHDRAWN filter.
            review_due_on_or_before: Optional America/Denver date ceiling, YYYY-MM-DD.
            current_only: When true, return only the highest version per submittal_id. Default false.
            limit: Maximum rows to return; default 50, must be at least 1.
            offset: Zero-based row offset; default 0.

        Returns:
            {"submittals": [...], "total", "limit", "offset"} with each stored submittal wire
            row plus the three flags, or an INVALID_FILTER error envelope.
        """
        if submittal_id is not None and not isinstance(submittal_id, str):
            return _invalid_filter("submittal_id must be a string.", "submittal_id")
        if version is not None and (not _is_int(version) or version < 1):
            return _invalid_filter("version must be a positive integer.", "version")
        if status is not None and status not in SUBMITTAL_STATUSES:
            return _invalid_filter(f"status must be one of {list(SUBMITTAL_STATUSES)}.", "status")
        due_ceiling: Optional[str] = None
        if review_due_on_or_before is not None:
            parsed_due = _parse_calendar_date(review_due_on_or_before)
            if parsed_due is None:
                return _invalid_filter(
                    "review_due_on_or_before must be a YYYY-MM-DD calendar date.", "review_due_on_or_before"
                )
            due_ceiling = parsed_due.isoformat()
        if current_only is not None and not isinstance(current_only, bool):
            return _invalid_filter("current_only must be a boolean.", "current_only")
        paging = self._check_paging(limit, offset)
        if paging is not None:
            return paging
        limit_value, offset_value = self._paging_values(limit, offset)

        rows = list(self.config.submittal_packages.values())
        maxima: Dict[str, int] = {}
        for row in rows:
            if row.submittal_id not in maxima or row.version > maxima[row.submittal_id]:
                maxima[row.submittal_id] = row.version
        if submittal_id is not None:
            rows = [row for row in rows if row.submittal_id == submittal_id]
        if version is not None:
            rows = [row for row in rows if row.version == version]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if due_ceiling is not None:
            rows = [row for row in rows if row.review_due_date <= due_ceiling]
        if current_only:
            rows = [row for row in rows if row.version == maxima.get(row.submittal_id)]
        rows.sort(key=lambda row: (row.submittal_id, row.version))

        total = len(rows)
        page = rows[offset_value: offset_value + limit_value]
        submittals = []
        for row in page:
            wire = self._submittal_wire(row)
            wire["is_current"] = row.version == maxima.get(row.submittal_id)
            wire["spec_package_resolved"] = self._spec_package_resolved(row)
            wire["opportunity_resolved"] = row.opportunity_id in self.config.project_contexts
            submittals.append(wire)
        return {"submittals": submittals, "total": total, "limit": limit_value, "offset": offset_value}

    @tool
    def list_submittal_reviews(
        self,
        review_id: Optional[str] = None,
        submittal_id: Optional[str] = None,
        submittal_version: Optional[int] = None,
        status: Optional[Literal["ISSUED", "VOID"]] = None,
        current_only: Optional[bool] = False,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """Read the architect's issued review versions, including corrected and VOID records.

        Returns every matching version ordered by review_id then version ascending, each
        with all review wire values plus is_current (highest version of its review_id) and
        submittal_is_current (its named submittal version is the highest for that
        submittal_id). Read-only.

        Args:
            review_id: Optional exact review ID filter.
            submittal_id: Optional exact submittal ID filter.
            submittal_version: Optional exact submittal version filter.
            status: Optional ISSUED or VOID filter.
            current_only: When true, return only the highest version per review_id. Default false.
            limit: Maximum rows to return; default 50, must be at least 1.
            offset: Zero-based row offset; default 0.

        Returns:
            {"reviews": [...], "total", "limit", "offset"} with each review wire row plus
            is_current and submittal_is_current, or an INVALID_FILTER error envelope.
        """
        if review_id is not None and not isinstance(review_id, str):
            return _invalid_filter("review_id must be a string.", "review_id")
        if submittal_id is not None and not isinstance(submittal_id, str):
            return _invalid_filter("submittal_id must be a string.", "submittal_id")
        if submittal_version is not None and (not _is_int(submittal_version) or submittal_version < 1):
            return _invalid_filter("submittal_version must be a positive integer.", "submittal_version")
        if status is not None and status not in REVIEW_STATUSES:
            return _invalid_filter(f"status must be one of {list(REVIEW_STATUSES)}.", "status")
        if current_only is not None and not isinstance(current_only, bool):
            return _invalid_filter("current_only must be a boolean.", "current_only")
        paging = self._check_paging(limit, offset)
        if paging is not None:
            return paging
        limit_value, offset_value = self._paging_values(limit, offset)

        rows = list(self.config.submittal_reviews.values())
        maxima: Dict[str, int] = {}
        for row in rows:
            if row.review_id not in maxima or row.version > maxima[row.review_id]:
                maxima[row.review_id] = row.version
        submittal_maxima: Dict[str, int] = {}
        for sub in self.config.submittal_packages.values():
            if sub.submittal_id not in submittal_maxima or sub.version > submittal_maxima[sub.submittal_id]:
                submittal_maxima[sub.submittal_id] = sub.version
        if review_id is not None:
            rows = [row for row in rows if row.review_id == review_id]
        if submittal_id is not None:
            rows = [row for row in rows if row.submittal_id == submittal_id]
        if submittal_version is not None:
            rows = [row for row in rows if row.submittal_version == submittal_version]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if current_only:
            rows = [row for row in rows if row.version == maxima.get(row.review_id)]
        rows.sort(key=lambda row: (row.review_id, row.version))

        total = len(rows)
        page = rows[offset_value: offset_value + limit_value]
        reviews = []
        for row in page:
            wire = self._review_wire(row)
            wire["is_current"] = row.version == maxima.get(row.review_id)
            wire["submittal_is_current"] = submittal_maxima.get(row.submittal_id) == row.submittal_version
            reviews.append(wire)
        return {"reviews": reviews, "total": total, "limit": limit_value, "offset": offset_value}

    @tool
    def get_finish_schedule(
        self,
        finish_schedule_ref: str,
    ) -> dict:
        """Read an architect-owned finish schedule together with its finish designations.

        Read-only. Use this to confirm the schedule cited by a specification package and
        to choose a valid approved_finish_code for an approving submittal review.

        Args:
            finish_schedule_ref: Finish schedule identifier, FS-2026-03 for the opening project.

        Returns:
            The schedule header with assigned_finish_codes and a finish_codes list carrying
            every designation field, or a NOT_FOUND error envelope.
        """
        if not isinstance(finish_schedule_ref, str) or not finish_schedule_ref.strip():
            return _error("INVALID_ARGUMENT", "finish_schedule_ref must be a non-empty string.", "finish_schedule_ref")
        schedule = self.config.finish_schedules.get(finish_schedule_ref)
        if schedule is None:
            return _error(
                "NOT_FOUND",
                f"No finish schedule matches the requested reference; known references are "
                f"{sorted(self.config.finish_schedules)}.",
                "finish_schedule_ref",
            )
        codes = []
        seen = []
        for code in schedule.assigned_finish_codes:
            if code in seen:
                continue
            seen.append(code)
            row = self.config.finish_codes.get(code)
            if row is not None:
                codes.append(
                    {
                        "finish_code": row.finish_code,
                        "finish_schedule_ref": row.finish_schedule_ref,
                        "description": row.description,
                        "grade": row.grade,
                        "color": row.color,
                        "sheen": row.sheen,
                        "surface_effect": row.surface_effect,
                        "awi_system": row.awi_system,
                        "owner_firm_id": row.owner_firm_id,
                    }
                )
        for code in sorted(self.config.finish_codes):
            row = self.config.finish_codes[code]
            if row.finish_schedule_ref != schedule.finish_schedule_ref or code in seen:
                continue
            codes.append(
                {
                    "finish_code": row.finish_code,
                    "finish_schedule_ref": row.finish_schedule_ref,
                    "description": row.description,
                    "grade": row.grade,
                    "color": row.color,
                    "sheen": row.sheen,
                    "surface_effect": row.surface_effect,
                    "awi_system": row.awi_system,
                    "owner_firm_id": row.owner_firm_id,
                }
            )
        return {
            "finish_schedule_ref": schedule.finish_schedule_ref,
            "opportunity_id": schedule.opportunity_id,
            "project_name": schedule.project_name,
            "issue_date": schedule.issue_date,
            "scope_description": schedule.scope_description,
            "assigned_finish_codes": list(schedule.assigned_finish_codes),
            "finish_codes": codes,
        }

    @tool
    def get_project_reference(
        self,
        opportunity_id: str,
    ) -> dict:
        """Read the shared project reference used to validate specification-package inputs.

        Read-only. Returns the account, project name, site address and architect firm for
        the opportunity.

        Args:
            opportunity_id: Shared opportunity identifier, OPP-2026-0017 for the opening project.

        Returns:
            The project reference object, or a NOT_FOUND error envelope listing known opportunities.
        """
        if not isinstance(opportunity_id, str) or not opportunity_id.strip():
            return _error("INVALID_ARGUMENT", "opportunity_id must be a non-empty string.", "opportunity_id")
        project = self.config.project_contexts.get(opportunity_id)
        if project is None:
            return _error(
                "NOT_FOUND",
                f"No project reference matches the requested opportunity_id; "
                f"known opportunities are {sorted(self.config.project_contexts)}.",
                "opportunity_id",
            )
        return {
            "opportunity_id": project.opportunity_id,
            "account_id": project.account_id,
            "account_name": project.account_name,
            "project_name": project.project_name,
            "site_address": project.site_address,
            "architect_firm_id": project.architect_firm_id,
        }

    # -- paging helpers ---------------------------------------------------

    @staticmethod
    def _check_paging(limit, offset) -> Optional[dict]:
        if limit is not None and (not _is_int(limit) or limit < 1):
            return _invalid_filter("limit must be an integer of at least 1.", "limit")
        if offset is not None and (not _is_int(offset) or offset < 0):
            return _invalid_filter("offset must be a non-negative integer.", "offset")
        return None

    @staticmethod
    def _paging_values(limit, offset) -> tuple:
        limit_value = 50 if limit is None else limit
        offset_value = 0 if offset is None else offset
        return limit_value, offset_value


TOOL_CLASS = GlacierDesignStudio
