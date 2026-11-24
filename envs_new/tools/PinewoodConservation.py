"""Pinewood Conservation's condition-evidence desk (HarborlightExhibition ecosystem).

Imports Kingsport Museum's versioned condition-assessment requests, drafts and
issues one-object condition reports, and corrects, voids or replaces them while
preserving every received wire version.
"""

import calendar
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


RequestStatus = Literal["PENDING", "WITHDRAWN"]
ReportStatus = Literal["FINAL", "VOID"]
ConditionGrade = Literal["STABLE", "FRAGILE", "UNSTABLE"]

GRADES: List[str] = ["STABLE", "FRAGILE", "UNSTABLE"]
REQUEST_STATUSES: List[str] = ["PENDING", "WITHDRAWN"]
REPORT_STATUSES: List[str] = ["FINAL", "VOID"]
REVIEW_INTERVAL_MONTHS: Dict[str, int] = {"STABLE": 6, "FRAGILE": 3, "UNSTABLE": 1}
OBSERVATION_PROMPTS: List[str] = [
    "Surface or paint layer and support",
    "Frame, housing or binding",
    "Inscriptions and labels",
    "Previous repair",
    "Areas distinct from undamaged condition",
    "Handling, packing or display restrictions",
]


# ---------------------------------------------------------------------------
# Time helpers. The only clock is current_time in state.
# ---------------------------------------------------------------------------

try:  # pragma: no cover - depends on host tzdata
    from zoneinfo import ZoneInfo

    _NY_ZONE = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NY_ZONE = None


class _ToolError(Exception):
    """Internal refusal carrying the simulator-local error envelope."""

    def __init__(self, code: str, message: str, field: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _refuse(code: str, message: str, field: str = "") -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value: object) -> bool:
    return isinstance(value, str)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _to_ny(moment: datetime) -> datetime:
    """Convert an aware instant to America/New_York wall time."""
    if _NY_ZONE is not None:
        return moment.astimezone(_NY_ZONE)
    utc = moment.astimezone(timezone.utc)
    start = _nth_sunday(utc.year, 3, 2)
    end = _nth_sunday(utc.year, 11, 1)
    dst_start = datetime(start.year, start.month, start.day, 7, tzinfo=timezone.utc)
    dst_end = datetime(end.year, end.month, end.day, 6, tzinfo=timezone.utc)
    hours = -4 if dst_start <= utc < dst_end else -5
    return utc.astimezone(timezone(timedelta(hours=hours)))


def _parse_instant(value: object, field: str) -> datetime:
    if not _is_text(value) or not value.strip():
        raise _ToolError("invalid_timestamp", f"{field} must be an ISO 8601 UTC timestamp such as 2026-08-11T16:45:00Z.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError("invalid_timestamp", f"{field} must be an ISO 8601 UTC timestamp such as 2026-08-11T16:45:00Z; received {value!r}.", field)
    if moment.tzinfo is None:
        raise _ToolError("invalid_timestamp", f"{field} must carry a UTC offset (a trailing Z or +00:00); received {value!r}.", field)
    return moment.astimezone(timezone.utc)


def _parse_date(value: object, field: str) -> date:
    if not _is_text(value) or len(value) != 10:
        raise _ToolError("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form; received {value!r}.", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _ToolError("invalid_date", f"{field} must be a real calendar date in YYYY-MM-DD form; received {value!r}.", field)


def _add_months(day: date, months: int) -> date:
    index = day.month - 1 + months
    year = day.year + index // 12
    month = index % 12 + 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last))


def _derive_review_date(observed_at: str, grade: str) -> str:
    observed_date = _to_ny(_parse_instant(observed_at, "observed_at")).date()
    months = REVIEW_INTERVAL_MONTHS.get(grade, REVIEW_INTERVAL_MONTHS["STABLE"])
    return _add_months(observed_date, months).isoformat()


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class ReceivedConditionRequest(BaseModel):
    """One received version of a Kingsport Museum condition-assessment request; peer-owned and immutable."""

    row_key: str = Field(description="Storage key of this received version, exactly '<condition_request_id>|v<version>'.")
    condition_request_id: str = Field(description="Kingsport's condition-request business ID, preserved verbatim.")
    version: int = Field(ge=1, description="Version of this condition-request document; the highest received version for the ID is current.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately prior version of the same condition_request_id; null at version 1.")
    replaces_id: Optional[str] = Field(default=None, description="Terminal WITHDRAWN condition_request_id replaced by this new-ID request; null when not a replacement.")
    status: RequestStatus = Field(description="Request status: PENDING or WITHDRAWN.")
    loan_request_id: str = Field(description="Referenced Kingsport loan-request business ID, stored verbatim.")
    loan_request_version: int = Field(ge=1, description="Version of the referenced loan request, stored verbatim.")
    borrower_museum_id: str = Field(description="Borrower museum ID, validated against the local institution reference.")
    lender_museum_id: str = Field(description="Lender museum ID; also the owner of every object in object_ids.")
    object_ids: List[str] = Field(default_factory=list, description="Non-empty unique catalog object IDs in scope for this request version.")
    requested_by: str = Field(description="Examination and report due date as an America/New_York calendar date (YYYY-MM-DD).")
    requested_at: str = Field(description="Request creation instant as ISO 8601 UTC.")
    received_at: str = Field(description="Local import instant as ISO 8601 UTC; outside the wire.")


class ConditionReportDraft(BaseModel):
    """Unsent, editable one-object examination record; it never reaches Kingsport until issued."""

    condition_report_id: str = Field(description="Allocated local report business ID in format CRP-YYYY-NNNN; reusable while still a draft.")
    version: int = Field(default=1, ge=1, description="Always 1 while the record is a draft.")
    predecessor_version: Optional[int] = Field(default=None, description="Always null while the record is a draft.")
    replaces_id: Optional[str] = Field(default=None, description="Always null while the record is a draft.")
    condition_request_id: str = Field(description="Received condition request ID cited by the draft.")
    condition_request_version: int = Field(ge=1, description="Received condition-request version actually held locally and cited by the draft.")
    lender_museum_id: str = Field(description="Lender museum ID derived from the cited received request; never caller-entered.")
    object_id: str = Field(description="One catalog object ID contained in the cited request version's object_ids.")
    observed_at: str = Field(description="True examination instant as ISO 8601 UTC, stored verbatim.")
    condition_grade: ConditionGrade = Field(description="Closed grade vocabulary: STABLE, FRAGILE or UNSTABLE.")
    observation: str = Field(description="Non-empty narrative observation stored verbatim.")
    next_review_date: str = Field(description="Future America/New_York calendar date strictly after observed_at's New York date.")
    examiner_id: str = Field(description="Local examiner stamped from the signed-in ExaminerRecord; not transmitted on the wire.")
    examination_location: str = Field(description="Local examination location derived from the lender museum; not transmitted on the wire.")


class ConditionReport(BaseModel):
    """One immutable, versioned condition-report version exported to Kingsport Museum."""

    row_key: str = Field(description="Storage key of this report version, exactly '<condition_report_id>|v<version>'.")
    condition_report_id: str = Field(description="Report business ID in format CRP-YYYY-NNNN; corrections and voids keep it, replacements allocate a new one.")
    version: int = Field(ge=1, description="Version of this report document; the highest version for the ID is current.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately prior version of the same condition_report_id; null only at version 1.")
    replaces_id: Optional[str] = Field(default=None, description="Terminal VOID report ID replaced by this new-ID report; null when not a replacement.")
    status: ReportStatus = Field(description="Report status: FINAL or VOID.")
    condition_request_id: str = Field(description="Received condition request ID that authorized the examination.")
    condition_request_version: int = Field(ge=1, description="Received condition-request version cited by the report; corrections retain it.")
    lender_museum_id: str = Field(description="Lender museum ID derived from the cited received request.")
    object_id: str = Field(description="One catalog object ID examined; fixed across corrections, changed only by a replacement.")
    observed_at: str = Field(description="True examination instant as ISO 8601 UTC; fixed across corrections, changed only by a replacement.")
    condition_grade: ConditionGrade = Field(description="Closed grade vocabulary: STABLE, FRAGILE or UNSTABLE.")
    observation: str = Field(description="Non-empty narrative observation stored verbatim.")
    next_review_date: str = Field(description="America/New_York calendar date strictly after observed_at's New York date.")
    issued_at: str = Field(description="Export instant as ISO 8601 UTC; at or after observed_at.")
    examiner_id: str = Field(description="Local examiner stamped from the signed-in ExaminerRecord; not transmitted on the wire.")
    examination_location: str = Field(description="Local examination location; not transmitted on the wire.")


class CatalogObjectRecord(BaseModel):
    """Read-only lender-owned object reference; catalog presence never authorizes examination."""

    object_id: str = Field(description="Shared object business ID, such as OBJ-K-114.")
    title: str = Field(description="Object title used for examination context.")
    object_date: str = Field(description="Object date or date range as a display string.")
    medium: str = Field(description="Object medium or material description.")
    appraised_value_usd: int = Field(ge=0, description="Simulator-seeded plausible appraised value in whole USD; not a verified source value.")
    lender_museum_id: str = Field(description="Owning lender museum ID; must match the received request's lender_museum_id.")


class InstitutionRecord(BaseModel):
    """Read-only museum reference for the parties named on received requests."""

    museum_id: str = Field(description="Museum business ID, such as HM-US-001 or KM-GB-014.")
    name: str = Field(description="Museum display name.")
    role: str = Field(description="Party role in this loan circuit: borrower or lender.")


class ExaminerRecord(BaseModel):
    """Local profile of a conservator on the Pinewood roster."""

    examiner_id: str = Field(description="Local examiner identifier, such as EXM-PW-01.")
    name: str = Field(description="Conservator name printed on local readback.")
    role: str = Field(description="Conservator job title, such as Objects Conservator.")


def _seed_catalog() -> Dict[str, CatalogObjectRecord]:
    rows = [
        CatalogObjectRecord(object_id="OBJ-K-114", title="Bronze sextant 1841", object_date="1841", medium="bronze", appraised_value_usd=1250000, lender_museum_id="KM-GB-014"),
        CatalogObjectRecord(object_id="OBJ-K-118", title="Whaling logbook 1837", object_date="1837", medium="ink on paper, leather binding", appraised_value_usd=820000, lender_museum_id="KM-GB-014"),
        CatalogObjectRecord(object_id="OBJ-K-121", title="Harbor chart 1852", object_date="1852", medium="engraving on laid paper", appraised_value_usd=1450000, lender_museum_id="KM-GB-014"),
    ]
    return {row.object_id: row for row in rows}


def _seed_institutions() -> Dict[str, InstitutionRecord]:
    rows = [
        InstitutionRecord(museum_id="HM-US-001", name="Harborlight Museum", role="borrower"),
        InstitutionRecord(museum_id="KM-GB-014", name="Kingsport Museum", role="lender"),
    ]
    return {row.museum_id: row for row in rows}


def _seed_examiners() -> Dict[str, ExaminerRecord]:
    rows = [
        ExaminerRecord(examiner_id="EXM-PW-01", name="Dr. Lena Ortiz", role="Objects Conservator"),
        ExaminerRecord(examiner_id="EXM-PW-02", name="Theo Marsh", role="Assistant Objects Conservator"),
    ]
    return {row.examiner_id: row for row in rows}


class PinewoodConservationState(BaseModel):
    """Complete persisted state of the Pinewood Conservation condition-evidence desk."""

    current_time: str = Field(default="2026-08-03T13:00:00+00:00", description="Runtime-owned ISO 8601 UTC clock and the only source of 'now'.")
    signed_in_examiner_id: str = Field(default="EXM-PW-01", description="Local examiner profile stamped on every examination record; not a selectable persona.")
    received_condition_requests: Dict[str, ReceivedConditionRequest] = Field(default_factory=dict, description="Peer-owned received request versions keyed by '<condition_request_id>|v<version>'.")
    condition_reports: Dict[str, ConditionReport] = Field(default_factory=dict, description="Issued report versions keyed by '<condition_report_id>|v<version>'.")
    condition_reports_drafts: Dict[str, ConditionReportDraft] = Field(default_factory=dict, description="Unsent editable report drafts keyed by condition_report_id.")
    catalog_objects: Dict[str, CatalogObjectRecord] = Field(default_factory=_seed_catalog, description="Read-only lender-owned object catalog keyed by object_id.")
    institutions: Dict[str, InstitutionRecord] = Field(default_factory=_seed_institutions, description="Read-only museum reference keyed by museum_id.")
    examiners: Dict[str, ExaminerRecord] = Field(default_factory=_seed_examiners, description="Local conservator roster keyed by examiner_id.")


DATABASE_SCHEMA = [
    ReceivedConditionRequest,
    ConditionReportDraft,
    ConditionReport,
    CatalogObjectRecord,
    InstitutionRecord,
    ExaminerRecord,
    PinewoodConservationState,
]


AUTHORING_POLICY = {
    "seed": [
        "/received_condition_requests",
        "/condition_reports",
        "/condition_reports_drafts",
    ],
    "advance": [],
    "protected": [
        "/received_condition_requests/*/condition_request_id",
        "/received_condition_requests/*/version",
        "/received_condition_requests/*/received_at",
        "/condition_reports/*/condition_report_id",
        "/condition_reports/*/version",
        "/condition_reports/*/issued_at",
    ],
    "collections": {
        "/received_condition_requests": {"key": "row_key"},
        "/condition_reports": {"key": "row_key"},
        "/condition_reports_drafts": {"key": "condition_report_id"},
    },
}


def _rows(state: dict, pointer: str) -> dict:
    value = state.get(pointer) or {}
    if not isinstance(value, dict):
        raise ValueError(f"{pointer} must be an object keyed by its row key.")
    return value


def _require_request_version(received: dict, pointer: str, record: dict) -> dict:
    cited = received.get(f"{record.get('condition_request_id')}|v{record.get('condition_request_version')}")
    if cited is None:
        raise ValueError(
            f"{pointer} {record.get('condition_report_id')} cites condition request "
            f"{record.get('condition_request_id')} version {record.get('condition_request_version')}, which has not been received; "
            f"receive that version through import_condition_request first."
        )
    return cited


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring. Pure; never mutates its inputs."""
    before_received = _rows(before, "received_condition_requests")
    received = _rows(after, "received_condition_requests")
    reports = _rows(after, "condition_reports")
    drafts = _rows(after, "condition_reports_drafts")
    catalog = _rows(after, "catalog_objects")
    institutions = _rows(after, "institutions")

    for key, record in before_received.items():
        if key not in received:
            raise ValueError(f"received condition request {key} is peer-owned history and cannot be deleted or replaced by {mode}.")
        if received[key] != record:
            raise ValueError(f"received condition request {key} is immutable; receive a new version instead of editing it.")

    for key, record in received.items():
        expected = f"{record.get('condition_request_id')}|v{record.get('version')}"
        if key != expected:
            raise ValueError(f"received condition request row {key} must be stored under '{expected}'.")
        if record.get("status") not in REQUEST_STATUSES:
            raise ValueError(f"received condition request {key} status must be one of {', '.join(REQUEST_STATUSES)}; received {record.get('status')!r}.")
        version = record.get("version")
        predecessor = record.get("predecessor_version")
        if version == 1 and predecessor is not None:
            raise ValueError(f"received condition request {key} is version 1 and must carry predecessor_version null; received {predecessor!r}.")
        if version and version > 1 and predecessor != version - 1:
            raise ValueError(f"received condition request {key} at version {version} must carry predecessor_version {version - 1}; received {predecessor!r}.")
        for museum_key in ("borrower_museum_id", "lender_museum_id"):
            if record.get(museum_key) not in institutions:
                raise ValueError(f"received condition request {key} {museum_key} {record.get(museum_key)!r} is not in the institution reference ({', '.join(sorted(institutions))}).")
        objects = record.get("object_ids") or []
        if not objects:
            raise ValueError(f"received condition request {key} object_ids must list at least one catalog object.")
        for object_id in objects:
            if object_id not in catalog:
                raise ValueError(f"received condition request {key} object_ids contains {object_id!r}, which is not in the lender catalog ({', '.join(sorted(catalog))}).")

    by_report_id: Dict[str, List[dict]] = {}
    for key, record in reports.items():
        expected = f"{record.get('condition_report_id')}|v{record.get('version')}"
        if key != expected:
            raise ValueError(f"condition report row {key} must be stored under '{expected}'.")
        if record.get("status") not in REPORT_STATUSES:
            raise ValueError(f"condition report {key} status must be one of {', '.join(REPORT_STATUSES)}; received {record.get('status')!r}.")
        if record.get("condition_grade") not in GRADES:
            raise ValueError(f"condition report {key} condition_grade must be one of {', '.join(GRADES)}; received {record.get('condition_grade')!r}.")
        by_report_id.setdefault(record["condition_report_id"], []).append(record)
        cited = _require_request_version(received, "condition report", record)
        if record.get("object_id") not in (cited.get("object_ids") or []):
            raise ValueError(
                f"condition report {key} examines {record.get('object_id')!r}, which is not in the object_ids of "
                f"{cited.get('condition_request_id')} v{cited.get('version')} ({', '.join(cited.get('object_ids') or [])})."
            )
        if record.get("lender_museum_id") != cited.get("lender_museum_id"):
            raise ValueError(
                f"condition report {key} lender_museum_id must equal the citing request's lender {cited.get('lender_museum_id')!r}; received {record.get('lender_museum_id')!r}."
            )

    for report_id, versions in by_report_id.items():
        versions.sort(key=lambda row: row.get("version") or 0)
        voided_at = None
        for index, record in enumerate(versions):
            version = record.get("version")
            if version != index + 1:
                raise ValueError(f"condition report {report_id} versions must run 1, 2, 3 ... without gaps; found version {version} in position {index + 1}.")
            if version == 1 and record.get("predecessor_version") is not None:
                raise ValueError(f"condition report {report_id} v1 must carry predecessor_version null; received {record.get('predecessor_version')!r}.")
            if version > 1 and record.get("predecessor_version") != version - 1:
                raise ValueError(f"condition report {report_id} v{version} must carry predecessor_version {version - 1}; received {record.get('predecessor_version')!r}.")
            if voided_at is not None:
                raise ValueError(f"condition report {report_id} is terminal at v{voided_at} (VOID); v{version} cannot follow it. Issue a replacement with a new condition_report_id and replaces_id {report_id}.")
            if record.get("status") == "VOID":
                voided_at = version

    for report_id, versions in by_report_id.items():
        for record in versions:
            target = record.get("replaces_id")
            if not target:
                continue
            target_versions = by_report_id.get(target)
            if not target_versions:
                raise ValueError(f"condition report {report_id} replaces_id {target!r} is not a stored condition report.")
            target_current = sorted(target_versions, key=lambda row: row.get("version") or 0)[-1]
            if target_current.get("status") != "VOID":
                raise ValueError(f"condition report {report_id} replaces_id {target!r}, whose current status is {target_current.get('status')!r}; only a VOID terminal report can be replaced.")
            if target_current.get("condition_request_id") != record.get("condition_request_id"):
                raise ValueError(f"condition report {report_id} replaces {target!r} from condition request {target_current.get('condition_request_id')!r}; a replacement must keep condition_request_id {record.get('condition_request_id')!r}.")
            if (record.get("version") or 0) != 1 or record.get("predecessor_version") is not None:
                raise ValueError(f"condition report {report_id} is a replacement and must be version 1 with predecessor_version null.")

    finals: Dict[tuple, str] = {}
    for report_id, versions in by_report_id.items():
        current = sorted(versions, key=lambda row: row.get("version") or 0)[-1]
        if current.get("status") != "FINAL":
            continue
        scope = (current.get("condition_request_id"), current.get("condition_request_version"), current.get("object_id"))
        if scope in finals:
            raise ValueError(
                f"condition reports {finals[scope]} and {report_id} are both current FINAL for {scope[0]} v{scope[1]} object {scope[2]}; "
                f"only one current FINAL report may exist per request version and object."
            )
        finals[scope] = report_id

    for key, draft in drafts.items():
        if key != draft.get("condition_report_id"):
            raise ValueError(f"draft row {key} must be stored under '{draft.get('condition_report_id')}'.")
        if draft.get("condition_grade") not in GRADES:
            raise ValueError(f"draft {key} condition_grade must be one of {', '.join(GRADES)}; received {draft.get('condition_grade')!r}.")
        cited = _require_request_version(received, "draft", draft)
        if draft.get("object_id") not in (cited.get("object_ids") or []):
            raise ValueError(
                f"draft {key} examines {draft.get('object_id')!r}, which is not in the object_ids of "
                f"{cited.get('condition_request_id')} v{cited.get('version')} ({', '.join(cited.get('object_ids') or [])})."
            )
        if draft.get("lender_museum_id") != cited.get("lender_museum_id"):
            raise ValueError(f"draft {key} lender_museum_id must equal the citing request's lender {cited.get('lender_museum_id')!r}; received {draft.get('lender_museum_id')!r}.")


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------


def _request_wire(record: ReceivedConditionRequest) -> dict:
    return {
        "condition_request_id": record.condition_request_id,
        "version": record.version,
        "predecessor_version": record.predecessor_version,
        "replaces_id": record.replaces_id,
        "status": record.status,
        "loan_request_id": record.loan_request_id,
        "loan_request_version": record.loan_request_version,
        "borrower_museum_id": record.borrower_museum_id,
        "lender_museum_id": record.lender_museum_id,
        "object_ids": list(record.object_ids),
        "requested_by": record.requested_by,
        "requested_at": record.requested_at,
        "received_at": record.received_at,
    }


def _report_wire(record: ConditionReport) -> dict:
    return {
        "condition_report_id": record.condition_report_id,
        "version": record.version,
        "predecessor_version": record.predecessor_version,
        "replaces_id": record.replaces_id,
        "status": record.status,
        "condition_request_id": record.condition_request_id,
        "condition_request_version": record.condition_request_version,
        "lender_museum_id": record.lender_museum_id,
        "object_id": record.object_id,
        "observed_at": record.observed_at,
        "condition_grade": record.condition_grade,
        "observation": record.observation,
        "next_review_date": record.next_review_date,
        "issued_at": record.issued_at,
    }


class PinewoodConservation:
    """Objects conservator's condition-evidence desk for the Harborlight 2026-27 loan."""

    def __init__(self, config: dict):
        self.config = PinewoodConservationState(**config)

    # -- internal lookups ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _request_versions(self, condition_request_id: str) -> List[ReceivedConditionRequest]:
        rows = [row for row in self.config.received_condition_requests.values() if row.condition_request_id == condition_request_id]
        rows.sort(key=lambda row: row.version)
        return rows

    def _current_request(self, condition_request_id: str) -> Optional[ReceivedConditionRequest]:
        rows = self._request_versions(condition_request_id)
        return rows[-1] if rows else None

    def _find_request(self, condition_request_id: str, version: int) -> Optional[ReceivedConditionRequest]:
        return self.config.received_condition_requests.get(f"{condition_request_id}|v{version}")

    def _report_versions(self, condition_report_id: str) -> List[ConditionReport]:
        rows = [row for row in self.config.condition_reports.values() if row.condition_report_id == condition_report_id]
        rows.sort(key=lambda row: row.version)
        return rows

    def _current_report(self, condition_report_id: str) -> Optional[ConditionReport]:
        rows = self._report_versions(condition_report_id)
        return rows[-1] if rows else None

    def _current_final_for(self, condition_request_id: str, condition_request_version: int, object_id: str) -> Optional[ConditionReport]:
        report_ids = sorted({row.condition_report_id for row in self.config.condition_reports.values()})
        for report_id in report_ids:
            current = self._current_report(report_id)
            if current is None or current.status != "FINAL":
                continue
            if (
                current.condition_request_id == condition_request_id
                and current.condition_request_version == condition_request_version
                and current.object_id == object_id
            ):
                return current
        return None

    def _examiner_view(self, examiner_id: str) -> dict:
        record = self.config.examiners.get(examiner_id)
        if record is None:
            return {"examiner_id": examiner_id, "name": examiner_id, "role": ""}
        return {"examiner_id": record.examiner_id, "name": record.name, "role": record.role}

    def _stamped_examiner_id(self) -> str:
        examiner_id = self.config.signed_in_examiner_id
        if examiner_id in self.config.examiners:
            return examiner_id
        if self.config.examiners:
            return sorted(self.config.examiners)[0]
        return examiner_id

    def _report_view(self, record: ConditionReport) -> dict:
        view = _report_wire(record)
        versions = self._report_versions(record.condition_report_id)
        current = versions[-1] if versions else record
        view["current"] = record.version == current.version
        view["terminal"] = current.status == "VOID"
        cited = self._find_request(record.condition_request_id, record.condition_request_version)
        latest = self._current_request(record.condition_request_id)
        view["request_current"] = bool(cited is not None and latest is not None and cited.version == latest.version)
        view["request_withdrawn"] = bool(latest is not None and latest.status == "WITHDRAWN")
        if cited is not None and latest is not None and latest.version > cited.version:
            view["superseded_request_version"] = latest.version
        else:
            view["superseded_request_version"] = None
        overdue = False
        if cited is not None:
            try:
                overdue = _to_ny(_parse_instant(record.issued_at, "issued_at")).date() > _parse_date(cited.requested_by, "requested_by")
            except _ToolError:
                overdue = False
        view["overdue"] = overdue
        view["examiner"] = self._examiner_view(record.examiner_id)
        view["examination_location"] = record.examination_location
        return view

    def _draft_view(self, record: ConditionReportDraft) -> dict:
        return {
            "condition_report_id": record.condition_report_id,
            "version": record.version,
            "predecessor_version": record.predecessor_version,
            "replaces_id": record.replaces_id,
            "condition_request_id": record.condition_request_id,
            "condition_request_version": record.condition_request_version,
            "lender_museum_id": record.lender_museum_id,
            "object_id": record.object_id,
            "observed_at": record.observed_at,
            "condition_grade": record.condition_grade,
            "observation": record.observation,
            "next_review_date": record.next_review_date,
            "local_status": "DRAFT",
            "examiner": self._examiner_view(record.examiner_id),
            "examination_location": record.examination_location,
        }

    def _allocate_report_id(self) -> str:
        year = _to_ny(self._now()).year
        taken = set()
        for record in self.config.condition_reports.values():
            taken.add(record.condition_report_id)
            if record.replaces_id:
                taken.add(record.replaces_id)
        for draft in self.config.condition_reports_drafts.values():
            taken.add(draft.condition_report_id)
        number = 9 if year == 2026 else 1
        while True:
            candidate = f"CRP-{year}-{number:04d}"
            if candidate not in taken:
                return candidate
            number += 1

    # -- shared validation --------------------------------------------------

    def _validate_observed_at(self, observed_at: object, request: ReceivedConditionRequest) -> datetime:
        observed = _parse_instant(observed_at, "observed_at")
        if observed > self._now():
            raise _ToolError(
                "observed_at_in_future",
                f"observed_at {observed_at!r} is later than the current time {self.config.current_time}; record the examination once it has happened.",
                "observed_at",
            )
        requested = _parse_instant(request.requested_at, "requested_at")
        if observed < requested:
            raise _ToolError(
                "observed_at_before_request",
                f"observed_at {observed_at!r} precedes the request instant {request.requested_at} of {request.condition_request_id} v{request.version}.",
                "observed_at",
            )
        received = _parse_instant(request.received_at, "received_at")
        if observed < received:
            raise _ToolError(
                "observed_at_before_receipt",
                f"observed_at {observed_at!r} precedes the local receipt of {request.condition_request_id} v{request.version} at {request.received_at}.",
                "observed_at",
            )
        return observed

    def _validate_content(self, observed_at: str, grade: object, observation: object, next_review_date: object) -> None:
        if grade not in GRADES:
            raise _ToolError("invalid_condition_grade", f"condition_grade must be one of {', '.join(GRADES)}; received {grade!r}.", "condition_grade")
        if not _is_text(observation) or not observation.strip():
            raise _ToolError(
                "empty_observation",
                "observation must be a non-empty narrative describing features that differ from undamaged condition, such as 'Minor surface oxidation at hinge; stable for travel.'.",
                "observation",
            )
        observed_date = _to_ny(_parse_instant(observed_at, "observed_at")).date()
        review = _parse_date(next_review_date, "next_review_date")
        if review <= observed_date:
            raise _ToolError(
                "invalid_next_review_date",
                f"next_review_date must fall after the examination date {observed_date.isoformat()} in America/New_York; received {review.isoformat()}.",
                "next_review_date",
            )

    def _prepare_draft(
        self,
        condition_request_id: object,
        condition_request_version: object,
        object_id: object,
        observed_at: object,
        condition_grade: object,
        observation: object,
        next_review_date: object,
    ) -> dict:
        if not _is_text(condition_request_id) or not condition_request_id.strip():
            raise _ToolError("invalid_condition_request_id", "condition_request_id must be a non-empty string.", "condition_request_id")
        if not _is_int(condition_request_version) or condition_request_version < 1:
            raise _ToolError("invalid_condition_request_version", "condition_request_version must be an integer of 1 or greater.", "condition_request_version")
        request = self._find_request(condition_request_id, condition_request_version)
        if request is None:
            raise _ToolError(
                "condition_request_version_not_found",
                f"Condition request {condition_request_id} version {condition_request_version} has not been received; receive it through import_condition_request first.",
                "condition_request_version",
            )
        latest = self._current_request(condition_request_id)
        if latest is not None and latest.status == "WITHDRAWN":
            raise _ToolError(
                "condition_request_withdrawn",
                f"Condition request {condition_request_id} version {latest.version} is WITHDRAWN; the order no longer authorizes new examinations.",
                "condition_request_id",
            )
        if not _is_text(object_id) or not object_id.strip():
            raise _ToolError("invalid_object_id", "object_id must be a non-empty catalog object ID.", "object_id")
        if object_id not in request.object_ids:
            raise _ToolError(
                "object_not_in_scope",
                f"object_id {object_id!r} is not in the object_ids of {condition_request_id} v{request.version} ({', '.join(request.object_ids)}).",
                "object_id",
            )
        self._validate_observed_at(observed_at, request)
        if next_review_date is None:
            if condition_grade not in GRADES:
                raise _ToolError("invalid_condition_grade", f"condition_grade must be one of {', '.join(GRADES)}; received {condition_grade!r}.", "condition_grade")
            review_text = _derive_review_date(str(observed_at), str(condition_grade))
        else:
            review_text = next_review_date
        self._validate_content(str(observed_at), condition_grade, observation, review_text)
        return {
            "condition_request_id": condition_request_id,
            "condition_request_version": condition_request_version,
            "lender_museum_id": request.lender_museum_id,
            "object_id": object_id,
            "observed_at": observed_at,
            "condition_grade": condition_grade,
            "observation": observation,
            "next_review_date": review_text,
        }

    def _check_scope_conflict(self, condition_request_id: str, condition_request_version: int, object_id: str, exclude_draft_id: Optional[str] = None) -> None:
        for draft in self.config.condition_reports_drafts.values():
            if draft.condition_report_id == exclude_draft_id:
                continue
            if (
                draft.condition_request_id == condition_request_id
                and draft.condition_request_version == condition_request_version
                and draft.object_id == object_id
            ):
                raise _ToolError(
                    "active_draft_exists",
                    f"Draft {draft.condition_report_id} already covers {object_id} for {condition_request_id} v{condition_request_version}; export or discard it before drafting another.",
                    "object_id",
                )
        existing = self._current_final_for(condition_request_id, condition_request_version, object_id)
        if existing is not None:
            raise _ToolError(
                "current_report_exists",
                f"Report {existing.condition_report_id} v{existing.version} is already current FINAL for {object_id} on {condition_request_id} v{condition_request_version}; correct, void or replace it instead of drafting a duplicate.",
                "object_id",
            )

    def _page(self, rows: List[dict], limit: object, offset: object) -> dict:
        if not _is_int(limit) or limit < 1 or limit > 200:
            raise _ToolError("invalid_limit", "limit must be an integer between 1 and 200.", "limit")
        if not _is_int(offset) or offset < 0:
            raise _ToolError("invalid_offset", "offset must be an integer of zero or greater.", "offset")
        total = len(rows)
        return {"rows": rows[offset:offset + limit], "total": total, "limit": limit, "offset": offset}

    # -- tools --------------------------------------------------------------

    @tool
    def import_condition_request(
        self,
        condition_request_id: str,
        version: int,
        predecessor_version: Optional[int],
        replaces_id: Optional[str],
        status: Literal["PENDING", "WITHDRAWN"],
        loan_request_id: str,
        loan_request_version: int,
        borrower_museum_id: str,
        lender_museum_id: str,
        object_ids: List[str],
        requested_by: str,
        requested_at: str,
    ) -> dict:
        """Receive one versioned condition-assessment request wire from Kingsport Museum into the immutable local received file.

        The highest received version for a condition_request_id becomes current, independent of
        requested_at. An already-received ID/version pair, a future requested_at, an unknown museum
        or object, and a higher version after a WITHDRAWN current version are refused with no write.

        Args:
            condition_request_id: Kingsport's condition-request business ID, preserved verbatim.
            version: Document version, 1 or greater.
            predecessor_version: Immediately prior version of the same ID; null at version 1, otherwise version - 1.
            replaces_id: WITHDRAWN terminal condition_request_id that this new-ID request replaces; null when not a replacement.
            status: PENDING or WITHDRAWN.
            loan_request_id: Referenced Kingsport loan-request business ID, stored verbatim.
            loan_request_version: Version of that loan request, 1 or greater.
            borrower_museum_id: Borrower museum ID known to the local institution reference.
            lender_museum_id: Lender museum ID; must own every object in object_ids.
            object_ids: Non-empty array of unique catalog object IDs in scope for this version.
            requested_by: Examination due date as an America/New_York calendar date, YYYY-MM-DD.
            requested_at: Request creation instant as ISO 8601 UTC; not later than the current time.

        Returns:
            The stored request version with every wire value plus received_at and current, or an error object carrying code, message and field with no write.
        """
        try:
            if not _is_text(condition_request_id) or not condition_request_id.strip():
                raise _ToolError("invalid_condition_request_id", "condition_request_id must be a non-empty string.", "condition_request_id")
            if not _is_int(version) or version < 1:
                raise _ToolError("invalid_version", "version must be an integer of 1 or greater.", "version")
            if predecessor_version is not None and not _is_int(predecessor_version):
                raise _ToolError("invalid_predecessor_version", "predecessor_version must be an integer or null.", "predecessor_version")
            if replaces_id is not None and not _is_text(replaces_id):
                raise _ToolError("invalid_replaces_id", "replaces_id must be a condition-request business ID or null.", "replaces_id")
            if status not in REQUEST_STATUSES:
                raise _ToolError("invalid_status", f"status must be one of {', '.join(REQUEST_STATUSES)}; received {status!r}.", "status")
            if not _is_text(loan_request_id) or not loan_request_id.strip():
                raise _ToolError("invalid_loan_request_id", "loan_request_id must be a non-empty string.", "loan_request_id")
            if not _is_int(loan_request_version) or loan_request_version < 1:
                raise _ToolError("invalid_loan_request_version", "loan_request_version must be an integer of 1 or greater.", "loan_request_version")
            if not _is_text(borrower_museum_id) or borrower_museum_id not in self.config.institutions:
                raise _ToolError(
                    "unknown_borrower_museum",
                    f"borrower_museum_id must be one of {', '.join(sorted(self.config.institutions))}; received {borrower_museum_id!r}.",
                    "borrower_museum_id",
                )
            if not _is_text(lender_museum_id) or lender_museum_id not in self.config.institutions:
                raise _ToolError(
                    "unknown_lender_museum",
                    f"lender_museum_id must be one of {', '.join(sorted(self.config.institutions))}; received {lender_museum_id!r}.",
                    "lender_museum_id",
                )
            if not isinstance(object_ids, list) or not object_ids:
                raise _ToolError("invalid_object_ids", "object_ids must be a non-empty array of catalog object IDs.", "object_ids")
            seen_objects: List[str] = []
            for object_id in object_ids:
                if not _is_text(object_id) or not object_id.strip():
                    raise _ToolError("invalid_object_ids", "Every object_ids entry must be a non-empty catalog object ID.", "object_ids")
                if object_id in seen_objects:
                    raise _ToolError("duplicate_object_id", f"object_ids lists {object_id!r} more than once.", "object_ids")
                seen_objects.append(object_id)
            for object_id in seen_objects:
                catalog_object = self.config.catalog_objects.get(object_id)
                if catalog_object is None:
                    raise _ToolError(
                        "unknown_object_id",
                        f"object_ids contains {object_id!r}, which is not in the lender catalog ({', '.join(sorted(self.config.catalog_objects))}).",
                        "object_ids",
                    )
                if catalog_object.lender_museum_id != lender_museum_id:
                    raise _ToolError(
                        "object_lender_mismatch",
                        f"object_ids {object_id!r} is owned by {catalog_object.lender_museum_id}, not by lender_museum_id {lender_museum_id!r}.",
                        "lender_museum_id",
                    )
            row_key = f"{condition_request_id}|v{version}"
            if row_key in self.config.received_condition_requests:
                raise _ToolError(
                    "duplicate_condition_request",
                    f"Condition request {condition_request_id} version {version} was already received.",
                    "condition_request_id",
                )
            requested_instant = _parse_instant(requested_at, "requested_at")
            if requested_instant > self._now():
                raise _ToolError(
                    "requested_at_in_future",
                    f"requested_at {requested_at!r} is later than the current time {self.config.current_time}; the wire becomes importable once the clock reaches it.",
                    "requested_at",
                )
            due_date = _parse_date(requested_by, "requested_by")
            if due_date < _to_ny(requested_instant).date():
                raise _ToolError(
                    "invalid_requested_by",
                    f"requested_by {requested_by} precedes requested_at's America/New_York date {_to_ny(requested_instant).date().isoformat()}.",
                    "requested_by",
                )
            existing = self._request_versions(condition_request_id)
            latest = existing[-1] if existing else None
            if version == 1:
                if predecessor_version is not None:
                    raise _ToolError("invalid_predecessor_version", "version 1 must carry predecessor_version null.", "predecessor_version")
            else:
                if predecessor_version != version - 1:
                    raise _ToolError(
                        "invalid_predecessor_version",
                        f"version {version} must carry predecessor_version {version - 1}; received {predecessor_version!r}.",
                        "predecessor_version",
                    )
                if latest is not None and latest.status == "WITHDRAWN" and version > latest.version:
                    raise _ToolError(
                        "condition_request_withdrawn",
                        f"Condition request {condition_request_id} version {latest.version} is WITHDRAWN and terminal; no later version can be received. Issue a replacement as a new condition_request_id with replaces_id {condition_request_id}.",
                        "condition_request_id",
                    )
            if replaces_id is not None:
                if version != 1:
                    raise _ToolError("invalid_replaces_id", "replaces_id is only valid on a new business ID at version 1.", "replaces_id")
                if replaces_id == condition_request_id:
                    raise _ToolError("invalid_replaces_id", "A condition request cannot replace itself.", "replaces_id")
                if existing:
                    raise _ToolError(
                        "invalid_replaces_id",
                        f"Condition request {condition_request_id} already has received versions; a replacement must use a new business ID.",
                        "replaces_id",
                    )
                target_rows = self._request_versions(replaces_id)
                if not target_rows:
                    raise _ToolError("unknown_replaces_id", f"replaces_id {replaces_id!r} has not been received.", "replaces_id")
                target_current = target_rows[-1]
                if target_current.status != "WITHDRAWN":
                    raise _ToolError(
                        "invalid_replaces_id",
                        f"Condition request {replaces_id} version {target_current.version} is {target_current.status}; only a WITHDRAWN terminal request can be replaced.",
                        "replaces_id",
                    )
                already = [row for row in self.config.received_condition_requests.values() if row.replaces_id == replaces_id]
                if already:
                    raise _ToolError(
                        "already_replaced",
                        f"Condition request {replaces_id} has already been replaced by {already[0].condition_request_id}.",
                        "replaces_id",
                    )
                visited = {condition_request_id}
                cursor: Optional[str] = replaces_id
                while cursor:
                    if cursor in visited:
                        raise _ToolError("replacement_cycle", f"replaces_id {replaces_id} leads back to {condition_request_id}; replacement chains must not cycle.", "replaces_id")
                    visited.add(cursor)
                    chain = self._request_versions(cursor)
                    cursor = chain[0].replaces_id if chain else None
            try:
                record = ReceivedConditionRequest(
                    row_key=row_key,
                    condition_request_id=condition_request_id,
                    version=version,
                    predecessor_version=predecessor_version,
                    replaces_id=replaces_id,
                    status=status,
                    loan_request_id=loan_request_id,
                    loan_request_version=loan_request_version,
                    borrower_museum_id=borrower_museum_id,
                    lender_museum_id=lender_museum_id,
                    object_ids=list(seen_objects),
                    requested_by=requested_by,
                    requested_at=requested_at,
                    received_at=self.config.current_time,
                )
            except Exception as exc:
                raise _ToolError("invalid_condition_request", f"The condition request wire is invalid: {exc}", "condition_request_id")
            self.config.received_condition_requests[row_key] = record
            current = self._current_request(condition_request_id)
            payload = _request_wire(record)
            payload["current"] = bool(current is not None and current.row_key == record.row_key)
            return payload
        except _ToolError as err:
            return err.envelope()

    @tool
    def list_condition_requests(
        self,
        condition_request_id: Optional[str] = None,
        loan_request_id: Optional[str] = None,
        object_id: Optional[str] = None,
        status: Optional[Literal["PENDING", "WITHDRAWN"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every retained received condition-request version, newest versions included, with per-object report coverage.

        Rows are ordered by condition_request_id then version. current marks the highest received
        version for its ID; report_coverage names the current FINAL report for each object of that
        version, or null when the object still needs one.

        Args:
            condition_request_id: Exact condition-request business ID filter.
            loan_request_id: Exact referenced loan-request business ID filter.
            object_id: Keep only request versions whose object_ids contain this catalog object ID.
            status: Exact request status filter; PENDING or WITHDRAWN.
            current_only: When true, return only the highest received version per condition_request_id.
            limit: Maximum rows to return, 1 to 200; defaults to 50.
            offset: Rows to skip, zero or greater; defaults to 0.

        Returns:
            condition_requests rows with wire values, received_at, current and report_coverage, plus total, limit and offset for paging.
        """
        try:
            if condition_request_id is not None and not _is_text(condition_request_id):
                raise _ToolError("invalid_filter", "condition_request_id filter must be a string.", "condition_request_id")
            if loan_request_id is not None and not _is_text(loan_request_id):
                raise _ToolError("invalid_filter", "loan_request_id filter must be a string.", "loan_request_id")
            if object_id is not None and not _is_text(object_id):
                raise _ToolError("invalid_filter", "object_id filter must be a string.", "object_id")
            if status is not None and status not in REQUEST_STATUSES:
                raise _ToolError("invalid_filter", f"status filter must be one of {', '.join(REQUEST_STATUSES)}; received {status!r}.", "status")
            if not isinstance(current_only, bool):
                raise _ToolError("invalid_filter", "current_only must be a boolean.", "current_only")
            rows = sorted(
                self.config.received_condition_requests.values(),
                key=lambda row: (row.condition_request_id, row.version),
            )
            if current_only:
                keep = {self._current_request(row.condition_request_id).row_key for row in rows}
                rows = [row for row in rows if row.row_key in keep]
            if condition_request_id is not None:
                rows = [row for row in rows if row.condition_request_id == condition_request_id]
            if loan_request_id is not None:
                rows = [row for row in rows if row.loan_request_id == loan_request_id]
            if object_id is not None:
                rows = [row for row in rows if object_id in row.object_ids]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            payloads: List[dict] = []
            for row in rows:
                payload = _request_wire(row)
                latest = self._current_request(row.condition_request_id)
                payload["current"] = bool(latest is not None and latest.row_key == row.row_key)
                coverage: List[dict] = []
                for in_scope in row.object_ids:
                    report = self._current_final_for(row.condition_request_id, row.version, in_scope)
                    coverage.append(
                        {
                            "object_id": in_scope,
                            "current_final_report_id": report.condition_report_id if report is not None else None,
                            "current_final_version": report.version if report is not None else None,
                        }
                    )
                payload["report_coverage"] = coverage
                payloads.append(payload)
            page = self._page(payloads, limit, offset)
            return {
                "condition_requests": page["rows"],
                "total": page["total"],
                "limit": page["limit"],
                "offset": page["offset"],
            }
        except _ToolError as err:
            return err.envelope()

    @tool
    def create_condition_report_draft(
        self,
        condition_request_id: str,
        condition_request_version: int,
        object_id: str,
        observed_at: str,
        condition_grade: Literal["STABLE", "FRAGILE", "UNSTABLE"],
        observation: str,
        next_review_date: Optional[str] = None,
    ) -> dict:
        """Start an unsent, editable one-object condition-report draft against a condition-request version actually received.

        The cited version must be held locally, its current version must not be WITHDRAWN, and the
        object must be in its scope. observed_at cannot be in the future or precede the request's
        request or receipt instant. Nothing reaches Kingsport Museum until export_condition_report.

        Args:
            condition_request_id: Received condition-request business ID to cite.
            condition_request_version: Received condition-request version actually held locally.
            object_id: One catalog object ID present in the cited request version's object_ids.
            observed_at: True examination instant as ISO 8601 UTC; not in the future.
            condition_grade: Condition grade; STABLE, FRAGILE or UNSTABLE.
            observation: Non-empty narrative observation, stored verbatim.
            next_review_date: Optional YYYY-MM-DD date after observed_at's New York date; derived from the grade when omitted (+6/+3/+1 months).

        Returns:
            The draft record with its allocated CRP-YYYY-NNNN ID, derived lender and local examiner, or an error object with code, message and field.
        """
        try:
            prepared = self._prepare_draft(
                condition_request_id,
                condition_request_version,
                object_id,
                observed_at,
                condition_grade,
                observation,
                next_review_date,
            )
            self._check_scope_conflict(prepared["condition_request_id"], prepared["condition_request_version"], prepared["object_id"])
            report_id = self._allocate_report_id()
            lender_id = prepared["lender_museum_id"]
            institution = self.config.institutions.get(lender_id)
            location = f"{institution.name} ({lender_id})" if institution is not None else lender_id
            draft = ConditionReportDraft(
                condition_report_id=report_id,
                version=1,
                predecessor_version=None,
                replaces_id=None,
                condition_request_id=prepared["condition_request_id"],
                condition_request_version=prepared["condition_request_version"],
                lender_museum_id=lender_id,
                object_id=prepared["object_id"],
                observed_at=prepared["observed_at"],
                condition_grade=prepared["condition_grade"],
                observation=prepared["observation"],
                next_review_date=prepared["next_review_date"],
                examiner_id=self._stamped_examiner_id(),
                examination_location=location,
            )
            self.config.condition_reports_drafts[report_id] = draft
            return self._draft_view(draft)
        except _ToolError as err:
            return err.envelope()

    @tool
    def update_condition_report_draft(
        self,
        condition_report_id: str,
        condition_request_id: Optional[str] = None,
        condition_request_version: Optional[int] = None,
        object_id: Optional[str] = None,
        observed_at: Optional[str] = None,
        condition_grade: Optional[Literal["STABLE", "FRAGILE", "UNSTABLE"]] = None,
        observation: Optional[str] = None,
        next_review_date: Optional[str] = None,
    ) -> dict:
        """Correct any field of an unsent condition-report draft; nothing is asserted to Kingsport Museum yet.

        Every supplied value is re-validated against the resulting full draft, including the cited
        request version's receipt, the current request status, object scope, examination timing and
        the review date. Changing the cited request requires both request arguments.

        Args:
            condition_report_id: Draft report ID to update.
            condition_request_id: Optional replacement condition-request ID; requires condition_request_version too.
            condition_request_version: Optional replacement condition-request version; requires condition_request_id too.
            object_id: Optional corrected catalog object ID, which must sit in the resulting request version's object_ids.
            observed_at: Optional corrected examination instant as ISO 8601 UTC.
            condition_grade: Optional corrected grade; STABLE, FRAGILE or UNSTABLE.
            observation: Optional corrected non-empty narrative observation.
            next_review_date: Optional corrected YYYY-MM-DD review date after the examination's New York date.

        Returns:
            The updated draft record with the same condition_report_id, or an error object with code, message and field leaving state unchanged.
        """
        try:
            if not _is_text(condition_report_id):
                raise _ToolError("invalid_condition_report_id", "condition_report_id must be a string.", "condition_report_id")
            draft = self.config.condition_reports_drafts.get(condition_report_id)
            if draft is None:
                raise _ToolError(
                    "draft_not_found",
                    f"No active draft exists under {condition_report_id!r}; list_condition_report_drafts shows the drafts that can still be edited.",
                    "condition_report_id",
                )
            supplied = [
                value
                for value in (condition_request_id, condition_request_version, object_id, observed_at, condition_grade, observation, next_review_date)
                if value is not None
            ]
            if not supplied:
                raise _ToolError(
                    "no_changes",
                    "Supply at least one editable field: condition_request_id with condition_request_version, object_id, observed_at, condition_grade, observation or next_review_date.",
                    "condition_report_id",
                )
            if (condition_request_id is None) != (condition_request_version is None):
                raise _ToolError(
                    "incomplete_request_reference",
                    "Changing the cited request needs both condition_request_id and condition_request_version; supplying only one is refused.",
                    "condition_request_id" if condition_request_id is None else "condition_request_version",
                )
            target_request_id = condition_request_id if condition_request_id is not None else draft.condition_request_id
            target_request_version = condition_request_version if condition_request_version is not None else draft.condition_request_version
            target_object = object_id if object_id is not None else draft.object_id
            target_observed = observed_at if observed_at is not None else draft.observed_at
            target_grade = condition_grade if condition_grade is not None else draft.condition_grade
            target_observation = observation if observation is not None else draft.observation
            target_review = next_review_date if next_review_date is not None else draft.next_review_date
            prepared = self._prepare_draft(
                target_request_id,
                target_request_version,
                target_object,
                target_observed,
                target_grade,
                target_observation,
                target_review,
            )
            self._check_scope_conflict(
                prepared["condition_request_id"],
                prepared["condition_request_version"],
                prepared["object_id"],
                exclude_draft_id=draft.condition_report_id,
            )
            lender_id = prepared["lender_museum_id"]
            institution = self.config.institutions.get(lender_id)
            location = f"{institution.name} ({lender_id})" if institution is not None else lender_id
            updated = ConditionReportDraft(
                condition_report_id=draft.condition_report_id,
                version=1,
                predecessor_version=None,
                replaces_id=None,
                condition_request_id=prepared["condition_request_id"],
                condition_request_version=prepared["condition_request_version"],
                lender_museum_id=lender_id,
                object_id=prepared["object_id"],
                observed_at=prepared["observed_at"],
                condition_grade=prepared["condition_grade"],
                observation=prepared["observation"],
                next_review_date=prepared["next_review_date"],
                examiner_id=draft.examiner_id,
                examination_location=location,
            )
            self.config.condition_reports_drafts[draft.condition_report_id] = updated
            return self._draft_view(updated)
        except _ToolError as err:
            return err.envelope()

    @tool
    def discard_condition_report_draft(self, condition_report_id: str) -> dict:
        """Delete an unsent condition-report draft; no wire record exists and nothing reached Kingsport Museum.

        The condition_report_id is released and may be allocated to a later draft.

        Args:
            condition_report_id: Draft report ID to discard.

        Returns:
            The discarded condition_report_id with discarded true, or an error object with code, message and field when the ID is not an active draft.
        """
        try:
            if not _is_text(condition_report_id):
                raise _ToolError("invalid_condition_report_id", "condition_report_id must be a string.", "condition_report_id")
            draft = self.config.condition_reports_drafts.get(condition_report_id)
            if draft is None:
                raise _ToolError(
                    "draft_not_found",
                    f"No active draft exists under {condition_report_id!r}; issued reports are permanent and cannot be discarded.",
                    "condition_report_id",
                )
            del self.config.condition_reports_drafts[condition_report_id]
            return {"condition_report_id": draft.condition_report_id, "discarded": True}
        except _ToolError as err:
            return err.envelope()

    @tool
    def export_condition_report(
        self,
        action: Literal["issue", "correct", "void", "replace"],
        condition_report_id: str,
        condition_grade: Optional[Literal["STABLE", "FRAGILE", "UNSTABLE"]] = None,
        observation: Optional[str] = None,
        next_review_date: Optional[str] = None,
        object_id: Optional[str] = None,
        observed_at: Optional[str] = None,
    ) -> dict:
        """Issue, correct, void or replace a condition-report version handed to Kingsport Museum under the shared identity rules.

        issue turns a draft into version 1 FINAL and requires the cited request version to be the
        current PENDING one. correct writes the next version of a current FINAL report keeping
        object_id, observed_at and condition_report_id fixed. void makes the current FINAL version
        terminal with status VOID. replace allocates a new condition_report_id at version 1 with
        replaces_id set to a VOID terminal report.

        Args:
            action: issue, correct, void or replace.
            condition_report_id: For issue the draft ID; for correct or void the current FINAL report ID; for replace the terminal VOID report ID.
            condition_grade: Corrected or replacement grade; required for replace, not allowed for issue or void.
            observation: Corrected or replacement non-empty narrative; required for replace, not allowed for issue or void.
            next_review_date: Corrected or replacement YYYY-MM-DD date after the examination's New York date; derived for replace when omitted.
            object_id: Replacement object ID; must differ from the voided report for replace and match the current value for correct.
            observed_at: Replacement examination instant as ISO 8601 UTC; must differ from the voided one for replace and match for correct.

        Returns:
            The exported condition-report wire with ID, version, predecessor_version, replaces_id, status, cited request, object, grade, observation, dates and issued_at, or an error object.
        """
        try:
            if action not in ("issue", "correct", "void", "replace"):
                raise _ToolError("unsupported_action", "action must be one of issue, correct, void or replace.", "action")
            if not _is_text(condition_report_id):
                raise _ToolError("invalid_condition_report_id", "condition_report_id must be a string.", "condition_report_id")
            if condition_grade is not None and condition_grade not in GRADES:
                raise _ToolError("invalid_condition_grade", f"condition_grade must be one of {', '.join(GRADES)}; received {condition_grade!r}.", "condition_grade")
            if action == "issue":
                if any(value is not None for value in (condition_grade, observation, next_review_date, object_id, observed_at)):
                    raise _ToolError(
                        "unexpected_argument",
                        "issue takes no report content arguments; edit the draft with update_condition_report_draft before issuing it.",
                        "action",
                    )
                draft = self.config.condition_reports_drafts.get(condition_report_id)
                if draft is None:
                    raise _ToolError(
                        "draft_not_found",
                        f"No active draft exists under {condition_report_id!r}; list_condition_report_drafts shows the drafts that can be issued.",
                        "condition_report_id",
                    )
                request = self._find_request(draft.condition_request_id, draft.condition_request_version)
                if request is None:
                    raise _ToolError(
                        "condition_request_version_not_found",
                        f"Draft {condition_report_id} cites condition request {draft.condition_request_id} version {draft.condition_request_version}, which is not held locally.",
                        "condition_report_id",
                    )
                latest = self._current_request(draft.condition_request_id)
                if latest is None or latest.version != request.version:
                    current_version = latest.version if latest is not None else "none"
                    raise _ToolError(
                        "condition_request_superseded",
                        f"Draft {condition_report_id} cites {draft.condition_request_id} v{request.version}, but the current received version is {current_version}; update the draft to the current version before issuing.",
                        "condition_report_id",
                    )
                if latest.status != "PENDING":
                    raise _ToolError(
                        "condition_request_withdrawn",
                        f"Condition request {draft.condition_request_id} v{latest.version} is {latest.status}; a withdrawn order authorizes no new report.",
                        "condition_report_id",
                    )
                if draft.object_id not in request.object_ids:
                    raise _ToolError(
                        "object_not_in_scope",
                        f"Draft {condition_report_id} examines {draft.object_id!r}, which is not in the object_ids of {draft.condition_request_id} v{request.version} ({', '.join(request.object_ids)}).",
                        "object_id",
                    )
                existing = self._current_final_for(request.condition_request_id, request.version, draft.object_id)
                if existing is not None:
                    raise _ToolError(
                        "current_report_exists",
                        f"Report {existing.condition_report_id} v{existing.version} is already current FINAL for {draft.object_id} on {draft.condition_request_id} v{request.version}; correct, void or replace it instead.",
                        "condition_report_id",
                    )
                self._validate_observed_at(draft.observed_at, request)
                self._validate_content(draft.observed_at, draft.condition_grade, draft.observation, draft.next_review_date)
                record = ConditionReport(
                    row_key=f"{draft.condition_report_id}|v1",
                    condition_report_id=draft.condition_report_id,
                    version=1,
                    predecessor_version=None,
                    replaces_id=None,
                    status="FINAL",
                    condition_request_id=draft.condition_request_id,
                    condition_request_version=draft.condition_request_version,
                    lender_museum_id=draft.lender_museum_id,
                    object_id=draft.object_id,
                    observed_at=draft.observed_at,
                    condition_grade=draft.condition_grade,
                    observation=draft.observation,
                    next_review_date=draft.next_review_date,
                    issued_at=self.config.current_time,
                    examiner_id=draft.examiner_id,
                    examination_location=draft.examination_location,
                )
                del self.config.condition_reports_drafts[draft.condition_report_id]
                self.config.condition_reports[record.row_key] = record
                return _report_wire(record)

            if action == "void":
                if any(value is not None for value in (condition_grade, observation, next_review_date, object_id, observed_at)):
                    raise _ToolError(
                        "unexpected_argument",
                        "void preserves the report content and takes no content arguments; only the status becomes VOID.",
                        "action",
                    )
                current = self._current_report(condition_report_id)
                if current is None:
                    raise _ToolError("report_not_found", f"No condition report exists under {condition_report_id!r}.", "condition_report_id")
                if current.status != "FINAL":
                    raise _ToolError(
                        "report_terminal",
                        f"Condition report {condition_report_id} v{current.version} is already VOID and terminal; its only successor is a replacement with a new condition_report_id and replaces_id {condition_report_id}.",
                        "condition_report_id",
                    )
                new_version = current.version + 1
                record = ConditionReport(
                    row_key=f"{current.condition_report_id}|v{new_version}",
                    condition_report_id=current.condition_report_id,
                    version=new_version,
                    predecessor_version=current.version,
                    replaces_id=None,
                    status="VOID",
                    condition_request_id=current.condition_request_id,
                    condition_request_version=current.condition_request_version,
                    lender_museum_id=current.lender_museum_id,
                    object_id=current.object_id,
                    observed_at=current.observed_at,
                    condition_grade=current.condition_grade,
                    observation=current.observation,
                    next_review_date=current.next_review_date,
                    issued_at=self.config.current_time,
                    examiner_id=current.examiner_id,
                    examination_location=current.examination_location,
                )
                self.config.condition_reports[record.row_key] = record
                return _report_wire(record)

            if action == "correct":
                current = self._current_report(condition_report_id)
                if current is None:
                    raise _ToolError("report_not_found", f"No condition report exists under {condition_report_id!r}.", "condition_report_id")
                if current.status != "FINAL":
                    raise _ToolError(
                        "report_terminal",
                        f"Condition report {condition_report_id} v{current.version} is VOID and terminal; a correction is impossible, issue a replacement with a new condition_report_id and replaces_id {condition_report_id}.",
                        "condition_report_id",
                    )
                if condition_grade is None and observation is None and next_review_date is None:
                    raise _ToolError(
                        "no_changes",
                        "Supply at least one of condition_grade, observation or next_review_date; object_id and observed_at can never change under the same condition_report_id.",
                        "condition_report_id",
                    )
                if object_id is not None and object_id != current.object_id:
                    raise _ToolError(
                        "requires_replacement",
                        f"A correction cannot change object_id from {current.object_id!r} to {object_id!r}; void {condition_report_id} and issue a replacement report for the correct object.",
                        "object_id",
                    )
                if observed_at is not None and _parse_instant(observed_at, "observed_at") != _parse_instant(current.observed_at, "observed_at"):
                    raise _ToolError(
                        "requires_replacement",
                        f"A correction cannot change observed_at from {current.observed_at!r} to {observed_at!r}; void {condition_report_id} and issue a replacement report with the correct examination instant.",
                        "observed_at",
                    )
                new_grade = condition_grade if condition_grade is not None else current.condition_grade
                new_observation = observation if observation is not None else current.observation
                new_review = next_review_date if next_review_date is not None else current.next_review_date
                self._validate_content(current.observed_at, new_grade, new_observation, new_review)
                new_version = current.version + 1
                record = ConditionReport(
                    row_key=f"{current.condition_report_id}|v{new_version}",
                    condition_report_id=current.condition_report_id,
                    version=new_version,
                    predecessor_version=current.version,
                    replaces_id=None,
                    status="FINAL",
                    condition_request_id=current.condition_request_id,
                    condition_request_version=current.condition_request_version,
                    lender_museum_id=current.lender_museum_id,
                    object_id=current.object_id,
                    observed_at=current.observed_at,
                    condition_grade=new_grade,
                    observation=new_observation,
                    next_review_date=new_review,
                    issued_at=self.config.current_time,
                    examiner_id=current.examiner_id,
                    examination_location=current.examination_location,
                )
                self.config.condition_reports[record.row_key] = record
                return _report_wire(record)

            # action == "replace"
            voided = self._current_report(condition_report_id)
            if voided is None:
                raise _ToolError("report_not_found", f"No condition report exists under {condition_report_id!r}.", "condition_report_id")
            if voided.status != "VOID":
                raise _ToolError(
                    "report_not_void",
                    f"Condition report {condition_report_id} v{voided.version} is {voided.status}; only a VOID terminal report can be replaced. Void it first.",
                    "condition_report_id",
                )
            request = self._find_request(voided.condition_request_id, voided.condition_request_version)
            if request is None:
                raise _ToolError(
                    "condition_request_version_not_found",
                    f"Report {condition_report_id} cites condition request {voided.condition_request_id} version {voided.condition_request_version}, which is not held locally.",
                    "condition_report_id",
                )
            latest = self._current_request(voided.condition_request_id)
            if latest is None or latest.version != request.version:
                current_version = latest.version if latest is not None else "none"
                raise _ToolError(
                    "condition_request_superseded",
                    f"Report {condition_report_id} cites {voided.condition_request_id} v{request.version}, but the current received version is {current_version}; a replacement must cite the current request version.",
                    "condition_report_id",
                )
            if latest.status != "PENDING":
                raise _ToolError(
                    "condition_request_withdrawn",
                    f"Condition request {voided.condition_request_id} v{latest.version} is {latest.status}; a withdrawn order authorizes no replacement examination.",
                    "condition_report_id",
                )
            target_object = object_id if object_id is not None else voided.object_id
            target_observed = observed_at if observed_at is not None else voided.observed_at
            changed = False
            if object_id is not None and object_id != voided.object_id:
                changed = True
            if observed_at is not None and _parse_instant(observed_at, "observed_at") != _parse_instant(voided.observed_at, "observed_at"):
                changed = True
            if not changed:
                raise _ToolError(
                    "replacement_requires_correction",
                    f"A replacement must change object_id (currently {voided.object_id!r}) or observed_at (currently {voided.observed_at!r}).",
                    "object_id",
                )
            if condition_grade is None or observation is None:
                raise _ToolError(
                    "missing_replacement_content",
                    "A replacement requires condition_grade and observation describing the corrected examination.",
                    "condition_grade" if condition_grade is None else "observation",
                )
            if target_object not in request.object_ids:
                raise _ToolError(
                    "object_not_in_scope",
                    f"object_id {target_object!r} is not in the object_ids of {voided.condition_request_id} v{request.version} ({', '.join(request.object_ids)}).",
                    "object_id",
                )
            self._validate_observed_at(target_observed, request)
            self._validate_content(target_observed, condition_grade, observation, next_review_date if next_review_date is not None else _derive_review_date(target_observed, condition_grade))
            review_text = next_review_date if next_review_date is not None else _derive_review_date(target_observed, condition_grade)
            already = [row for row in self.config.condition_reports.values() if row.replaces_id == condition_report_id]
            if already:
                raise _ToolError(
                    "already_replaced",
                    f"Condition report {condition_report_id} has already been replaced by {already[0].condition_report_id}.",
                    "condition_report_id",
                )
            existing = self._current_final_for(request.condition_request_id, request.version, target_object)
            if existing is not None:
                raise _ToolError(
                    "current_report_exists",
                    f"Report {existing.condition_report_id} v{existing.version} is already current FINAL for {target_object} on {request.condition_request_id} v{request.version}; correct, void or replace that report instead.",
                    "object_id",
                )
            new_id = self._allocate_report_id()
            record = ConditionReport(
                row_key=f"{new_id}|v1",
                condition_report_id=new_id,
                version=1,
                predecessor_version=None,
                replaces_id=voided.condition_report_id,
                status="FINAL",
                condition_request_id=voided.condition_request_id,
                condition_request_version=voided.condition_request_version,
                lender_museum_id=request.lender_museum_id,
                object_id=target_object,
                observed_at=target_observed,
                condition_grade=condition_grade,
                observation=observation,
                next_review_date=review_text,
                issued_at=self.config.current_time,
                examiner_id=self._stamped_examiner_id(),
                examination_location=voided.examination_location,
            )
            self.config.condition_reports[record.row_key] = record
            return _report_wire(record)
        except _ToolError as err:
            return err.envelope()

    @tool
    def get_condition_report(self, condition_report_id: str, version: Optional[int] = None) -> dict:
        """Read one version, or the current version, of an issued condition report with its derived lifecycle flags.

        Flags: current (highest version of the report ID), terminal (current version is VOID),
        request_current, request_withdrawn, superseded_request_version and overdue, where overdue
        means issued_at in America/New_York fell after the cited request version's requested_by due date.

        Args:
            condition_report_id: Report business ID to read.
            version: Optional exact report version; omit to read the highest version.

        Returns:
            Every wire value plus current, terminal, request_current, request_withdrawn, superseded_request_version, overdue, examiner and examination_location, or an error object.
        """
        try:
            if not _is_text(condition_report_id):
                raise _ToolError("invalid_condition_report_id", "condition_report_id must be a string.", "condition_report_id")
            if version is not None and (not _is_int(version) or version < 1):
                raise _ToolError("invalid_version", "version must be an integer of 1 or greater.", "version")
            versions = self._report_versions(condition_report_id)
            if not versions:
                raise _ToolError(
                    "report_not_found",
                    f"No condition report exists under {condition_report_id!r}; list_condition_reports shows the issued reports.",
                    "condition_report_id",
                )
            if version is None:
                target = versions[-1]
            else:
                matches = [row for row in versions if row.version == version]
                if not matches:
                    raise _ToolError(
                        "report_version_not_found",
                        f"Condition report {condition_report_id} has versions 1 to {versions[-1].version}; version {version} does not exist.",
                        "version",
                    )
                target = matches[0]
            return self._report_view(target)
        except _ToolError as err:
            return err.envelope()

    @tool
    def list_condition_reports(
        self,
        condition_report_id: Optional[str] = None,
        condition_request_id: Optional[str] = None,
        condition_request_version: Optional[int] = None,
        object_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "VOID"]] = None,
        current_only: bool = False,
        replaces_id: Optional[str] = None,
        issued_at_from: Optional[str] = None,
        issued_at_to: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Search retained condition-report versions, each with every wire value and its derived lifecycle flags.

        Rows are ordered by condition_report_id then version; filters combine with AND. current_only
        keeps only the highest version per report ID. issued_at bounds are inclusive ISO 8601 UTC instants.

        Args:
            condition_report_id: Exact report business ID filter.
            condition_request_id: Exact cited condition-request ID filter.
            condition_request_version: Exact cited condition-request version filter.
            object_id: Exact examined object ID filter.
            status: Exact report status filter; FINAL or VOID.
            current_only: When true, return only the highest version per condition_report_id.
            replaces_id: Exact replaces_id filter for finding replacement reports.
            issued_at_from: Inclusive lower bound for issued_at as ISO 8601 UTC.
            issued_at_to: Inclusive upper bound for issued_at as ISO 8601 UTC.
            limit: Maximum rows to return, 1 to 200; defaults to 50.
            offset: Rows to skip, zero or greater; defaults to 0.

        Returns:
            A reports list with wire values and derived flags plus total, limit and offset for paging, or an error object with code, message and field.
        """
        try:
            for name, value in (
                ("condition_report_id", condition_report_id),
                ("condition_request_id", condition_request_id),
                ("object_id", object_id),
                ("replaces_id", replaces_id),
            ):
                if value is not None and not _is_text(value):
                    raise _ToolError("invalid_filter", f"{name} filter must be a string.", name)
            if condition_request_version is not None and (not _is_int(condition_request_version) or condition_request_version < 1):
                raise _ToolError("invalid_filter", "condition_request_version filter must be an integer of 1 or greater.", "condition_request_version")
            if status is not None and status not in REPORT_STATUSES:
                raise _ToolError("invalid_filter", f"status filter must be one of {', '.join(REPORT_STATUSES)}; received {status!r}.", "status")
            if not isinstance(current_only, bool):
                raise _ToolError("invalid_filter", "current_only must be a boolean.", "current_only")
            lower = _parse_instant(issued_at_from, "issued_at_from") if issued_at_from is not None else None
            upper = _parse_instant(issued_at_to, "issued_at_to") if issued_at_to is not None else None
            rows = sorted(self.config.condition_reports.values(), key=lambda row: (row.condition_report_id, row.version))
            if current_only:
                keep = {self._current_report(row.condition_report_id).row_key for row in rows}
                rows = [row for row in rows if row.row_key in keep]
            if condition_report_id is not None:
                rows = [row for row in rows if row.condition_report_id == condition_report_id]
            if condition_request_id is not None:
                rows = [row for row in rows if row.condition_request_id == condition_request_id]
            if condition_request_version is not None:
                rows = [row for row in rows if row.condition_request_version == condition_request_version]
            if object_id is not None:
                rows = [row for row in rows if row.object_id == object_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            if replaces_id is not None:
                rows = [row for row in rows if row.replaces_id == replaces_id]
            if lower is not None:
                rows = [row for row in rows if _parse_instant(row.issued_at, "issued_at") >= lower]
            if upper is not None:
                rows = [row for row in rows if _parse_instant(row.issued_at, "issued_at") <= upper]
            page = self._page([self._report_view(row) for row in rows], limit, offset)
            return {"reports": page["rows"], "total": page["total"], "limit": page["limit"], "offset": page["offset"]}
        except _ToolError as err:
            return err.envelope()

    @tool
    def list_condition_report_drafts(
        self,
        condition_request_id: Optional[str] = None,
        object_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List unsent condition-report drafts ordered by condition_report_id so they can be verified, edited or discarded.

        Args:
            condition_request_id: Exact cited condition-request ID filter.
            object_id: Exact draft object ID filter.
            limit: Maximum drafts to return, 1 to 200; defaults to 50.
            offset: Drafts to skip, zero or greater; defaults to 0.

        Returns:
            A drafts list with each draft's fields, local_status DRAFT, examiner and examination_location, plus total, limit and offset.
        """
        try:
            if condition_request_id is not None and not _is_text(condition_request_id):
                raise _ToolError("invalid_filter", "condition_request_id filter must be a string.", "condition_request_id")
            if object_id is not None and not _is_text(object_id):
                raise _ToolError("invalid_filter", "object_id filter must be a string.", "object_id")
            rows = sorted(self.config.condition_reports_drafts.values(), key=lambda row: row.condition_report_id)
            if condition_request_id is not None:
                rows = [row for row in rows if row.condition_request_id == condition_request_id]
            if object_id is not None:
                rows = [row for row in rows if row.object_id == object_id]
            page = self._page([self._draft_view(row) for row in rows], limit, offset)
            return {"drafts": page["rows"], "total": page["total"], "limit": page["limit"], "offset": page["offset"]}
        except _ToolError as err:
            return err.envelope()

    @tool
    def list_reference_data(self) -> dict:
        """Return the local museum reference, closed vocabularies, examiner roster, default review intervals and advisory observation prompts.

        Observation prompts are drafting aids and never enter the condition-report wire.

        Returns:
            Objects listing museums, condition_grades, condition_request_statuses, condition_report_statuses, examiners, default_review_interval_months and observation_prompts.
        """
        museums = [
            {"museum_id": record.museum_id, "name": record.name, "role": record.role}
            for record in sorted(self.config.institutions.values(), key=lambda row: row.museum_id)
        ]
        examiners = [
            {"examiner_id": record.examiner_id, "name": record.name, "role": record.role}
            for record in sorted(self.config.examiners.values(), key=lambda row: row.examiner_id)
        ]
        return {
            "museums": museums,
            "condition_grades": list(GRADES),
            "condition_request_statuses": list(REQUEST_STATUSES),
            "condition_report_statuses": list(REPORT_STATUSES),
            "examiners": examiners,
            "default_review_interval_months": dict(REVIEW_INTERVAL_MONTHS),
            "observation_prompts": list(OBSERVATION_PROMPTS),
        }

    @tool
    def list_catalog_objects(self) -> dict:
        """Return the lender-owned object catalog with identity, date, medium and appraised-value context.

        Catalog presence does not authorize examination; only a received condition request does.

        Returns:
            Objects sorted by object_id with each appraised_value_usd (a simulator-seeded plausible whole-dollar value), plus total.
        """
        objects = [
            {
                "object_id": record.object_id,
                "title": record.title,
                "object_date": record.object_date,
                "medium": record.medium,
                "appraised_value_usd": record.appraised_value_usd,
                "lender_museum_id": record.lender_museum_id,
            }
            for record in sorted(self.config.catalog_objects.values(), key=lambda row: row.object_id)
        ]
        return {"objects": objects, "total": len(objects)}


TOOL_CLASS = PinewoodConservation
