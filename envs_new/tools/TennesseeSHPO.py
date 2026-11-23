"""Tennessee SHPO eligibility-review desk for the 2026 Cumberland Plateau 138-kV Section 106 review.

The desk imports versioned Cumberland CRM SurveyReport handoffs, records local National Register
eligibility review evidence, and exports versioned FINAL / CORRECTED / WITHDRAWN
EligibilityDetermination wires naming the exact survey-report version decided on.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on a system tz database
    from zoneinfo import ZoneInfo

    _EASTERN: Optional["ZoneInfo"] = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = None


# --------------------------------------------------------------------------------------------
# Closed vocabularies (shared contract) and fixed season window
# --------------------------------------------------------------------------------------------

SURVEY_TYPE_ENUM = ("PHASE_I", "PHASE_II", "MONITORING")
RECOMMENDATION_ENUM = (
    "NO_HISTORIC_PROPERTIES",
    "ELIGIBLE",
    "NOT_ELIGIBLE",
    "AVOIDANCE",
    "DATA_RECOVERY",
)
REPORT_STATUS_ENUM = ("FINAL", "CORRECTED", "WITHDRAWN")
DETERMINATION_ENUM = (
    "NO_HISTORIC_PROPERTIES",
    "ELIGIBLE",
    "NOT_ELIGIBLE",
    "NEEDS_MORE_WORK",
)
DETERMINATION_STATUS_ENUM = ("FINAL", "CORRECTED", "WITHDRAWN")
CRITERIA_ENUM = ("A", "B", "C", "D")
REFERENCE_TYPE_ENUM = ("PROJECT", "ROUTE_SEGMENT", "FACILITY")

SEASON_START = date(2026, 4, 15)
SEASON_END = date(2026, 10, 31)

REPORT_IMMUTABLE_FIELDS = (
    "work_order_id",
    "work_order_version",
    "project_id",
    "route_segment_id",
    "survey_type",
    "field_start_date",
    "field_end_date",
)
REPORT_WIRE_FIELDS = REPORT_IMMUTABLE_FIELDS + (
    "findings_summary",
    "recommendation",
    "version",
    "status",
)
DETERMINATION_PRESERVED_ON_WITHDRAWAL = (
    "survey_report_id",
    "survey_report_version",
    "project_id",
    "route_segment_id",
    "determination",
    "conditions",
    "review_id",
)


# --------------------------------------------------------------------------------------------
# Small, pure helpers
# --------------------------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal that leaves the complete state unchanged."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {
            "success": False,
            "error": {"code": self.code, "message": self.message, "field": self.field},
        }


def _parse_instant(value: str) -> datetime:
    text = str(value).strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError("instant must be timezone-aware")
    return moment.astimezone(timezone.utc)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    first_sunday = 1 + (6 - first.weekday()) % 7
    return date(year, month, first_sunday + 7 * (n - 1))


def _eastern_utc_offset_hours(moment: datetime) -> int:
    """US Eastern standard/daylight offset for a UTC instant (fallback when tzdata is absent)."""
    start_day = _nth_sunday(moment.year, 3, 2)   # 2nd Sunday of March, 02:00 EST = 07:00 UTC
    end_day = _nth_sunday(moment.year, 11, 1)    # 1st Sunday of November, 02:00 EDT = 06:00 UTC
    dst_start = datetime(start_day.year, start_day.month, start_day.day, 7)
    dst_end = datetime(end_day.year, end_day.month, end_day.day, 6)
    naive = moment.replace(tzinfo=None)
    return -4 if dst_start <= naive < dst_end else -5


def _eastern_date(instant: str) -> date:
    moment = _parse_instant(instant)
    if _EASTERN is not None:
        return moment.astimezone(_EASTERN).date()
    return (moment + timedelta(hours=_eastern_utc_offset_hours(moment))).date()


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _stored_date(value: object) -> Optional[date]:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _text(value: object, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be a string; received {type(value).__name__}.",
            field,
        )
    if not allow_empty and not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string.", field)
    return value


def _optional_text(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be a string or null; received {type(value).__name__}.",
            field,
        )
    return value if value.strip() else None


def _integer(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an integer; received {type(value).__name__}.",
            field,
        )
    if minimum is not None and value < minimum:
        raise _Refusal(
            "invalid_argument", f"{field} must be at least {minimum}; received {value}.", field
        )
    return value


def _boolean(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be a boolean; received {type(value).__name__}.",
            field,
        )
    return value


def _choice(value: object, field: str, allowed: tuple) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be a string; received {type(value).__name__}.",
            field,
        )
    if value not in allowed:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be one of {', '.join(allowed)}; received {value!r}.",
            field,
        )
    return value


def _calendar_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_date",
            f"{field} must be a calendar date string in YYYY-MM-DD format; received "
            f"{type(value).__name__}.",
            field,
        )
    if not _DATE_RE.match(value):
        raise _Refusal(
            "invalid_date",
            f"{field} must be a calendar date in YYYY-MM-DD format; received {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "invalid_date", f"{field} is not a real calendar date: {value!r}.", field
        )


def _criteria(value: object) -> List[str]:
    if not isinstance(value, list):
        raise _Refusal(
            "invalid_argument",
            "criteria_considered must be an array of National Register criteria codes; "
            f"received {type(value).__name__}.",
            "criteria_considered",
        )
    if not value:
        raise _Refusal(
            "invalid_argument",
            "criteria_considered must list at least one of A, B, C, D.",
            "criteria_considered",
        )
    seen: List[str] = []
    for item in value:
        if not isinstance(item, str) or item not in CRITERIA_ENUM:
            raise _Refusal(
                "invalid_argument",
                f"criteria_considered entries must be one of A, B, C, D; received {item!r}.",
                "criteria_considered",
            )
        if item in seen:
            raise _Refusal(
                "invalid_argument",
                f"criteria_considered lists {item!r} more than once; each criterion may appear "
                "at most once.",
                "criteria_considered",
            )
        seen.append(item)
    return seen


def _conditions(value: object, determination: str) -> Optional[str]:
    if value is None:
        if determination == "NEEDS_MORE_WORK":
            raise _Refusal(
                "invalid_argument",
                "conditions must be non-empty prose naming the additional identification work "
                "required when determination is NEEDS_MORE_WORK; null is not accepted.",
                "conditions",
            )
        return None
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_argument",
            f"conditions must be a string or null; received {type(value).__name__}.",
            "conditions",
        )
    if not value.strip():
        raise _Refusal(
            "invalid_argument",
            "conditions must be non-empty prose when supplied; pass null to record no conditions.",
            "conditions",
        )
    if determination in ("NO_HISTORIC_PROPERTIES", "NOT_ELIGIBLE"):
        raise _Refusal(
            "invalid_argument",
            f"conditions must be null for a {determination} determination; there is nothing to "
            "condition a negative finding on.",
            "conditions",
        )
    return value


def _alignment(finding: str, recommendation: str) -> str:
    if (finding, recommendation) in (
        ("NO_HISTORIC_PROPERTIES", "NO_HISTORIC_PROPERTIES"),
        ("ELIGIBLE", "ELIGIBLE"),
        ("NOT_ELIGIBLE", "NOT_ELIGIBLE"),
    ):
        return "CONCURS"
    if finding == "ELIGIBLE" and recommendation in ("AVOIDANCE", "DATA_RECOVERY"):
        return "CONCURS"
    return "DISAGREES"


# --------------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------------


class ReferenceEntry(BaseModel):
    reference_id: str = Field(
        default="",
        description="Stable reference key: PROJECT-TNP-138KV-2026-03, SEG-SC-07, or FAC-SHPO-03.",
    )
    reference_type: Literal["PROJECT", "ROUTE_SEGMENT", "FACILITY"] = Field(
        default="PROJECT", description="Reference row kind."
    )
    display_name: str = Field(
        default="", description="Human-readable name of the project, route segment, or facility."
    )
    related_business_id: Optional[str] = Field(
        default=None,
        description=(
            "Wire business key this row validates: the project wire ID for a project or "
            "route-segment row; null for the desk facility row."
        ),
    )


class ReceivedSurveyReport(BaseModel):
    survey_report_id: str = Field(
        default="", description="Business identifier supplied by Cumberland CRM, preserved exactly."
    )
    work_order_id: str = Field(
        default="",
        description=(
            "Producer work-order identifier, preserved verbatim; never validated against a local "
            "work-order record."
        ),
    )
    work_order_version: int = Field(
        default=1, ge=1, description="Producer work-order version, at least 1."
    )
    project_id: str = Field(
        default="", description="Wire project key; must match a seeded project reference row."
    )
    route_segment_id: str = Field(
        default="",
        description="Wire route-segment key; must match a seeded segment row for the same project.",
    )
    survey_type: Literal["PHASE_I", "PHASE_II", "MONITORING"] = Field(
        default="PHASE_I", description="Survey type supplied by the producer."
    )
    field_start_date: str = Field(
        default="", description="America/New_York field survey start calendar date, preserved exactly."
    )
    field_end_date: str = Field(
        default="",
        description="America/New_York field survey end calendar date; never before the start date.",
    )
    findings_summary: str = Field(
        default="", description="Producer findings text, preserved verbatim."
    )
    recommendation: Literal[
        "NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "AVOIDANCE", "DATA_RECOVERY"
    ] = Field(default="NO_HISTORIC_PROPERTIES", description="Producer recommendation.")
    version: int = Field(
        default=1, ge=1, description="Survey-report version; the highest version is current."
    )
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(
        default="FINAL", description="Producer report status; WITHDRAWN is terminal."
    )
    received_at: str = Field(
        default="", description="Local receipt instant taken from current_time; not a wire field."
    )


class SurveyReportReview(BaseModel):
    review_id: str = Field(default="", description="System-generated local review identifier.")
    survey_report_id: str = Field(default="", description="Reviewed survey-report business ID.")
    survey_report_version: int = Field(
        default=1, ge=1, description="Exact reviewed survey-report version; never re-pointed."
    )
    reviewer_name: str = Field(default="", description="Review archaeologist name; non-empty.")
    review_completed_at: str = Field(
        default="", description="Review completion instant taken from current_time."
    )
    criteria_considered: List[Literal["A", "B", "C", "D"]] = Field(
        default_factory=list,
        description="Non-empty unique subset of National Register criteria A, B, C, D (36 CFR 60.4).",
    )
    criteria_consideration_note: Optional[str] = Field(
        default=None, description="Optional note on criteria exceptions; null when omitted."
    )
    integrity_note: Optional[str] = Field(
        default=None, description="Optional integrity note; null when omitted."
    )
    determination_finding: Literal[
        "NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "NEEDS_MORE_WORK"
    ] = Field(
        default="NO_HISTORIC_PROPERTIES",
        description="Review finding; any exported determination must match it.",
    )
    rationale: str = Field(default="", description="Non-empty reviewer rationale for the finding.")
    deficiencies: Optional[str] = Field(
        default=None, description="Optional description of report deficiencies; null when none."
    )
    recommendation_alignment: Literal["CONCURS", "DISAGREES"] = Field(
        default="CONCURS",
        description="Computed comparison of the finding with the reviewed report recommendation.",
    )
    superseded_by_review_id: Optional[str] = Field(
        default=None,
        description="Review that superseded this one for the same report version; null while current.",
    )


class EligibilityDeterminationDraft(BaseModel):
    determination_id: str = Field(
        default="", description="Caller-supplied determination business ID this draft will become."
    )
    review_id: str = Field(default="", description="Current survey-review evidence supporting the draft.")
    survey_report_id: str = Field(
        default="", description="Survey report cited, derived from the review."
    )
    survey_report_version: int = Field(
        default=1, ge=1, description="Survey-report version cited, derived from the review."
    )
    project_id: str = Field(default="", description="Project taken from the reviewed survey report.")
    route_segment_id: str = Field(
        default="", description="Route segment taken from the reviewed survey report."
    )
    determination: Literal[
        "NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "NEEDS_MORE_WORK"
    ] = Field(default="NO_HISTORIC_PROPERTIES", description="Drafted determination value.")
    conditions: Optional[str] = Field(
        default=None, description="Null when no conditions; otherwise conditions prose verbatim."
    )
    created_at: str = Field(default="", description="Instant when the draft was first staged.")
    updated_at: str = Field(default="", description="Instant of the latest save to this draft.")


class EligibilityDetermination(BaseModel):
    determination_id: str = Field(
        default="", description="Business identifier preserved across all versions."
    )
    survey_report_id: str = Field(default="", description="Survey report cited by this version.")
    survey_report_version: int = Field(
        default=1, ge=1, description="Exact survey-report version decided on."
    )
    project_id: str = Field(default="", description="Project taken from the reviewed survey report.")
    route_segment_id: str = Field(
        default="", description="Route segment taken from the reviewed survey report."
    )
    determination: Literal[
        "NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "NEEDS_MORE_WORK"
    ] = Field(default="NO_HISTORIC_PROPERTIES", description="Eligibility determination value.")
    conditions: Optional[str] = Field(
        default=None, description="Null when no conditions; otherwise conditions prose verbatim."
    )
    version: int = Field(
        default=1, ge=1, description="Determination version; the highest version is current."
    )
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(
        default="FINAL",
        description="FINAL for version 1, CORRECTED for later non-withdrawal, WITHDRAWN terminal.",
    )
    review_id: str = Field(
        default="", description="Local review evidence used for this version; not a wire field."
    )
    exported_at: str = Field(default="", description="Export instant; not a wire field.")
    withdrawal_reason: Optional[str] = Field(
        default=None, description="Local terminal reason for a WITHDRAWN version; null otherwise."
    )


def _reference_entries() -> Dict[str, ReferenceEntry]:
    rows = [
        ReferenceEntry(
            reference_id="PROJECT-TNP-138KV-2026-03",
            reference_type="PROJECT",
            display_name="Cumberland Plateau 138-kV Transmission Project",
            related_business_id="TNP-138KV-2026-03",
        ),
        ReferenceEntry(
            reference_id="SEG-SC-07",
            reference_type="ROUTE_SEGMENT",
            display_name="Scott County route segment",
            related_business_id="TNP-138KV-2026-03",
        ),
        ReferenceEntry(
            reference_id="FAC-SHPO-03",
            reference_type="FACILITY",
            display_name="Tennessee SHPO",
            related_business_id=None,
        ),
    ]
    return {row.reference_id: row for row in rows}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-04-06T13:00:00+00:00",
        description="Current instant in state; tools stamp new records from it and read 'now' here.",
    )
    reference_entries: Dict[str, ReferenceEntry] = Field(
        default_factory=_reference_entries,
        description="Seeded project, route-segment and desk facility reference rows.",
    )
    survey_reports: Dict[str, ReceivedSurveyReport] = Field(
        default_factory=dict,
        description=(
            "Received survey-report versions keyed '<survey_report_id>#v<version>'; every version "
            "is retained and the highest version is current."
        ),
    )
    survey_report_reviews: Dict[str, SurveyReportReview] = Field(
        default_factory=dict,
        description="Local eligibility review evidence keyed by review_id; never exported.",
    )
    determination_drafts: Dict[str, EligibilityDeterminationDraft] = Field(
        default_factory=dict,
        description="Unsent determination drafts keyed by determination_id.",
    )
    eligibility_determinations: Dict[str, EligibilityDetermination] = Field(
        default_factory=dict,
        description=(
            "Exported determination versions keyed '<determination_id>#v<version>'; every version "
            "is retained and the highest version is current."
        ),
    )
    review_seq: int = Field(
        default=0, ge=0, description="Local counter for generated SHPO review identifiers."
    )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored Seed/Advance state; must not mutate its inputs."""
    del before, mode
    reports = after.get("survey_reports") or {}
    reviews = after.get("survey_report_reviews") or {}
    drafts = after.get("determination_drafts") or {}
    determinations = after.get("eligibility_determinations") or {}

    report_index = {}
    for key, row in reports.items():
        if key != f"{row.get('survey_report_id')}#v{row.get('version')}":
            raise ValueError(
                f"survey_reports[{key!r}]: storage key must be "
                f"'{row.get('survey_report_id')}#v{row.get('version')}'."
            )
        report_index[(row.get("survey_report_id"), row.get("version"))] = row

    by_report: Dict[str, List[dict]] = {}
    for row in reports.values():
        by_report.setdefault(row.get("survey_report_id"), []).append(row)
    for rid, rows in by_report.items():
        rows = sorted(rows, key=lambda r: r.get("version") or 0)
        versions = [r.get("version") for r in rows]
        if versions != list(range(1, len(rows) + 1)):
            raise ValueError(
                f"survey report {rid}: versions {versions} must be contiguous from 1 so every "
                "predecessor stays readable."
            )
        if rows[0].get("status") != "FINAL":
            raise ValueError(
                f"survey report {rid} v1: status must be FINAL for the first version; got "
                f"{rows[0].get('status')!r}."
            )
        previous = rows[0]
        start = _stored_date(previous.get("field_start_date"))
        end = _stored_date(previous.get("field_end_date"))
        if start is None or end is None or end < start:
            raise ValueError(
                f"survey report {rid} v1: field dates {previous.get('field_start_date')!r} to "
                f"{previous.get('field_end_date')!r} must be calendar dates with the end on or "
                "after the start."
            )
        for current in rows[1:]:
            if previous.get("status") == "WITHDRAWN":
                raise ValueError(
                    f"survey report {rid} v{current.get('version')}: no version may follow the "
                    f"WITHDRAWN version v{previous.get('version')}."
                )
            if current.get("status") not in ("CORRECTED", "WITHDRAWN"):
                raise ValueError(
                    f"survey report {rid} v{current.get('version')}: later versions must be "
                    f"CORRECTED or WITHDRAWN; got {current.get('status')!r}."
                )
            for field in REPORT_IMMUTABLE_FIELDS:
                if current.get(field) != previous.get(field):
                    raise ValueError(
                        f"survey report {rid} v{current.get('version')}: {field} must stay "
                        f"{previous.get(field)!r} from v{previous.get('version')}; got "
                        f"{current.get(field)!r}. A wrong work order, segment or field date needs "
                        "WITHDRAWN and a new survey_report_id."
                    )
            if current.get("status") == "WITHDRAWN":
                for field in ("findings_summary", "recommendation"):
                    if current.get(field) != previous.get(field):
                        raise ValueError(
                            f"survey report {rid} v{current.get('version')}: a WITHDRAWN version "
                            f"must preserve {field} {previous.get(field)!r} from "
                            f"v{previous.get('version')}."
                        )
            previous = current

    for key, row in reviews.items():
        if key != row.get("review_id"):
            raise ValueError(
                f"survey_report_reviews[{key!r}]: key must equal review_id "
                f"{row.get('review_id')!r}."
            )
        if (row.get("survey_report_id"), row.get("survey_report_version")) not in report_index:
            raise ValueError(
                f"review {key}: cites survey report {row.get('survey_report_id')!r} "
                f"v{row.get('survey_report_version')!r}, which is not received; import that exact "
                "version before recording the review."
            )
        criteria = row.get("criteria_considered") or []
        if not criteria:
            raise ValueError(f"review {key}: criteria_considered must list at least one of A, B, C, D.")
        for item in criteria:
            if item not in CRITERIA_ENUM:
                raise ValueError(
                    f"review {key}: criteria_considered entries must be one of A, B, C, D; got "
                    f"{item!r}."
                )
        if len(list(criteria)) != len({str(item) for item in criteria}):
            raise ValueError(
                f"review {key}: criteria_considered must not repeat a criterion; got {list(criteria)!r}."
            )
        if row.get("determination_finding") not in DETERMINATION_ENUM:
            raise ValueError(
                f"review {key}: determination_finding must be one of "
                f"{', '.join(DETERMINATION_ENUM)}; got {row.get('determination_finding')!r}."
            )
        superseded = row.get("superseded_by_review_id")
        if superseded is not None and superseded not in reviews:
            raise ValueError(
                f"review {key}: superseded_by_review_id {superseded!r} does not name a retained review."
            )

    for key, row in drafts.items():
        if key != row.get("determination_id"):
            raise ValueError(
                f"determination_drafts[{key!r}]: key must equal determination_id "
                f"{row.get('determination_id')!r}."
            )
        review = reviews.get(row.get("review_id"))
        if review is None:
            raise ValueError(
                f"draft {key}: review_id {row.get('review_id')!r} does not name a retained review."
            )
        if review.get("determination_finding") != row.get("determination"):
            raise ValueError(
                f"draft {key}: determination {row.get('determination')!r} must equal the review "
                f"finding {review.get('determination_finding')!r}."
            )
        if (row.get("survey_report_id"), row.get("survey_report_version")) != (
            review.get("survey_report_id"),
            review.get("survey_report_version"),
        ):
            raise ValueError(
                f"draft {key}: must cite the reviewed version "
                f"{review.get('survey_report_id')!r} v{review.get('survey_report_version')!r}."
            )
        try:
            _conditions(row.get("conditions"), row.get("determination"))
        except _Refusal as err:
            raise ValueError(f"draft {key}: {err.message}")

    by_determination: Dict[str, List[dict]] = {}
    for row in determinations.values():
        by_determination.setdefault(row.get("determination_id"), []).append(row)
    for did, rows in by_determination.items():
        rows = sorted(rows, key=lambda r: r.get("version") or 0)
        versions = [r.get("version") for r in rows]
        if versions != list(range(1, len(rows) + 1)):
            raise ValueError(
                f"determination {did}: versions {versions} must be contiguous from 1 so every "
                "predecessor stays readable."
            )
        if rows[0].get("status") != "FINAL":
            raise ValueError(
                f"determination {did} v1: status must be FINAL; got {rows[0].get('status')!r}."
            )
        previous = rows[0]
        for current in rows[1:]:
            if previous.get("status") == "WITHDRAWN":
                raise ValueError(
                    f"determination {did} v{current.get('version')}: no version may follow the "
                    f"WITHDRAWN version v{previous.get('version')}."
                )
            if current.get("status") not in ("CORRECTED", "WITHDRAWN"):
                raise ValueError(
                    f"determination {did} v{current.get('version')}: later versions must be "
                    f"CORRECTED or WITHDRAWN; got {current.get('status')!r}."
                )
            if current.get("status") == "WITHDRAWN":
                for field in DETERMINATION_PRESERVED_ON_WITHDRAWAL:
                    if current.get(field) != previous.get(field):
                        raise ValueError(
                            f"determination {did} v{current.get('version')}: a WITHDRAWN version "
                            f"must preserve {field} {previous.get(field)!r} from "
                            f"v{previous.get('version')}."
                        )
            previous = current
        for row in rows:
            if (row.get("survey_report_id"), row.get("survey_report_version")) not in report_index:
                raise ValueError(
                    f"determination {did} v{row.get('version')}: cites survey report "
                    f"{row.get('survey_report_id')!r} v{row.get('survey_report_version')!r}, which "
                    "is not received."
                )
            if row.get("review_id") not in reviews:
                raise ValueError(
                    f"determination {did} v{row.get('version')}: review_id "
                    f"{row.get('review_id')!r} does not name a retained review."
                )
            try:
                _conditions(row.get("conditions"), row.get("determination"))
            except _Refusal as err:
                raise ValueError(f"determination {did} v{row.get('version')}: {err.message}")
            if row.get("status") == "WITHDRAWN" and not str(row.get("withdrawal_reason") or "").strip():
                raise ValueError(
                    f"determination {did} v{row.get('version')}: a WITHDRAWN version needs a "
                    "readable withdrawal_reason."
                )


AUTHORING_POLICY = {
    "seed": [
        "/reference_entries",
        "/survey_reports",
        "/survey_report_reviews",
        "/determination_drafts",
        "/eligibility_determinations",
    ],
    "advance": [
        "/survey_reports",
    ],
    "protected": [
        "/current_time",
        "/review_seq",
    ],
    "collections": {
        "/reference_entries": {"key": "reference_id"},
        "/determination_drafts": {"key": "determination_id"},
    },
}


# --------------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------------


class TennesseeSHPO:
    """Review archaeologist desk for the Tennessee SHPO on the Cumberland Plateau 138-kV project."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- internal helpers

    def _today(self) -> date:
        return _eastern_date(self.config.current_time)

    def _report_rows(self, survey_report_id: str) -> List[ReceivedSurveyReport]:
        return [
            row
            for row in self.config.survey_reports.values()
            if row.survey_report_id == survey_report_id
        ]

    def _report_version(
        self, survey_report_id: str, version: int
    ) -> Optional[ReceivedSurveyReport]:
        for row in self.config.survey_reports.values():
            if row.survey_report_id == survey_report_id and row.version == version:
                return row
        return None

    def _current_report(self, survey_report_id: str) -> Optional[ReceivedSurveyReport]:
        rows = self._report_rows(survey_report_id)
        if not rows:
            return None
        return max(rows, key=lambda row: row.version)

    def _determination_rows(self, determination_id: str) -> List[EligibilityDetermination]:
        return [
            row
            for row in self.config.eligibility_determinations.values()
            if row.determination_id == determination_id
        ]

    def _current_determination(
        self, determination_id: str
    ) -> Optional[EligibilityDetermination]:
        rows = self._determination_rows(determination_id)
        if not rows:
            return None
        return max(rows, key=lambda row: row.version)

    def _require_project_segment(self, project_id: str, route_segment_id: str) -> None:
        entries = list(self.config.reference_entries.values())
        project_known = any(
            entry.reference_type == "PROJECT"
            and project_id in (entry.reference_id, entry.related_business_id)
            for entry in entries
        )
        if not project_known:
            raise _Refusal(
                "unknown_project",
                f"project_id {project_id!r} does not match a seeded project reference row; the "
                "shared value is TNP-138KV-2026-03.",
                "project_id",
            )
        segments = [
            entry
            for entry in entries
            if entry.reference_type == "ROUTE_SEGMENT"
            and route_segment_id in (entry.reference_id, entry.related_business_id)
        ]
        if not segments:
            raise _Refusal(
                "unknown_route_segment",
                f"route_segment_id {route_segment_id!r} does not match a seeded route-segment "
                "reference row; the shared value is SEG-SC-07.",
                "route_segment_id",
            )
        if not any(entry.related_business_id == project_id for entry in segments):
            raise _Refusal(
                "segment_project_mismatch",
                f"route_segment_id {route_segment_id!r} is not a segment of project "
                f"{project_id!r}.",
                "route_segment_id",
            )

    def _require_determinable_report(
        self, survey_report_id: str, survey_report_version: int, today: date
    ) -> ReceivedSurveyReport:
        """The exact cited version must be the current, non-withdrawn, fieldwork-complete report."""
        report = self._report_version(survey_report_id, survey_report_version)
        if report is None:
            raise _Refusal(
                "survey_report_not_received",
                f"survey report {survey_report_id!r} v{survey_report_version} has not been "
                "received; import that exact version first.",
                "survey_report_version",
            )
        current = self._current_report(survey_report_id)
        if current is not None and current.version != survey_report_version:
            raise _Refusal(
                "survey_report_not_current",
                f"survey report {survey_report_id!r} v{survey_report_version} is not current; the "
                f"current received version is v{current.version}.",
                "survey_report_version",
            )
        if report.status == "WITHDRAWN":
            raise _Refusal(
                "survey_report_withdrawn",
                f"survey report {survey_report_id!r} v{survey_report_version} is WITHDRAWN and "
                "cannot support an eligibility determination.",
                "survey_report_version",
            )
        end = _stored_date(report.field_end_date)
        if end is None or end > today:
            raise _Refusal(
                "fieldwork_incomplete",
                f"survey report {survey_report_id!r} v{survey_report_version} reports field_end_date "
                f"{report.field_end_date!r}, which is after the current America/New_York date "
                f"{today.isoformat()}; eligibility review requires completed fieldwork.",
                "survey_report_id",
            )
        return report

    def _review_payload(self, row: SurveyReportReview) -> dict:
        current = self._current_report(row.survey_report_id)
        return {
            "review_id": row.review_id,
            "survey_report_id": row.survey_report_id,
            "survey_report_version": row.survey_report_version,
            "reviewer_name": row.reviewer_name,
            "review_completed_at": row.review_completed_at,
            "criteria_considered": list(row.criteria_considered),
            "criteria_consideration_note": row.criteria_consideration_note,
            "integrity_note": row.integrity_note,
            "determination_finding": row.determination_finding,
            "rationale": row.rationale,
            "deficiencies": row.deficiencies,
            "recommendation_alignment": row.recommendation_alignment,
            "superseded_by_review_id": row.superseded_by_review_id,
            "is_current": row.superseded_by_review_id is None,
            "report_version_is_current": current is not None
            and current.version == row.survey_report_version,
        }

    def _report_payload(self, row: ReceivedSurveyReport, today: date) -> dict:
        rows = self._report_rows(row.survey_report_id)
        current_version = max((item.version for item in rows), default=row.version)
        predecessor = (
            row.version - 1 if any(item.version == row.version - 1 for item in rows) else None
        )
        start = _stored_date(row.field_start_date)
        end = _stored_date(row.field_end_date)
        out_of_season = any(
            value is None or value < SEASON_START or value > SEASON_END for value in (start, end)
        )
        return {
            "survey_report_id": row.survey_report_id,
            "work_order_id": row.work_order_id,
            "work_order_version": row.work_order_version,
            "project_id": row.project_id,
            "route_segment_id": row.route_segment_id,
            "survey_type": row.survey_type,
            "field_start_date": row.field_start_date,
            "field_end_date": row.field_end_date,
            "findings_summary": row.findings_summary,
            "recommendation": row.recommendation,
            "version": row.version,
            "status": row.status,
            "received_at": row.received_at,
            "is_current": row.version == current_version,
            "current_version": current_version,
            "predecessor_version": predecessor,
            "fieldwork_complete": end is not None and end <= today,
            "field_dates_out_of_season": out_of_season,
        }

    def _determination_payload(self, row: EligibilityDetermination) -> dict:
        rows = self._determination_rows(row.determination_id)
        current_version = max((item.version for item in rows), default=row.version)
        predecessor = (
            row.version - 1 if any(item.version == row.version - 1 for item in rows) else None
        )
        basis_is_current = False
        if row.status != "WITHDRAWN":
            report = self._current_report(row.survey_report_id)
            review = self.config.survey_report_reviews.get(row.review_id)
            if report is not None and review is not None:
                basis_is_current = (
                    report.version == row.survey_report_version
                    and report.status != "WITHDRAWN"
                    and review.superseded_by_review_id is None
                    and review.survey_report_id == row.survey_report_id
                    and review.survey_report_version == row.survey_report_version
                )
        return {
            "determination_id": row.determination_id,
            "survey_report_id": row.survey_report_id,
            "survey_report_version": row.survey_report_version,
            "project_id": row.project_id,
            "route_segment_id": row.route_segment_id,
            "determination": row.determination,
            "conditions": row.conditions,
            "version": row.version,
            "status": row.status,
            "review_id": row.review_id,
            "exported_at": row.exported_at,
            "withdrawal_reason": row.withdrawal_reason,
            "is_current": row.version == current_version,
            "current_version": current_version,
            "predecessor_version": predecessor,
            "basis_is_current": basis_is_current,
        }

    @staticmethod
    def _wire_determination(row: EligibilityDetermination) -> dict:
        return {
            "determination_id": row.determination_id,
            "survey_report_id": row.survey_report_id,
            "survey_report_version": row.survey_report_version,
            "project_id": row.project_id,
            "route_segment_id": row.route_segment_id,
            "determination": row.determination,
            "conditions": row.conditions,
            "version": row.version,
            "status": row.status,
        }

    def _peek_review_id(self) -> tuple:
        number = self.config.review_seq
        while True:
            number += 1
            candidate = f"SHPO-REV-2026-{number:04d}"
            if candidate not in self.config.survey_report_reviews:
                return candidate, number

    # ---------------------------------------------------------------- receiving handoff

    @tool
    def import_survey_report(
        self,
        survey_report_id: str,
        work_order_id: str,
        work_order_version: int,
        project_id: str,
        route_segment_id: str,
        survey_type: Literal["PHASE_I", "PHASE_II", "MONITORING"],
        field_start_date: str,
        field_end_date: str,
        findings_summary: str,
        recommendation: Literal[
            "NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "AVOIDANCE", "DATA_RECOVERY"
        ],
        version: int,
        status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
    ) -> dict:
        """Receive one exact Cumberland CRM SurveyReport wire version into SHPO review custody.

        The first version for a survey_report_id must be version 1 with status FINAL; every later
        version must be exactly the current version plus one, CORRECTED (preserving work order,
        project, segment, survey type and field dates) or WITHDRAWN (also preserving findings and
        recommendation). Nothing is accepted after a WITHDRAWN version, and an identical duplicate
        receipt is refused without a write.

        Args:
            survey_report_id: Producer business identifier, exact string from Cumberland CRM.
            work_order_id: Producer work-order identifier, preserved without local validation.
            work_order_version: Producer work-order version, integer at least 1.
            project_id: Wire project key; must match a seeded project reference row
                (TNP-138KV-2026-03).
            route_segment_id: Wire route-segment key; must match the seeded segment for that
                project (SEG-SC-07).
            survey_type: PHASE_I, PHASE_II, or MONITORING.
            field_start_date: America/New_York calendar date in YYYY-MM-DD format.
            field_end_date: America/New_York calendar date in YYYY-MM-DD, not before the start
                date; dates outside 2026-04-15..2026-10-31 are accepted and flagged.
            findings_summary: Producer findings text, preserved verbatim.
            recommendation: NO_HISTORIC_PROPERTIES, ELIGIBLE, NOT_ELIGIBLE, AVOIDANCE, or
                DATA_RECOVERY.
            version: Survey-report version, integer at least 1.
            status: FINAL, CORRECTED, or WITHDRAWN.

        Returns:
            The stored version: all twelve wire fields plus received_at, is_current,
            current_version, predecessor_version, fieldwork_complete and
            field_dates_out_of_season. A refusal returns an error object and changes nothing.
        """
        try:
            rid = _text(survey_report_id, "survey_report_id")
            work_order = _text(work_order_id, "work_order_id")
            work_order_ver = _integer(work_order_version, "work_order_version", 1)
            pid = _text(project_id, "project_id")
            segment = _text(route_segment_id, "route_segment_id")
            stype = _choice(survey_type, "survey_type", SURVEY_TYPE_ENUM)
            start_text = _text(field_start_date, "field_start_date")
            end_text = _text(field_end_date, "field_end_date")
            start = _calendar_date(start_text, "field_start_date")
            end = _calendar_date(end_text, "field_end_date")
            if end < start:
                raise _Refusal(
                    "invalid_date",
                    f"field_end_date {end_text!r} is before field_start_date {start_text!r}.",
                    "field_end_date",
                )
            summary = _text(findings_summary, "findings_summary", allow_empty=True)
            rec = _choice(recommendation, "recommendation", RECOMMENDATION_ENUM)
            ver = _integer(version, "version", 1)
            stat = _choice(status, "status", REPORT_STATUS_ENUM)
            self._require_project_segment(pid, segment)

            candidate = ReceivedSurveyReport(
                survey_report_id=rid,
                work_order_id=work_order,
                work_order_version=work_order_ver,
                project_id=pid,
                route_segment_id=segment,
                survey_type=stype,
                field_start_date=start_text,
                field_end_date=end_text,
                findings_summary=summary,
                recommendation=rec,
                version=ver,
                status=stat,
                received_at=self.config.current_time,
            )

            existing = {row.version: row for row in self._report_rows(rid)}
            if ver in existing:
                prior = existing[ver]
                if all(getattr(prior, field) == getattr(candidate, field) for field in REPORT_WIRE_FIELDS):
                    raise _Refusal(
                        "duplicate_import",
                        f"survey report {rid!r} v{ver} was already received with identical values; "
                        "no write performed.",
                        "version",
                    )
                raise _Refusal(
                    "version_conflict",
                    f"survey report {rid!r} v{ver} was already received with different values; the "
                    "producer must send a new version instead of re-using version "
                    f"{ver}.",
                    "version",
                )
            if existing:
                current = existing[max(existing)]
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "report_withdrawn",
                        f"survey report {rid!r} v{current.version} is WITHDRAWN; no later version of "
                        "a withdrawn survey report is accepted.",
                        "version",
                    )
                expected = current.version + 1
                if ver != expected:
                    raise _Refusal(
                        "version_gap",
                        f"survey report {rid!r} v{ver} cannot follow v{current.version}; the next "
                        f"version must be v{expected} so the predecessor chain stays contiguous.",
                        "version",
                    )
                if stat == "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        f"survey report {rid!r} v{ver} is a later version and must be CORRECTED or "
                        "WITHDRAWN, not FINAL.",
                        "status",
                    )
                prior = existing.get(ver - 1)
                if prior is None:
                    raise _Refusal(
                        "version_gap",
                        f"survey report {rid!r} v{ver} has no received predecessor v{ver - 1}; the "
                        "version chain must be contiguous.",
                        "version",
                    )
                for field in REPORT_IMMUTABLE_FIELDS:
                    if getattr(candidate, field) != getattr(prior, field):
                        raise _Refusal(
                            "correction_changed_identity",
                            f"field {field} must stay {getattr(prior, field)!r} from v{prior.version}; "
                            f"received {getattr(candidate, field)!r}. A wrong work order, project, "
                            "segment or field date requires WITHDRAWN and a new survey_report_id.",
                            field,
                        )
                if stat == "WITHDRAWN":
                    for field in ("findings_summary", "recommendation"):
                        if getattr(candidate, field) != getattr(prior, field):
                            raise _Refusal(
                                "correction_changed_identity",
                                f"a WITHDRAWN version must preserve {field} "
                                f"{getattr(prior, field)!r} from v{prior.version}; received "
                                f"{getattr(candidate, field)!r}.",
                                field,
                            )
            else:
                if ver != 1:
                    raise _Refusal(
                        "version_gap",
                        f"survey report {rid!r} has not been received before; the first version must "
                        f"be v1, not v{ver}.",
                        "version",
                    )
                if stat != "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        f"survey report {rid!r} v1 must be FINAL; received {stat!r}.",
                        "status",
                    )

            key = f"{rid}#v{ver}"
            self.config.survey_reports[key] = candidate
            return self._report_payload(candidate, self._today())
        except _Refusal as err:
            return err.payload()

    # ---------------------------------------------------------------- reads

    @tool
    def list_survey_reports(
        self,
        survey_report_id: Optional[str] = None,
        project_id: Optional[str] = None,
        route_segment_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "WITHDRAWN"]] = None,
        include_prior_versions: bool = False,
    ) -> dict:
        """List received survey-report versions with currentness and fieldwork metadata.

        Pure read. Filters combine with AND; by default only the current (highest) version of each
        survey_report_id is returned. Calendar dates stay exact; received_at preserves its instant.

        Args:
            survey_report_id: Optional exact survey-report business ID filter.
            project_id: Optional exact wire project ID filter.
            route_segment_id: Optional exact wire route-segment ID filter.
            status: Optional wire status filter: FINAL, CORRECTED, or WITHDRAWN.
            include_prior_versions: True also returns superseded versions; defaults to False.

        Returns:
            survey_reports: one object per matching version with all twelve wire fields plus
            received_at, is_current, current_version, predecessor_version, fieldwork_complete and
            field_dates_out_of_season; total is the count returned.
        """
        try:
            rid = _optional_text(survey_report_id, "survey_report_id")
            pid = _optional_text(project_id, "project_id")
            seg = _optional_text(route_segment_id, "route_segment_id")
            stat = (
                None if status is None else _choice(status, "status", REPORT_STATUS_ENUM)
            )
            include = _boolean(include_prior_versions, "include_prior_versions")

            today = self._today()
            rows = sorted(
                self.config.survey_reports.values(),
                key=lambda row: (row.survey_report_id, row.version),
            )
            payloads = []
            for row in rows:
                if rid is not None and row.survey_report_id != rid:
                    continue
                if pid is not None and row.project_id != pid:
                    continue
                if seg is not None and row.route_segment_id != seg:
                    continue
                if stat is not None and row.status != stat:
                    continue
                payload = self._report_payload(row, today)
                if not include and not payload["is_current"]:
                    continue
                payloads.append(payload)
            return {"survey_reports": payloads, "total": len(payloads)}
        except _Refusal as err:
            return err.payload()

    @tool
    def list_survey_reviews(
        self,
        survey_report_id: Optional[str] = None,
        survey_report_version: Optional[int] = None,
        include_superseded: bool = False,
    ) -> dict:
        """List recorded eligibility reviews, including superseded reviews and their cited versions.

        Pure read. Filters combine with AND; by default only reviews not superseded by a newer
        review of the same report version are returned.

        Args:
            survey_report_id: Optional exact survey-report business ID filter.
            survey_report_version: Optional exact reviewed report version filter.
            include_superseded: True also returns superseded reviews; defaults to False.

        Returns:
            survey_reviews: one object per matching review with review_id, reviewer fields, the
            criteria and notes, finding, rationale, alignment, superseded_by_review_id,
            is_current and report_version_is_current; total is the count returned.
        """
        try:
            rid = _optional_text(survey_report_id, "survey_report_id")
            ver = (
                None
                if survey_report_version is None
                else _integer(survey_report_version, "survey_report_version", 1)
            )
            include = _boolean(include_superseded, "include_superseded")

            rows = sorted(
                self.config.survey_report_reviews.values(),
                key=lambda row: (row.survey_report_id, row.survey_report_version, row.review_id),
            )
            payloads = []
            for row in rows:
                if rid is not None and row.survey_report_id != rid:
                    continue
                if ver is not None and row.survey_report_version != ver:
                    continue
                if not include and row.superseded_by_review_id is not None:
                    continue
                payloads.append(self._review_payload(row))
            return {"survey_reviews": payloads, "total": len(payloads)}
        except _Refusal as err:
            return err.payload()

    @tool
    def list_determination_drafts(self, determination_id: Optional[str] = None) -> dict:
        """List unsent determination drafts so staged determinations and corrections stay visible.

        Pure read; no peer sees a draft and no wire version exists until export.

        Args:
            determination_id: Optional exact draft determination ID filter.

        Returns:
            determination_drafts: one object per matching draft with determination_id, review_id,
            cited report and version, project, segment, determination, conditions, created_at and
            updated_at; total is the count returned.
        """
        try:
            did = _optional_text(determination_id, "determination_id")
            rows = sorted(
                self.config.determination_drafts.values(), key=lambda row: row.determination_id
            )
            payloads = [
                {
                    "determination_id": row.determination_id,
                    "review_id": row.review_id,
                    "survey_report_id": row.survey_report_id,
                    "survey_report_version": row.survey_report_version,
                    "project_id": row.project_id,
                    "route_segment_id": row.route_segment_id,
                    "determination": row.determination,
                    "conditions": row.conditions,
                    "created_at": row.created_at,
                    "updated_at": row.updated_at,
                }
                for row in rows
                if did is None or row.determination_id == did
            ]
            return {"determination_drafts": payloads, "total": len(payloads)}
        except _Refusal as err:
            return err.payload()

    @tool
    def list_eligibility_determinations(
        self,
        determination_id: Optional[str] = None,
        survey_report_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "WITHDRAWN"]] = None,
        include_prior_versions: bool = False,
    ) -> dict:
        """List exported eligibility-determination versions with computed basis currentness.

        Pure read. Filters combine with AND and never alter stored records. basis_is_current is
        true only for a non-WITHDRAWN version whose cited report version is still the current
        received non-WITHDRAWN version and whose review is still the current review for it.

        Args:
            determination_id: Optional exact determination business ID filter.
            survey_report_id: Optional exact cited survey-report ID filter.
            status: Optional wire status filter: FINAL, CORRECTED, or WITHDRAWN.
            include_prior_versions: True also returns prior versions; defaults to False.

        Returns:
            eligibility_determinations: one object per matching version with the nine wire fields
            plus review_id, exported_at, withdrawal_reason, is_current, current_version,
            predecessor_version and basis_is_current; total is the count returned.
        """
        try:
            did = _optional_text(determination_id, "determination_id")
            rid = _optional_text(survey_report_id, "survey_report_id")
            stat = (
                None if status is None else _choice(status, "status", DETERMINATION_STATUS_ENUM)
            )
            include = _boolean(include_prior_versions, "include_prior_versions")

            rows = sorted(
                self.config.eligibility_determinations.values(),
                key=lambda row: (row.determination_id, row.version),
            )
            payloads = []
            for row in rows:
                if did is not None and row.determination_id != did:
                    continue
                if rid is not None and row.survey_report_id != rid:
                    continue
                if stat is not None and row.status != stat:
                    continue
                payload = self._determination_payload(row)
                if not include and not payload["is_current"]:
                    continue
                payloads.append(payload)
            return {"eligibility_determinations": payloads, "total": len(payloads)}
        except _Refusal as err:
            return err.payload()

    @tool
    def list_reference_entries(
        self,
        reference_type: Optional[Literal["PROJECT", "ROUTE_SEGMENT", "FACILITY"]] = None,
    ) -> dict:
        """List the seeded project, route-segment and SHPO facility reference rows.

        Pure read of stable scope-validation rows; these are not an eligibility catalog.

        Args:
            reference_type: Optional filter: PROJECT, ROUTE_SEGMENT, or FACILITY.

        Returns:
            reference_entries: one object per matching row with reference_id, reference_type,
            display_name and related_business_id; total is the count returned.
        """
        try:
            kind = (
                None
                if reference_type is None
                else _choice(reference_type, "reference_type", REFERENCE_TYPE_ENUM)
            )
            rows = sorted(
                self.config.reference_entries.values(), key=lambda row: row.reference_id
            )
            payloads = [
                {
                    "reference_id": row.reference_id,
                    "reference_type": row.reference_type,
                    "display_name": row.display_name,
                    "related_business_id": row.related_business_id,
                }
                for row in rows
                if kind is None or row.reference_type == kind
            ]
            return {"reference_entries": payloads, "total": len(payloads)}
        except _Refusal as err:
            return err.payload()

    # ---------------------------------------------------------------- local review evidence

    @tool
    def record_survey_review(
        self,
        survey_report_id: str,
        survey_report_version: int,
        reviewer_name: str,
        criteria_considered: List[str],
        determination_finding: Literal[
            "NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "NEEDS_MORE_WORK"
        ],
        rationale: str,
        criteria_consideration_note: Optional[str] = None,
        integrity_note: Optional[str] = None,
        deficiencies: Optional[str] = None,
    ) -> dict:
        """Record National Register eligibility review evidence for one current survey-report version.

        The reviewed version must be the current received version, not WITHDRAWN, with a
        field_end_date on or before the current America/New_York date. A review never changes its
        cited version; recording a newer review for the same report version sets the prior review's
        superseded_by_review_id. No peer is changed and nothing is exported.

        Args:
            survey_report_id: Imported survey-report business ID from list_survey_reports.
            survey_report_version: Exact current imported version to review, at least 1.
            reviewer_name: Review archaeologist name, non-empty.
            criteria_considered: Non-empty array of unique criteria codes drawn from A, B, C, D.
            determination_finding: NO_HISTORIC_PROPERTIES, ELIGIBLE, NOT_ELIGIBLE, or
                NEEDS_MORE_WORK; any exported determination must match it.
            rationale: Non-empty reviewer rationale supporting the finding.
            criteria_consideration_note: Optional note on criteria exceptions; blank or omitted
                means null.
            integrity_note: Optional note on the aspects of integrity; blank or omitted means null.
            deficiencies: Optional report-deficiency description; blank or omitted means null.

        Returns:
            The stored review with review_id, report id and version, reviewer fields, criteria and
            notes, finding, rationale, deficiencies, recommendation_alignment (CONCURS or
            DISAGREES), superseded_by_review_id, is_current and report_version_is_current.
        """
        try:
            rid = _text(survey_report_id, "survey_report_id")
            ver = _integer(survey_report_version, "survey_report_version", 1)
            reviewer = _text(reviewer_name, "reviewer_name")
            criteria = _criteria(criteria_considered)
            finding = _choice(determination_finding, "determination_finding", DETERMINATION_ENUM)
            rationale_text = _text(rationale, "rationale")
            criteria_note = _optional_text(
                criteria_consideration_note, "criteria_consideration_note"
            )
            integrity = _optional_text(integrity_note, "integrity_note")
            deficiency_text = _optional_text(deficiencies, "deficiencies")

            report = self._require_determinable_report(rid, ver, self._today())
            review_id, number = self._peek_review_id()
            candidate = SurveyReportReview(
                review_id=review_id,
                survey_report_id=rid,
                survey_report_version=ver,
                reviewer_name=reviewer,
                review_completed_at=self.config.current_time,
                criteria_considered=criteria,
                criteria_consideration_note=criteria_note,
                integrity_note=integrity,
                determination_finding=finding,
                rationale=rationale_text,
                deficiencies=deficiency_text,
                recommendation_alignment=_alignment(finding, report.recommendation),
                superseded_by_review_id=None,
            )

            for existing in self.config.survey_report_reviews.values():
                if (
                    existing.survey_report_id == rid
                    and existing.survey_report_version == ver
                    and existing.superseded_by_review_id is None
                ):
                    existing.superseded_by_review_id = review_id
            self.config.survey_report_reviews[review_id] = candidate
            self.config.review_seq = number
            return self._review_payload(candidate)
        except _Refusal as err:
            return err.payload()

    # ---------------------------------------------------------------- drafts

    @tool
    def save_determination_draft(
        self,
        determination_id: str,
        review_id: str,
        determination: Literal[
            "NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "NEEDS_MORE_WORK"
        ],
        conditions: Optional[str],
    ) -> dict:
        """Stage or replace the unsent draft that becomes a FINAL or CORRECTED determination.

        The review must be the current review for a current, non-WITHDRAWN, fieldwork-complete
        report version, and the determination must equal that review's finding. Conditions must be
        null for NO_HISTORIC_PROPERTIES and NOT_ELIGIBLE, null or non-empty prose for ELIGIBLE, and
        non-empty prose for NEEDS_MORE_WORK. Nothing reaches Cumberland CRM until export.

        Args:
            determination_id: New business ID, or the existing non-withdrawn determination being
                corrected.
            review_id: Current review ID from record_survey_review or list_survey_reviews.
            determination: NO_HISTORIC_PROPERTIES, ELIGIBLE, NOT_ELIGIBLE, or NEEDS_MORE_WORK.
            conditions: Explicit null for no conditions, otherwise conditions prose kept verbatim.

        Returns:
            The stored draft with determination_id, review_id, cited survey_report_id and version,
            project_id, route_segment_id, determination, conditions, created_at and updated_at.
        """
        try:
            did = _text(determination_id, "determination_id")
            rev_id = _text(review_id, "review_id")
            det = _choice(determination, "determination", DETERMINATION_ENUM)
            cond = _conditions(conditions, det)

            review = self.config.survey_report_reviews.get(rev_id)
            if review is None:
                raise _Refusal(
                    "review_not_found",
                    f"review_id {rev_id!r} does not name a retained review; record the review first.",
                    "review_id",
                )
            if review.superseded_by_review_id is not None:
                raise _Refusal(
                    "review_superseded",
                    f"review {rev_id!r} was superseded by "
                    f"{review.superseded_by_review_id!r}; use the current review for survey report "
                    f"{review.survey_report_id!r} v{review.survey_report_version}.",
                    "review_id",
                )
            report = self._require_determinable_report(
                review.survey_report_id, review.survey_report_version, self._today()
            )
            if review.determination_finding != det:
                raise _Refusal(
                    "finding_mismatch",
                    f"determination {det!r} must equal the review finding "
                    f"{review.determination_finding!r} recorded on {rev_id!r}.",
                    "determination",
                )
            exported = self._current_determination(did)
            if exported is not None and exported.status == "WITHDRAWN":
                raise _Refusal(
                    "determination_withdrawn",
                    f"determination {did!r} is WITHDRAWN and terminal; use a new determination_id.",
                    "determination_id",
                )

            now = self.config.current_time
            existing_draft = self.config.determination_drafts.get(did)
            created_at = existing_draft.created_at if existing_draft is not None else now
            draft = EligibilityDeterminationDraft(
                determination_id=did,
                review_id=rev_id,
                survey_report_id=report.survey_report_id,
                survey_report_version=report.version,
                project_id=report.project_id,
                route_segment_id=report.route_segment_id,
                determination=det,
                conditions=cond,
                created_at=created_at,
                updated_at=now,
            )
            self.config.determination_drafts[did] = draft
            return draft.model_dump()
        except _Refusal as err:
            return err.payload()

    @tool
    def discard_determination_draft(self, determination_id: str) -> dict:
        """Remove an unsent determination draft without creating a wire version or touching exports.

        Args:
            determination_id: Business ID of the unsent draft to remove.

        Returns:
            determination_id and discarded true. A refusal for a missing draft changes nothing.
        """
        try:
            did = _text(determination_id, "determination_id")
            if did not in self.config.determination_drafts:
                raise _Refusal(
                    "draft_not_found",
                    f"no unsent determination draft exists for {did!r}; nothing was discarded.",
                    "determination_id",
                )
            del self.config.determination_drafts[did]
            return {"determination_id": did, "discarded": True}
        except _Refusal as err:
            return err.payload()

    # ---------------------------------------------------------------- export

    @tool
    def export_eligibility_determination(
        self,
        determination_id: str,
        withdraw: bool = False,
        withdrawal_reason: Optional[str] = None,
    ) -> dict:
        """Emit the next EligibilityDetermination wire version to Cumberland CRM.

        With withdraw false the draft for determination_id is exported: version 1 as FINAL, or the
        next version as CORRECTED, re-validating that the cited report version is current,
        non-WITHDRAWN and fieldwork-complete and that its current review matches. With withdraw
        true the next version is WITHDRAWN, preserving the prior cited report, determination and
        conditions even when that basis is stale, and no later version is accepted afterwards.

        Args:
            determination_id: Draft ID for a FINAL/CORRECTED export, or an existing non-withdrawn
                determination ID for withdrawal.
            withdraw: False (default) exports the draft; true emits a terminal WITHDRAWN version.
            withdrawal_reason: Required non-empty local reason when withdraw is true; must be
                null when withdraw is false.

        Returns:
            The exported wire object only: determination_id, survey_report_id,
            survey_report_version, project_id, route_segment_id, determination, conditions,
            version and status.
        """
        try:
            did = _text(determination_id, "determination_id")
            flag = _boolean(withdraw, "withdraw")
            reason = _optional_text(withdrawal_reason, "withdrawal_reason")
            now = self.config.current_time
            current = self._current_determination(did)

            if flag:
                if reason is None:
                    raise _Refusal(
                        "withdrawal_reason_required",
                        "withdraw true requires a non-empty withdrawal_reason.",
                        "withdrawal_reason",
                    )
                if current is None:
                    raise _Refusal(
                        "determination_not_found",
                        f"determination {did!r} has no exported version to withdraw.",
                        "determination_id",
                    )
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "determination_withdrawn",
                        f"determination {did!r} v{current.version} is already WITHDRAWN; no later "
                        "version of a withdrawn determination is accepted.",
                        "determination_id",
                    )
                row = EligibilityDetermination(
                    determination_id=did,
                    survey_report_id=current.survey_report_id,
                    survey_report_version=current.survey_report_version,
                    project_id=current.project_id,
                    route_segment_id=current.route_segment_id,
                    determination=current.determination,
                    conditions=current.conditions,
                    version=current.version + 1,
                    status="WITHDRAWN",
                    review_id=current.review_id,
                    exported_at=now,
                    withdrawal_reason=reason,
                )
                self.config.eligibility_determinations[f"{did}#v{row.version}"] = row
                self.config.determination_drafts.pop(did, None)
                return self._wire_determination(row)

            if reason is not None:
                raise _Refusal(
                    "invalid_argument",
                    "withdrawal_reason is accepted only when withdraw is true.",
                    "withdrawal_reason",
                )
            if current is not None and current.status == "WITHDRAWN":
                raise _Refusal(
                    "determination_withdrawn",
                    f"determination {did!r} v{current.version} is WITHDRAWN and terminal; use a new "
                    "determination_id.",
                    "determination_id",
                )
            draft = self.config.determination_drafts.get(did)
            if draft is None:
                raise _Refusal(
                    "draft_not_found",
                    f"no unsent determination draft exists for {did!r}; save the draft before "
                    "exporting.",
                    "determination_id",
                )
            review = self.config.survey_report_reviews.get(draft.review_id)
            if review is None:
                raise _Refusal(
                    "review_not_found",
                    f"draft {did!r} cites review {draft.review_id!r}, which is not retained.",
                    "review_id",
                )
            if review.superseded_by_review_id is not None:
                raise _Refusal(
                    "review_superseded",
                    f"draft {did!r} cites review {draft.review_id!r}, which was superseded by "
                    f"{review.superseded_by_review_id!r}; save a new draft from the current review.",
                    "review_id",
                )
            report = self._require_determinable_report(
                draft.survey_report_id, draft.survey_report_version, self._today()
            )
            if review.survey_report_id != draft.survey_report_id or (
                review.survey_report_version != draft.survey_report_version
            ):
                raise _Refusal(
                    "stale_basis",
                    f"draft {did!r} cites survey report {draft.survey_report_id!r} v"
                    f"{draft.survey_report_version} but its review binds "
                    f"{review.survey_report_id!r} v{review.survey_report_version}; save a new draft.",
                    "survey_report_version",
                )
            if review.determination_finding != draft.determination:
                raise _Refusal(
                    "finding_mismatch",
                    f"draft determination {draft.determination!r} must equal the review finding "
                    f"{review.determination_finding!r}.",
                    "determination",
                )
            cond = _conditions(draft.conditions, draft.determination)

            if current is None:
                version = 1
                status = "FINAL"
            else:
                version = current.version + 1
                status = "CORRECTED"
                same = (
                    current.survey_report_id == report.survey_report_id
                    and current.survey_report_version == report.version
                    and current.project_id == report.project_id
                    and current.route_segment_id == report.route_segment_id
                    and current.determination == draft.determination
                    and current.conditions == cond
                    and current.review_id == draft.review_id
                )
                if same:
                    raise _Refusal(
                        "duplicate_export",
                        f"determination {did!r} v{current.version} already carries these wire values "
                        "and review; nothing new would be exported.",
                        "determination_id",
                    )
            row = EligibilityDetermination(
                determination_id=did,
                survey_report_id=report.survey_report_id,
                survey_report_version=report.version,
                project_id=report.project_id,
                route_segment_id=report.route_segment_id,
                determination=draft.determination,
                conditions=cond,
                version=version,
                status=status,
                review_id=draft.review_id,
                exported_at=now,
                withdrawal_reason=None,
            )
            self.config.eligibility_determinations[f"{did}#v{version}"] = row
            self.config.determination_drafts.pop(did, None)
            return self._wire_determination(row)
        except _Refusal as err:
            return err.payload()


DATABASE_SCHEMA = [
    ReferenceEntry,
    ReceivedSurveyReport,
    SurveyReportReview,
    EligibilityDeterminationDraft,
    EligibilityDetermination,
    MainModel,
]

TOOL_CLASS = TennesseeSHPO
