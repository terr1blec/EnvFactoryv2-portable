"""Cherokee THPO consultation desk for the CumberlandCultureReview ecosystem.

Tribal historic preservation office desk: imports versioned Cumberland CRM
consultation packages, records tribal review of the exact package version
received, and exports versioned CONCUR / OBJECT / NO_COMMENT concurrences with
conditions. It does not survey, analyze samples, or issue SHPO determinations.
"""

from datetime import date, datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

EASTERN = ZoneInfo("America/New_York")

CONSULTATION_TYPES = (
    "SURVEY_NOTIFICATION",
    "ELIGIBILITY",
    "DATA_RECOVERY",
    "MONITORING",
)
PACKAGE_STATUSES = ("ISSUED", "WITHDRAWN")
TRIBAL_RESPONSES = ("CONCUR", "OBJECT", "NO_COMMENT")
CONCURRENCE_STATUSES = ("FINAL", "CORRECTED", "WITHDRAWN")
REVIEW_STATUSES = ("ACTIVE", "VOID")
REFERENCE_TYPES = ("PROJECT", "SITE", "FACILITY")

ConsultationType = Literal[
    "SURVEY_NOTIFICATION", "ELIGIBILITY", "DATA_RECOVERY", "MONITORING"
]
PackageStatus = Literal["ISSUED", "WITHDRAWN"]
TribalResponse = Literal["CONCUR", "OBJECT", "NO_COMMENT"]
ConcurrenceStatus = Literal["FINAL", "CORRECTED", "WITHDRAWN"]
ReviewStatus = Literal["ACTIVE", "VOID"]
ReferenceType = Literal["PROJECT", "SITE", "FACILITY"]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled, non-writing refusal carrying the sketch's error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def body(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


def _valid_date(value: str, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date string")
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date string")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a valid calendar date in YYYY-MM-DD form")
    return value


def _to_datetime(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _ny_date(value: str) -> date:
    return _to_datetime(value).astimezone(EASTERN).date()


def _package_key(consultation_id: str, version: int) -> str:
    return f"{consultation_id}#v{version}"


def _concurrence_key(concurrence_id: str, version: int) -> str:
    return f"{concurrence_id}#v{version}"


def _seed_references() -> Dict[str, "SharedReference"]:
    rows = [
        SharedReference(
            reference_id="PROJECT-TNP-138KV-2026-03",
            reference_type="PROJECT",
            display_name="Cumberland Plateau 138-kV Transmission Project",
        ),
        SharedReference(
            reference_id="SITE-SC-142",
            reference_type="SITE",
            display_name="Rock Shelter 142",
        ),
        SharedReference(
            reference_id="FAC-THPO-04",
            reference_type="FACILITY",
            display_name="Cherokee THPO",
        ),
    ]
    return {row.reference_id: row for row in rows}


def _seed_review_scopes() -> Dict[str, "ReviewScope"]:
    rows = [
        ReviewScope(
            consultation_type="SURVEY_NOTIFICATION",
            review_scope=(
                "acknowledgement and records review (tribal records and landscape "
                "context, no NRHP conclusion)"
            ),
        ),
        ReviewScope(
            consultation_type="ELIGIBILITY",
            review_scope=(
                "site-eligibility and cultural-significance review (tribal "
                "knowledge input, no NRHP conclusion)"
            ),
        ),
        ReviewScope(
            consultation_type="DATA_RECOVERY",
            review_scope=(
                "treatment and data-recovery-plan review (tribal knowledge input, "
                "no fieldwork or curation authority)"
            ),
        ),
        ReviewScope(
            consultation_type="MONITORING",
            review_scope=(
                "monitor-presence and condition review (tribal knowledge input, no "
                "construction supervision authority)"
            ),
        ),
    ]
    return {row.consultation_type: row for row in rows}


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class SharedReference(BaseModel):
    reference_id: str = Field(
        description="Exact shared reference ID, such as PROJECT-TNP-138KV-2026-03."
    )
    reference_type: ReferenceType = Field(
        description="One of PROJECT, SITE, FACILITY."
    )
    display_name: str = Field(description="Exact shared display name.")


class ReviewScope(BaseModel):
    consultation_type: ConsultationType = Field(
        description="Consultation type this local review discipline applies to."
    )
    review_scope: str = Field(
        description="Internal review discipline label copied onto a tribal review."
    )


class ConsultationPackage(BaseModel):
    package_key: str = Field(
        description="Local storage key of the form '<consultation_id>#v<version>'."
    )
    consultation_id: str = Field(
        description="Exact CRM consultation business ID; versions group by this ID."
    )
    project_id: str = Field(
        description="Project ID naming a shared PROJECT reference row."
    )
    survey_report_id: str = Field(
        description="External CRM survey-report identity, retained verbatim."
    )
    survey_report_version: int = Field(
        ge=1, description="External survey-report version, integer >= 1."
    )
    site_id: Optional[str] = Field(
        default=None,
        description=(
            "Site ID for a site-specific consultation, or null for a project-wide "
            "package."
        ),
    )
    consultation_type: ConsultationType = Field(
        description="One of SURVEY_NOTIFICATION, ELIGIBILITY, DATA_RECOVERY, MONITORING."
    )
    requested_response_by: str = Field(
        description="America/New_York calendar date (YYYY-MM-DD) set by CRM."
    )
    version: int = Field(
        ge=1,
        description="Package version; the highest version for a consultation_id is current.",
    )
    status: PackageStatus = Field(description="ISSUED or WITHDRAWN.")
    received_at: str = Field(
        description="Local timezone-aware ISO 8601 instant of import."
    )

    @field_validator("requested_response_by")
    @classmethod
    def _check_requested_response_by(cls, value: str) -> str:
        return _valid_date(value, "requested_response_by")


class TribalReview(BaseModel):
    review_id: str = Field(description="Local review ID allocated by this desk.")
    consultation_id: str = Field(description="Exact received package business ID.")
    consultation_version: int = Field(
        ge=1, description="Exact package version reviewed."
    )
    reviewed_on: str = Field(
        description="America/New_York calendar date (YYYY-MM-DD) of the review."
    )
    review_scope: str = Field(
        description="Review discipline copied from the ReviewScope row for the package type."
    )
    tribal_knowledge_note: str = Field(
        description="Note of tribal knowledge considered; stored exactly."
    )
    concerns: Optional[str] = Field(
        default=None, description="Tribal concerns, or null when none were recorded."
    )
    status: ReviewStatus = Field(description="ACTIVE or VOID.")
    created_at: str = Field(
        description="Local timezone-aware ISO 8601 instant the review was recorded."
    )

    @field_validator("reviewed_on")
    @classmethod
    def _check_reviewed_on(cls, value: str) -> str:
        return _valid_date(value, "reviewed_on")


class TribalConcurrence(BaseModel):
    concurrence_key: str = Field(
        description="Local storage key of the form '<concurrence_id>#v<version>'."
    )
    concurrence_id: str = Field(
        description="Business ID for the concurrence; versions group by this ID."
    )
    consultation_id: str = Field(description="Exact package ID answered.")
    consultation_version: int = Field(
        ge=1, description="Exact package version answered."
    )
    project_id: str = Field(
        description="Project ID derived from the consultation package."
    )
    response: TribalResponse = Field(description="CONCUR, OBJECT or NO_COMMENT.")
    conditions: Optional[str] = Field(
        default=None,
        description="Null means no conditions; otherwise the exact condition text.",
    )
    version: int = Field(
        ge=1,
        description="Concurrence version; the highest version for a concurrence_id is current.",
    )
    status: ConcurrenceStatus = Field(description="FINAL, CORRECTED or WITHDRAWN.")
    exported_at: str = Field(
        description="Local timezone-aware ISO 8601 instant of export; not part of the wire."
    )
    review_id: Optional[str] = Field(
        default=None,
        description="Authorizing TribalReview for FINAL/CORRECTED; null for WITHDRAWN.",
    )


class CherokeeTHPOState(BaseModel):
    current_time: str = Field(
        default="2026-04-06T13:00:00+00:00",
        description="Current timezone-aware ISO 8601 instant; tools read now from here.",
    )
    consultation_packages: Dict[str, ConsultationPackage] = Field(
        default_factory=dict,
        description="Received consultation-package versions keyed by package_key.",
    )
    tribal_reviews: Dict[str, TribalReview] = Field(
        default_factory=dict,
        description="Recorded tribal reviews keyed by review_id.",
    )
    tribal_concurrences: Dict[str, TribalConcurrence] = Field(
        default_factory=dict,
        description="Exported concurrence versions keyed by concurrence_key.",
    )
    shared_references: Dict[str, SharedReference] = Field(
        default_factory=_seed_references,
        description="Stable shared project, site and facility rows keyed by reference_id.",
    )
    review_scopes: Dict[str, ReviewScope] = Field(
        default_factory=_seed_review_scopes,
        description="Local review-scope catalog keyed by consultation_type.",
    )
    review_seq: int = Field(
        default=0, ge=0, description="Last issued tribal review number."
    )


AUTHORING_POLICY = {
    "seed": [
        "/shared_references",
        "/review_scopes",
        "/consultation_packages",
        "/tribal_reviews",
        "/tribal_concurrences",
        "/review_seq",
    ],
    "advance": [
        "/consultation_packages",
        "/tribal_reviews",
        "/tribal_concurrences",
    ],
    "protected": [
        "/current_time",
        "/consultation_packages/*/package_key",
        "/consultation_packages/*/consultation_id",
        "/consultation_packages/*/version",
        "/tribal_reviews/*/review_id",
        "/tribal_concurrences/*/concurrence_key",
        "/tribal_concurrences/*/concurrence_id",
        "/tribal_concurrences/*/version",
    ],
    "collections": {
        "/consultation_packages": {"key": "package_key"},
        "/tribal_reviews": {
            "key": "review_id",
            "counter": "/review_seq",
            "counter_prefix": "THPO-REV-2026-",
        },
        "/tribal_concurrences": {"key": "concurrence_key"},
        "/shared_references": {"key": "reference_id"},
        "/review_scopes": {"key": "consultation_type"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate cross-record domain invariants after a Seed/Advance write."""
    references = after.get("shared_references") or {}
    projects = {
        ref_id
        for ref_id, row in references.items()
        if isinstance(row, dict) and row.get("reference_type") == "PROJECT"
    }
    packages = after.get("consultation_packages") or {}
    reviews = after.get("tribal_reviews") or {}
    concurrences = after.get("tribal_concurrences") or {}
    scopes = after.get("review_scopes") or {}

    packages_by_id_version: Dict[tuple, dict] = {}
    for key, pkg in packages.items():
        if not isinstance(pkg, dict):
            raise ValueError(f"consultation_packages[{key!r}] must be an object.")
        consultation_id = pkg.get("consultation_id")
        version = pkg.get("version")
        expected_key = _package_key(consultation_id, version)
        if key != expected_key:
            raise ValueError(
                f"consultation_packages[{key!r}] must be stored under "
                f"{expected_key!r} (field package_key)."
            )
        if pkg.get("project_id") not in projects:
            raise ValueError(
                f"consultation package {consultation_id} version {version} field "
                f"project_id: {pkg.get('project_id')!r} does not match any PROJECT row; "
                f"accepted values are {sorted(projects)}."
            )
        packages_by_id_version[(consultation_id, version)] = pkg

    for key, review in reviews.items():
        if not isinstance(review, dict):
            raise ValueError(f"tribal_reviews[{key!r}] must be an object.")
        if key != review.get("review_id"):
            raise ValueError(
                f"tribal_reviews[{key!r}] must be keyed by its review_id "
                f"({review.get('review_id')!r})."
            )
        package = packages_by_id_version.get(
            (review.get("consultation_id"), review.get("consultation_version"))
        )
        if package is None:
            raise ValueError(
                f"tribal review {review.get('review_id')} field consultation_version: "
                f"package {review.get('consultation_id')} version "
                f"{review.get('consultation_version')} has not been imported; import it "
                f"before recording the review."
            )
        scope_row = scopes.get(package.get("consultation_type")) or {}
        expected_scope = scope_row.get("review_scope")
        if expected_scope and review.get("review_scope") != expected_scope:
            raise ValueError(
                f"tribal review {review.get('review_id')} field review_scope: "
                f"{review.get('review_scope')!r} must equal the ReviewScope value for "
                f"{package.get('consultation_type')}: {expected_scope!r}."
            )

    current_by_concurrence: Dict[str, dict] = {}
    for key, concurrence in concurrences.items():
        if not isinstance(concurrence, dict):
            raise ValueError(f"tribal_concurrences[{key!r}] must be an object.")
        concurrence_id = concurrence.get("concurrence_id")
        version = concurrence.get("version")
        expected_key = _concurrence_key(concurrence_id, version)
        if key != expected_key:
            raise ValueError(
                f"tribal_concurrences[{key!r}] must be stored under {expected_key!r} "
                f"(field concurrence_key)."
            )
        package = packages_by_id_version.get(
            (concurrence.get("consultation_id"), concurrence.get("consultation_version"))
        )
        if package is None:
            raise ValueError(
                f"tribal concurrence {concurrence_id} version {version} field "
                f"consultation_version: package {concurrence.get('consultation_id')} "
                f"version {concurrence.get('consultation_version')} has not been "
                f"imported; import it before exporting the concurrence."
            )
        if concurrence.get("project_id") != package.get("project_id"):
            raise ValueError(
                f"tribal concurrence {concurrence_id} version {version} field "
                f"project_id: {concurrence.get('project_id')!r} must equal the "
                f"consultation package project_id "
                f"{package.get('project_id')!r}."
            )
        if concurrence.get("status") == "WITHDRAWN":
            if concurrence.get("review_id") is not None:
                raise ValueError(
                    f"tribal concurrence {concurrence_id} version {version} field "
                    f"review_id must be null for status WITHDRAWN."
                )
        else:
            review_id = concurrence.get("review_id")
            if review_id not in reviews:
                raise ValueError(
                    f"tribal concurrence {concurrence_id} version {version} field "
                    f"review_id: {review_id!r} does not name a recorded tribal review; "
                    f"accepted values are {sorted(reviews)}."
                )
        holder = current_by_concurrence.get(concurrence_id)
        if holder is None or version > holder.get("version"):
            current_by_concurrence[concurrence_id] = concurrence

    answered: Dict[tuple, str] = {}
    for concurrence in current_by_concurrence.values():
        if concurrence.get("status") == "WITHDRAWN":
            continue
        target = (
            concurrence.get("consultation_id"),
            concurrence.get("consultation_version"),
        )
        owner = answered.get(target)
        if owner is not None and owner != concurrence.get("concurrence_id"):
            raise ValueError(
                f"tribal concurrence {concurrence.get('concurrence_id')} answers "
                f"consultation {target[0]} version {target[1]}, which is already "
                f"answered by concurrence {owner}; correct that concurrence instead."
            )
        answered[target] = concurrence.get("concurrence_id")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class CherokeeTHPO:
    """Cherokee THPO tribal consultation desk."""

    def __init__(self, config: dict):
        self.config = CherokeeTHPOState(**config)

    # -- validation helpers ------------------------------------------------

    def _require_str(self, value, field: str) -> str:
        if not isinstance(value, str):
            raise _Refusal("INVALID_FIELD", f"{field} must be a string.", field)
        return value

    def _require_id(self, value, field: str) -> str:
        text = self._require_str(value, field)
        if text == "":
            raise _Refusal("INVALID_FIELD", f"{field} must be a non-empty string.", field)
        return text

    def _require_non_empty_text(self, value, field: str) -> str:
        text = self._require_str(value, field)
        if text.strip() == "":
            raise _Refusal("INVALID_FIELD", f"{field} must be a non-empty string.", field)
        return text

    def _require_int(self, value, field: str, minimum: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("INVALID_FIELD", f"{field} must be an integer.", field)
        if value < minimum:
            raise _Refusal(
                "INVALID_FIELD", f"{field} must be an integer >= {minimum}.", field
            )
        return value

    def _require_bool(self, value, field: str) -> bool:
        if not isinstance(value, bool):
            raise _Refusal("INVALID_FIELD", f"{field} must be a boolean.", field)
        return value

    def _require_enum(self, value, allowed: tuple, field: str) -> str:
        if not isinstance(value, str) or value not in allowed:
            raise _Refusal(
                "INVALID_FIELD",
                f"{field} must be one of {', '.join(allowed)}.",
                field,
            )
        return value

    def _parse_date(self, value, field: str) -> date:
        try:
            return date.fromisoformat(_valid_date(value, field))
        except ValueError as exc:
            raise _Refusal("INVALID_FIELD", str(exc), field)

    def _check_paging(self, limit, offset) -> None:
        self._require_int(limit, "limit", 1)
        if limit > 200:
            raise _Refusal("INVALID_FIELD", "limit must be between 1 and 200.", "limit")
        self._require_int(offset, "offset", 0)

    def _require_conditions(self, value, response: str) -> Optional[str]:
        if value is None:
            return None
        text = self._require_str(value, "conditions")
        if text.strip() == "":
            raise _Refusal(
                "INVALID_FIELD",
                "conditions must be a non-empty string, or null when there are no "
                "conditions.",
                "conditions",
            )
        if response == "NO_COMMENT":
            raise _Refusal(
                "INVALID_FIELD",
                "a NO_COMMENT concurrence carries no conditions; pass conditions as "
                "null.",
                "conditions",
            )
        return text

    # -- state lookups -----------------------------------------------------

    def _packages_for(self, consultation_id: str) -> List[ConsultationPackage]:
        return [
            pkg
            for pkg in self.config.consultation_packages.values()
            if pkg.consultation_id == consultation_id
        ]

    def _current_package(self, consultation_id: str) -> Optional[ConsultationPackage]:
        rows = self._packages_for(consultation_id)
        if not rows:
            return None
        return max(rows, key=lambda pkg: pkg.version)

    def _package_row(
        self, consultation_id: str, version: int
    ) -> Optional[ConsultationPackage]:
        return self.config.consultation_packages.get(
            _package_key(consultation_id, version)
        )

    def _is_current_package(self, pkg: ConsultationPackage) -> bool:
        current = self._current_package(pkg.consultation_id)
        return current is not None and current.version == pkg.version

    def _concurrences_for(self, concurrence_id: str) -> List[TribalConcurrence]:
        return [
            cc
            for cc in self.config.tribal_concurrences.values()
            if cc.concurrence_id == concurrence_id
        ]

    def _current_concurrences(self) -> Dict[str, TribalConcurrence]:
        current: Dict[str, TribalConcurrence] = {}
        for cc in self.config.tribal_concurrences.values():
            holder = current.get(cc.concurrence_id)
            if holder is None or cc.version > holder.version:
                current[cc.concurrence_id] = cc
        return current

    def _reviews_for(self, consultation_id: str, version: int) -> List[TribalReview]:
        return [
            review
            for review in self.config.tribal_reviews.values()
            if review.consultation_id == consultation_id
            and review.consultation_version == version
        ]

    def _latest_active_review(
        self, consultation_id: str, version: int
    ) -> Optional[TribalReview]:
        rows = [
            review
            for review in self._reviews_for(consultation_id, version)
            if review.status == "ACTIVE"
        ]
        if not rows:
            return None
        rows.sort(key=lambda review: (_to_datetime(review.created_at), review.review_id))
        return rows[-1]

    def _has_concurrence_for(self, consultation_id: str, version: int) -> bool:
        return any(
            cc.consultation_id == consultation_id and cc.consultation_version == version
            for cc in self.config.tribal_concurrences.values()
        )

    def _processing_state(self, pkg: ConsultationPackage) -> str:
        if pkg.status == "WITHDRAWN":
            return "WITHDRAWN"
        if self._has_concurrence_for(pkg.consultation_id, pkg.version):
            return "RESPONDED"
        active = [
            review
            for review in self._reviews_for(pkg.consultation_id, pkg.version)
            if review.status == "ACTIVE"
        ]
        if active:
            return "IN_REVIEW"
        return "UNPROCESSED"

    def _overdue(self, pkg: ConsultationPackage) -> bool:
        if not self._is_current_package(pkg) or pkg.status != "ISSUED":
            return False
        today = _ny_date(self.config.current_time)
        if today <= date.fromisoformat(pkg.requested_response_by):
            return False
        for concurrence in self._current_concurrences().values():
            if concurrence.status == "WITHDRAWN":
                continue
            if (
                concurrence.consultation_id == pkg.consultation_id
                and concurrence.consultation_version == pkg.version
            ):
                return False
        return True

    def _is_stale(self, concurrence: TribalConcurrence) -> bool:
        current = self._current_package(concurrence.consultation_id)
        if current is None:
            return True
        if current.status == "WITHDRAWN":
            return True
        return current.version != concurrence.consultation_version

    # -- serializers -------------------------------------------------------

    def _package_view(self, pkg: ConsultationPackage) -> dict:
        return {
            "consultation_id": pkg.consultation_id,
            "project_id": pkg.project_id,
            "survey_report_id": pkg.survey_report_id,
            "survey_report_version": pkg.survey_report_version,
            "site_id": pkg.site_id,
            "consultation_type": pkg.consultation_type,
            "requested_response_by": pkg.requested_response_by,
            "version": pkg.version,
            "status": pkg.status,
            "received_at": pkg.received_at,
            "is_current": self._is_current_package(pkg),
            "processing_state": self._processing_state(pkg),
            "overdue": self._overdue(pkg),
        }

    def _review_view(self, review: TribalReview) -> dict:
        return {
            "review_id": review.review_id,
            "consultation_id": review.consultation_id,
            "consultation_version": review.consultation_version,
            "reviewed_on": review.reviewed_on,
            "review_scope": review.review_scope,
            "tribal_knowledge_note": review.tribal_knowledge_note,
            "concerns": review.concerns,
            "status": review.status,
            "created_at": review.created_at,
        }

    def _wire_view(self, concurrence: TribalConcurrence) -> dict:
        return {
            "concurrence_id": concurrence.concurrence_id,
            "consultation_id": concurrence.consultation_id,
            "consultation_version": concurrence.consultation_version,
            "project_id": concurrence.project_id,
            "response": concurrence.response,
            "conditions": concurrence.conditions,
            "version": concurrence.version,
            "status": concurrence.status,
        }

    def _concurrence_view(self, concurrence: TribalConcurrence) -> dict:
        view = self._wire_view(concurrence)
        view["exported_at"] = concurrence.exported_at
        view["is_current"] = (
            self._current_concurrences().get(concurrence.concurrence_id) is not None
            and self._current_concurrences()[concurrence.concurrence_id].version
            == concurrence.version
        )
        view["is_stale"] = self._is_stale(concurrence)
        view["authorizing_review_id"] = (
            concurrence.review_id if concurrence.status != "WITHDRAWN" else None
        )
        return view

    def _require_current_issued_package(
        self, consultation_id: str, version: int
    ) -> ConsultationPackage:
        row = self._package_row(consultation_id, version)
        if row is None:
            if not self._packages_for(consultation_id):
                raise _Refusal(
                    "PACKAGE_NOT_FOUND",
                    f"No consultation package {consultation_id} has been imported; "
                    f"import the CRM wire with import_consultation_package first.",
                    "consultation_id",
                )
            raise _Refusal(
                "NOT_CURRENT",
                f"Consultation version {version} has not been imported for "
                f"{consultation_id}.",
                "consultation_version",
            )
        current = self._current_package(consultation_id)
        if current is None or current.version != version:
            current_version = current.version if current is not None else "none"
            raise _Refusal(
                "NOT_CURRENT",
                f"Consultation version {version} is not the current version for "
                f"{consultation_id}; the current version is {current_version}.",
                "consultation_version",
            )
        if row.status != "ISSUED":
            raise _Refusal(
                "PACKAGE_WITHDRAWN",
                f"Current consultation version {version} for {consultation_id} has "
                f"status WITHDRAWN; no new concurrence or correction may be issued "
                f"for it.",
                "consultation_version",
            )
        return row

    def _ensure_no_other_concurrence(
        self, consultation_id: str, version: int, concurrence_id: str
    ) -> None:
        for other in self._current_concurrences().values():
            if other.concurrence_id == concurrence_id:
                continue
            if other.status == "WITHDRAWN":
                continue
            if (
                other.consultation_id == consultation_id
                and other.consultation_version == version
            ):
                raise _Refusal(
                    "CONCURRENCE_EXISTS",
                    f"Concurrence {other.concurrence_id} version {other.version} "
                    f"already answers consultation {consultation_id} version "
                    f"{version}; correct that concurrence instead of issuing another.",
                    "consultation_version",
                )

    # -- tools -------------------------------------------------------------

    @tool
    def import_consultation_package(
        self,
        consultation_id: str,
        project_id: str,
        survey_report_id: str,
        survey_report_version: int,
        site_id: Optional[str],
        consultation_type: Literal[
            "SURVEY_NOTIFICATION", "ELIGIBILITY", "DATA_RECOVERY", "MONITORING"
        ],
        requested_response_by: Annotated[
            str, Field(json_schema_extra={"format": "date"})
        ],
        version: int,
        status: Literal["ISSUED", "WITHDRAWN"],
    ) -> dict:
        """Import one Cumberland CRM consultation-package wire version verbatim.

        A version strictly higher than the stored current version for the same
        consultation_id is accepted, even if not contiguous; prior versions stay
        readable and nothing is sent back to CRM. The cited survey_report_id and
        survey_report_version are retained as external references and need not exist
        locally.

        Args:
            consultation_id: Exact CRM consultation business ID; versions group by it.
            project_id: Project ID; must match a PROJECT row from list_reference_data.
            survey_report_id: External CRM survey-report identity, stored verbatim.
            survey_report_version: External survey-report version, integer >= 1.
            site_id: Site ID for a site-specific package, or null for a project-wide
                package; non-null values need not match a local SITE row.
            consultation_type: SURVEY_NOTIFICATION, ELIGIBILITY, DATA_RECOVERY or
                MONITORING.
            requested_response_by: America/New_York calendar date (YYYY-MM-DD) set by
                CRM; used only for the overdue indicator.
            version: Package version, integer >= 1; must exceed the stored current
                version.
            status: ISSUED or WITHDRAWN.

        Returns:
            The stored version with received_at, is_current, processing_state and
            overdue; DUPLICATE_IMPORT, VERSION_CONFLICT, STALE_VERSION or INVALID_FIELD
            refusals write nothing.
        """
        try:
            consultation_id = self._require_id(consultation_id, "consultation_id")
            project_id = self._require_id(project_id, "project_id")
            survey_report_id = self._require_id(survey_report_id, "survey_report_id")
            survey_report_version = self._require_int(
                survey_report_version, "survey_report_version", 1
            )
            if site_id is not None:
                site_id = self._require_id(site_id, "site_id")
            consultation_type = self._require_enum(
                consultation_type, CONSULTATION_TYPES, "consultation_type"
            )
            self._parse_date(requested_response_by, "requested_response_by")
            version = self._require_int(version, "version", 1)
            status = self._require_enum(status, PACKAGE_STATUSES, "status")

            projects = {
                reference_id
                for reference_id, row in self.config.shared_references.items()
                if row.reference_type == "PROJECT"
            }
            if project_id not in projects:
                raise _Refusal(
                    "INVALID_FIELD",
                    f"project_id {project_id!r} does not match any PROJECT row; "
                    f"accepted values are {sorted(projects)}.",
                    "project_id",
                )

            existing = self._package_row(consultation_id, version)
            if existing is not None:
                same_payload = (
                    existing.project_id == project_id
                    and existing.survey_report_id == survey_report_id
                    and existing.survey_report_version == survey_report_version
                    and existing.site_id == site_id
                    and existing.consultation_type == consultation_type
                    and existing.requested_response_by == requested_response_by
                    and existing.status == status
                )
                if same_payload:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Consultation package {consultation_id} version {version} has "
                        f"already been imported.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Consultation package {consultation_id} version {version} already "
                    f"exists with different wire values; a correction must use a higher "
                    f"version.",
                    "version",
                )

            current = self._current_package(consultation_id)
            if current is not None and version <= current.version:
                raise _Refusal(
                    "STALE_VERSION",
                    f"Consultation package {consultation_id} version {version} is not "
                    f"newer than the current version {current.version}; import a higher "
                    f"version.",
                    "version",
                )

            record = ConsultationPackage(
                package_key=_package_key(consultation_id, version),
                consultation_id=consultation_id,
                project_id=project_id,
                survey_report_id=survey_report_id,
                survey_report_version=survey_report_version,
                site_id=site_id,
                consultation_type=consultation_type,
                requested_response_by=requested_response_by,
                version=version,
                status=status,
                received_at=self.config.current_time,
            )
            self.config.consultation_packages[record.package_key] = record
            return self._package_view(record)
        except _Refusal as refusal:
            return refusal.body()

    @tool
    def list_consultation_packages(
        self,
        consultation_id: Optional[str] = None,
        project_id: Optional[str] = None,
        site_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received consultation-package versions with currentness and review state.

        Returns every wire value plus received_at, is_current, processing_state
        (UNPROCESSED, IN_REVIEW, RESPONDED or WITHDRAWN) and overdue, which is true only
        for the current ISSUED version when today in America/New_York is past
        requested_response_by and no current non-withdrawn concurrence answers it.
        Overdue never blocks review or export.

        Args:
            consultation_id: Exact consultation ID filter; omit for all.
            project_id: Exact project ID filter; omit for all.
            site_id: Exact non-null site ID filter; omit for all packages.
            version: Exact package version filter; omit for all versions.
            current_only: If true, return only the highest version per consultation_id.
            limit: Page size, 1-200.
            offset: Zero-based page offset.

        Returns:
            {items, total, limit, offset} ordered by consultation_id then version; each
            item is one package version usable as input to record_tribal_review and
            export_tribal_concurrence.
        """
        try:
            self._check_paging(limit, offset)
            current_only = self._require_bool(current_only, "current_only")
            if consultation_id is not None:
                consultation_id = self._require_str(consultation_id, "consultation_id")
            if project_id is not None:
                project_id = self._require_str(project_id, "project_id")
            if site_id is not None:
                site_id = self._require_str(site_id, "site_id")
            if version is not None:
                version = self._require_int(version, "version", 1)

            rows = list(self.config.consultation_packages.values())
            if consultation_id is not None:
                rows = [pkg for pkg in rows if pkg.consultation_id == consultation_id]
            if project_id is not None:
                rows = [pkg for pkg in rows if pkg.project_id == project_id]
            if site_id is not None:
                rows = [pkg for pkg in rows if pkg.site_id == site_id]
            if version is not None:
                rows = [pkg for pkg in rows if pkg.version == version]
            if current_only:
                rows = [pkg for pkg in rows if self._is_current_package(pkg)]
            rows.sort(key=lambda pkg: (pkg.consultation_id, pkg.version))

            return {
                "items": [self._package_view(pkg) for pkg in rows[offset : offset + limit]],
                "total": len(rows),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.body()

    @tool
    def record_tribal_review(
        self,
        consultation_id: str,
        consultation_version: int,
        reviewed_on: Annotated[str, Field(json_schema_extra={"format": "date"})],
        tribal_knowledge_note: str,
        concerns: Optional[str] = None,
    ) -> dict:
        """Record the tribe's review of one exact current consultation package version.

        The named package version must be the highest received version for its
        consultation_id and have status ISSUED. reviewed_on must not be after today in
        America/New_York and not before the package receipt date. review_scope is taken
        from the review-scope catalog for the package consultation type. The review is
        local authorizing evidence: it does not modify the package or notify CRM.

        Args:
            consultation_id: Exact received package business ID.
            consultation_version: Exact package version reviewed; must be current and
                ISSUED.
            reviewed_on: America/New_York calendar date (YYYY-MM-DD) of the review.
            tribal_knowledge_note: Non-empty note of tribal knowledge considered;
                stored exactly.
            concerns: Optional tribal concerns; null when none, otherwise non-empty and
                stored exactly.

        Returns:
            The review record with review_id, review_scope, status ACTIVE and created_at;
            pass review_id to void_tribal_review, and the latest ACTIVE review for a
            version authorizes export_tribal_concurrence.
        """
        try:
            consultation_id = self._require_id(consultation_id, "consultation_id")
            consultation_version = self._require_int(
                consultation_version, "consultation_version", 1
            )
            reviewed_on_date = self._parse_date(reviewed_on, "reviewed_on")
            tribal_knowledge_note = self._require_non_empty_text(
                tribal_knowledge_note, "tribal_knowledge_note"
            )
            if concerns is not None:
                concerns = self._require_non_empty_text(concerns, "concerns")

            pkg = self._package_row(consultation_id, consultation_version)
            if pkg is None:
                if not self._packages_for(consultation_id):
                    raise _Refusal(
                        "PACKAGE_NOT_FOUND",
                        f"No consultation package {consultation_id} has been imported; "
                        f"import the CRM wire with import_consultation_package first.",
                        "consultation_id",
                    )
                raise _Refusal(
                    "NOT_CURRENT",
                    f"Consultation version {consultation_version} has not been imported "
                    f"for {consultation_id}.",
                    "consultation_version",
                )
            current = self._current_package(consultation_id)
            if current is None or current.version != consultation_version:
                current_version = current.version if current is not None else "none"
                raise _Refusal(
                    "NOT_CURRENT",
                    f"Consultation version {consultation_version} is not the current "
                    f"ISSUED version for {consultation_id}; the current version is "
                    f"{current_version}.",
                    "consultation_version",
                )
            if pkg.status != "ISSUED":
                raise _Refusal(
                    "PACKAGE_WITHDRAWN",
                    f"Current consultation version {consultation_version} for "
                    f"{consultation_id} has status WITHDRAWN; no review may be recorded "
                    f"for it.",
                    "consultation_version",
                )

            today = _ny_date(self.config.current_time)
            if reviewed_on_date > today:
                raise _Refusal(
                    "INVALID_FIELD",
                    f"reviewed_on {reviewed_on} is after today "
                    f"({today.isoformat()}) in America/New_York; a review cannot be "
                    f"future-dated.",
                    "reviewed_on",
                )
            received_on = _ny_date(pkg.received_at)
            if reviewed_on_date < received_on:
                raise _Refusal(
                    "INVALID_FIELD",
                    f"reviewed_on {reviewed_on} is before the package receipt date "
                    f"{received_on.isoformat()}; the review cannot predate the package.",
                    "reviewed_on",
                )

            scope_row = self.config.review_scopes.get(pkg.consultation_type)
            if scope_row is None:
                raise _Refusal(
                    "REFERENCE_MISSING",
                    f"No review-scope row exists for consultation type "
                    f"{pkg.consultation_type}.",
                    "consultation_id",
                )

            seq = self.config.review_seq
            while True:
                seq += 1
                review_id = f"THPO-REV-2026-{seq:04d}"
                if review_id not in self.config.tribal_reviews:
                    break

            review = TribalReview(
                review_id=review_id,
                consultation_id=consultation_id,
                consultation_version=consultation_version,
                reviewed_on=reviewed_on,
                review_scope=scope_row.review_scope,
                tribal_knowledge_note=tribal_knowledge_note,
                concerns=concerns,
                status="ACTIVE",
                created_at=self.config.current_time,
            )
            self.config.review_seq = seq
            self.config.tribal_reviews[review.review_id] = review
            return self._review_view(review)
        except _Refusal as refusal:
            return refusal.body()

    @tool
    def list_tribal_reviews(
        self,
        consultation_id: Optional[str] = None,
        consultation_version: Optional[int] = None,
        status: Optional[Literal["ACTIVE", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List recorded tribal reviews with their authorizing status.

        Args:
            consultation_id: Exact consultation ID filter; omit for all.
            consultation_version: Exact consultation version filter; omit for all.
            status: ACTIVE or VOID filter; omit for both.
            limit: Page size, 1-200.
            offset: Zero-based page offset.

        Returns:
            {items, total, limit, offset} ordered by created_at descending then
            review_id; each item carries review_id, review_scope, tribal_knowledge_note,
            concerns and status.
        """
        try:
            self._check_paging(limit, offset)
            if consultation_id is not None:
                consultation_id = self._require_str(consultation_id, "consultation_id")
            if consultation_version is not None:
                consultation_version = self._require_int(
                    consultation_version, "consultation_version", 1
                )
            if status is not None:
                status = self._require_enum(status, REVIEW_STATUSES, "status")

            rows = list(self.config.tribal_reviews.values())
            if consultation_id is not None:
                rows = [r for r in rows if r.consultation_id == consultation_id]
            if consultation_version is not None:
                rows = [r for r in rows if r.consultation_version == consultation_version]
            if status is not None:
                rows = [r for r in rows if r.status == status]
            rows.sort(
                key=lambda r: (_to_datetime(r.created_at), r.review_id), reverse=True
            )

            return {
                "items": [self._review_view(r) for r in rows[offset : offset + limit]],
                "total": len(rows),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.body()

    @tool
    def void_tribal_review(self, review_id: str) -> dict:
        """Void an unused tribal review so it cannot authorize a concurrence.

        The review must exist and be ACTIVE. A review linked to any exported
        concurrence version, current or prior, cannot be voided; the row is preserved
        with status VOID rather than deleted.

        Args:
            review_id: Exact review ID returned by record_tribal_review or
                list_tribal_reviews.

        Returns:
            The updated review record with status VOID; REVIEW_IN_USE or NOT_FOUND
            refusals write nothing.
        """
        try:
            review_id = self._require_id(review_id, "review_id")
            review = self.config.tribal_reviews.get(review_id)
            if review is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"No tribal review {review_id} exists.",
                    "review_id",
                )
            if review.status != "ACTIVE":
                raise _Refusal(
                    "INVALID_STATE",
                    f"Tribal review {review_id} has status {review.status}; only an "
                    f"ACTIVE review can be voided.",
                    "review_id",
                )
            for concurrence in self.config.tribal_concurrences.values():
                if concurrence.review_id == review_id:
                    raise _Refusal(
                        "REVIEW_IN_USE",
                        f"Review {review_id} already authorized an exported concurrence "
                        f"and cannot be voided.",
                        "review_id",
                    )

            updated = review.model_copy(update={"status": "VOID"})
            self.config.tribal_reviews[review_id] = updated
            return self._review_view(updated)
        except _Refusal as refusal:
            return refusal.body()

    @tool
    def export_tribal_concurrence(
        self,
        concurrence_id: str,
        consultation_id: str,
        consultation_version: int,
        response: Literal["CONCUR", "OBJECT", "NO_COMMENT"],
        conditions: Optional[str],
        status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
    ) -> dict:
        """Issue, correct or withdraw a versioned TribalConcurrence wire for Cumberland CRM.

        FINAL starts a new concurrence_id at version 1; CORRECTED and WITHDRAWN add a
        higher version of an existing concurrence_id. FINAL and CORRECTED require the
        named consultation version to be the current ISSUED package version, no other
        live concurrence answering it, and an ACTIVE tribal review of that exact
        version; project_id is taken from the package. WITHDRAWN needs no package
        currentness or review and must repeat the current consultation_version,
        response and conditions; it is terminal. A late requested_response_by never
        blocks export.

        Args:
            concurrence_id: Business ID for the concurrence; a new ID starts at version
                1, an existing ID is corrected or withdrawn.
            consultation_id: Exact consultation ID answered; must match the existing
                concurrence on correction or withdrawal.
            consultation_version: Exact consultation version answered; current and
                ISSUED for FINAL/CORRECTED, the current concurrence value for WITHDRAWN.
            response: CONCUR, OBJECT or NO_COMMENT.
            conditions: Null for no conditions, otherwise a non-empty string stored
                exactly; NO_COMMENT and WITHDRAWN require the current values.
            status: FINAL, CORRECTED or WITHDRAWN.

        Returns:
            The exact eight wire keys of the new version: concurrence_id,
            consultation_id, consultation_version, project_id, response, conditions,
            version, status.
        """
        try:
            concurrence_id = self._require_id(concurrence_id, "concurrence_id")
            consultation_id = self._require_id(consultation_id, "consultation_id")
            consultation_version = self._require_int(
                consultation_version, "consultation_version", 1
            )
            response = self._require_enum(response, TRIBAL_RESPONSES, "response")
            status = self._require_enum(status, CONCURRENCE_STATUSES, "status")
            conditions = self._require_conditions(conditions, response)

            existing = self._concurrences_for(concurrence_id)
            current = max(existing, key=lambda cc: cc.version) if existing else None

            if status == "FINAL":
                if existing:
                    raise _Refusal(
                        "CONCURRENCE_EXISTS",
                        f"Concurrence {concurrence_id} already exists at version "
                        f"{current.version}; use status CORRECTED or WITHDRAWN with the "
                        f"existing concurrence_id.",
                        "concurrence_id",
                    )
                pkg = self._require_current_issued_package(
                    consultation_id, consultation_version
                )
                self._ensure_no_other_concurrence(
                    consultation_id, consultation_version, concurrence_id
                )
                review = self._latest_active_review(consultation_id, consultation_version)
                if review is None:
                    raise _Refusal(
                        "REVIEW_REQUIRED",
                        f"No ACTIVE tribal review exists for consultation version "
                        f"{consultation_version}; record one with record_tribal_review "
                        f"first.",
                        "consultation_version",
                    )
                new_version = 1
                project_id = pkg.project_id
                review_id = review.review_id
            elif status == "CORRECTED":
                if current is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"Concurrence {concurrence_id} does not exist; use status FINAL "
                        f"to issue version 1.",
                        "concurrence_id",
                    )
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "CONCURRENCE_WITHDRAWN",
                        f"Concurrence {concurrence_id} version {current.version} is "
                        f"WITHDRAWN and terminal; issue a new concurrence_id instead.",
                        "concurrence_id",
                    )
                if consultation_id != current.consultation_id:
                    raise _Refusal(
                        "CONSULTATION_MISMATCH",
                        f"Concurrence {concurrence_id} answers consultation "
                        f"{current.consultation_id}; a correction must keep "
                        f"consultation_id {current.consultation_id}, and a different "
                        f"consultation needs a new concurrence_id.",
                        "consultation_id",
                    )
                pkg = self._require_current_issued_package(
                    consultation_id, consultation_version
                )
                if pkg.project_id != current.project_id:
                    raise _Refusal(
                        "PROJECT_MISMATCH",
                        f"Consultation {consultation_id} names project {pkg.project_id} "
                        f"but concurrence {concurrence_id} was issued for project "
                        f"{current.project_id}; a different project needs a new "
                        f"concurrence_id.",
                        "consultation_version",
                    )
                self._ensure_no_other_concurrence(
                    consultation_id, consultation_version, concurrence_id
                )
                review = self._latest_active_review(consultation_id, consultation_version)
                if review is None:
                    raise _Refusal(
                        "REVIEW_REQUIRED",
                        f"No ACTIVE tribal review exists for consultation version "
                        f"{consultation_version}; record a new review with "
                        f"record_tribal_review before correcting.",
                        "consultation_version",
                    )
                new_version = max(cc.version for cc in existing) + 1
                project_id = pkg.project_id
                review_id = review.review_id
            else:  # WITHDRAWN
                if current is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"Concurrence {concurrence_id} does not exist; nothing can be "
                        f"withdrawn.",
                        "concurrence_id",
                    )
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "CONCURRENCE_WITHDRAWN",
                        f"Concurrence {concurrence_id} version {current.version} is "
                        f"already WITHDRAWN and terminal.",
                        "concurrence_id",
                    )
                if consultation_id != current.consultation_id:
                    raise _Refusal(
                        "CONSULTATION_MISMATCH",
                        f"Concurrence {concurrence_id} answers consultation "
                        f"{current.consultation_id}; a withdrawal must keep "
                        f"consultation_id {current.consultation_id}.",
                        "consultation_id",
                    )
                if consultation_version != current.consultation_version:
                    raise _Refusal(
                        "INVALID_FIELD",
                        f"A withdrawal must keep consultation_version "
                        f"{current.consultation_version}, the value on concurrence "
                        f"{concurrence_id} version {current.version}.",
                        "consultation_version",
                    )
                if response != current.response:
                    raise _Refusal(
                        "INVALID_FIELD",
                        f"A withdrawal must keep response {current.response} on "
                        f"concurrence {concurrence_id} version {current.version}.",
                        "response",
                    )
                if conditions != current.conditions:
                    raise _Refusal(
                        "INVALID_FIELD",
                        f"A withdrawal must keep the current conditions value "
                        f"({current.conditions!r}) on concurrence {concurrence_id} "
                        f"version {current.version}.",
                        "conditions",
                    )
                new_version = max(cc.version for cc in existing) + 1
                project_id = current.project_id
                review_id = None

            record = TribalConcurrence(
                concurrence_key=_concurrence_key(concurrence_id, new_version),
                concurrence_id=concurrence_id,
                consultation_id=consultation_id,
                consultation_version=consultation_version,
                project_id=project_id,
                response=response,
                conditions=conditions,
                version=new_version,
                status=status,
                exported_at=self.config.current_time,
                review_id=review_id,
            )
            self.config.tribal_concurrences[record.concurrence_key] = record
            return self._wire_view(record)
        except _Refusal as refusal:
            return refusal.body()

    @tool
    def list_tribal_concurrences(
        self,
        concurrence_id: Optional[str] = None,
        consultation_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported concurrence versions with currentness, staleness and authorizing review.

        is_stale is true when the current received package version for the
        concurrence's consultation_id differs from the version it answers, or that
        current package version is WITHDRAWN; earlier concurrence versions are never
        edited by a newer package.

        Args:
            concurrence_id: Exact concurrence ID filter; omit for all.
            consultation_id: Exact consultation ID filter; omit for all.
            version: Exact concurrence version filter; omit for all versions.
            current_only: If true, return only the highest version per concurrence_id.
            limit: Page size, 1-200.
            offset: Zero-based page offset.

        Returns:
            {items, total, limit, offset} ordered by concurrence_id then version; each
            item has the eight wire keys plus exported_at, is_current, is_stale and
            authorizing_review_id.
        """
        try:
            self._check_paging(limit, offset)
            current_only = self._require_bool(current_only, "current_only")
            if concurrence_id is not None:
                concurrence_id = self._require_str(concurrence_id, "concurrence_id")
            if consultation_id is not None:
                consultation_id = self._require_str(consultation_id, "consultation_id")
            if version is not None:
                version = self._require_int(version, "version", 1)

            rows = list(self.config.tribal_concurrences.values())
            if concurrence_id is not None:
                rows = [cc for cc in rows if cc.concurrence_id == concurrence_id]
            if consultation_id is not None:
                rows = [cc for cc in rows if cc.consultation_id == consultation_id]
            if version is not None:
                rows = [cc for cc in rows if cc.version == version]
            if current_only:
                current = self._current_concurrences()
                rows = [
                    cc
                    for cc in rows
                    if current.get(cc.concurrence_id) is not None
                    and current[cc.concurrence_id].version == cc.version
                ]
            rows.sort(key=lambda cc: (cc.concurrence_id, cc.version))

            return {
                "items": [
                    self._concurrence_view(cc) for cc in rows[offset : offset + limit]
                ],
                "total": len(rows),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.body()

    @tool
    def list_reference_data(self) -> dict:
        """List shared project, site and facility rows plus the local review-scope catalog.

        Returns:
            An object with projects, sites and facilities arrays of {reference_id,
            display_name}, and review_scopes rows of {consultation_type, review_scope}
            showing the internal discipline each consultation type selects.
        """
        references = sorted(
            self.config.shared_references.values(), key=lambda row: row.reference_id
        )
        scopes = sorted(
            self.config.review_scopes.values(),
            key=lambda row: CONSULTATION_TYPES.index(row.consultation_type),
        )
        return {
            "projects": [
                {"reference_id": row.reference_id, "display_name": row.display_name}
                for row in references
                if row.reference_type == "PROJECT"
            ],
            "sites": [
                {"reference_id": row.reference_id, "display_name": row.display_name}
                for row in references
                if row.reference_type == "SITE"
            ],
            "facilities": [
                {"reference_id": row.reference_id, "display_name": row.display_name}
                for row in references
                if row.reference_type == "FACILITY"
            ],
            "review_scopes": [
                {
                    "consultation_type": row.consultation_type,
                    "review_scope": row.review_scope,
                }
                for row in scopes
            ],
        }


DATABASE_SCHEMA = [
    SharedReference,
    ReviewScope,
    ConsultationPackage,
    TribalReview,
    TribalConcurrence,
    CherokeeTHPOState,
]

TOOL_CLASS = CherokeeTHPO
