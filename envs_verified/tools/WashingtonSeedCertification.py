"""WashingtonSeedCertification — the certification-program reviewer's console in the
2026 SkagitSeed network. It imports grower field-inspection requests and AOSA lab
reports, records and versions field-inspection results, and issues or corrects
versioned certification decisions with contiguous seed-tag ranges."""

import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, TypeVar

from pydantic import BaseModel, Field

from src.utils.decorator import tool


PROGRAM_ID = "SKAGIT-SEED-2026"
TAG_PREFIX = "WA-2026-"

CROP_CODES = ("SPINACH", "BEET", "CABBAGE")
REQUEST_STATUSES = ("SUBMITTED", "WITHDRAWN")
REPORT_STATUSES = ("FINAL", "CORRECTED", "VOID")
INSPECTION_RESULTS = ("PASS", "CONDITIONAL", "FAIL")
VERSION_STATUSES = ("FINAL", "CORRECTED", "VOID")
DECISIONS = ("CERTIFIED", "CONDITIONAL", "REJECTED")
DECISION_FILTERS = ("CERTIFIED", "CONDITIONAL", "REJECTED", "WITHDRAWN")
CLASSES = ("BREEDER", "FOUNDATION", "REGISTERED", "CERTIFIED")

PURITY_CERTIFIED_MIN = 98.0
GERMINATION_CERTIFIED_MIN = 85.0
PURITY_CONDITIONAL_MIN = 97.0
GERMINATION_CONDITIONAL_MIN = 80.0
NOXIOUS_CONDITIONAL_MAX = 1


# --------------------------------------------------------------------------- errors


class _Refusal(Exception):
    """Controlled refusal carrying the console's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


# ------------------------------------------------------------------- time handling


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be a timezone-aware ISO 8601 instant.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be a timezone-aware ISO 8601 instant; got {value!r}.",
            field,
        )
    if parsed.tzinfo is None or parsed.tzinfo.utcoffset(parsed) is None:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must carry a timezone offset or Z; got {value!r}.",
            field,
        )
    return parsed


def _pacific_date(instant: datetime) -> date:
    """America/Los_Angeles calendar date for an instant (US DST rules, no tzdata)."""
    utc = instant.astimezone(timezone.utc)
    year = utc.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), time(10, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), time(9, 0), tzinfo=timezone.utc)
    offset = -7 if dst_start <= utc < dst_end else -8
    return (utc + timedelta(hours=offset)).date()


def _parse_calendar_date(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("invalid_date", f"{field} must be a YYYY-MM-DD calendar date.", field)
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise _Refusal(
            "invalid_date",
            f"{field} must be a YYYY-MM-DD calendar date; got {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_date",
            f"{field} must be a real YYYY-MM-DD calendar date; got {value!r}.",
            field,
        )


# ------------------------------------------------------------------- type checking


def _as_str(value, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise _Refusal("invalid_type", f"{field} must be a non-empty string.", field)
    return value


def _as_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_type", f"{field} must be an integer.", field)
    return value


def _as_float(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_type", f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_number", f"{field} must be a finite number.", field)
    return number


def _row_key(business_id: str, version: int) -> str:
    return f"{business_id}#{version}"


RowT = TypeVar("RowT")


def _versions(
    collection: Dict[str, RowT],
    id_attr: str,
    version_attr: str,
    business_id: str,
) -> Dict[int, RowT]:
    found: Dict[int, RowT] = {}
    for row in collection.values():
        if getattr(row, id_attr) == business_id:
            found[getattr(row, version_attr)] = row
    return found


# ------------------------------------------------------------------------ entities


class FieldInspectionRequest(BaseModel):
    """A grower field-inspection request version exactly as received on the wire."""

    request_id: str = Field(description="Grower business request ID, for example FIR-2026-0042.")
    request_version: int = Field(ge=1, description="Version number; higher is newer.")
    program_id: Literal["SKAGIT-SEED-2026"] = Field(description="Program identifier.")
    field_id: str = Field(description="Grower field identifier, for example FLD-SK-0142.")
    crop_code: Literal["SPINACH", "BEET", "CABBAGE"] = Field(description="Crop code.")
    variety: str = Field(description="Variety name, for example Olympia.")
    acreage: float = Field(gt=0, description="Applied acreage in acres.")
    planting_date: str = Field(description="Planting date YYYY-MM-DD in America/Los_Angeles.")
    requested_inspection_date: str = Field(
        description="Advisory requested inspection date YYYY-MM-DD."
    )
    isolation_declaration: bool = Field(description="Grower isolation declaration.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="Request status.")
    submitted_at: str = Field(description="Timezone-aware submission instant.")
    supersedes_request_version: Optional[int] = Field(
        default=None, description="Exact predecessor version; null on version 1."
    )


class AnalysisReport(BaseModel):
    """A laboratory analysis report version exactly as received on the wire."""

    report_id: str = Field(description="Laboratory report business ID, for example SAR-2026-0214.")
    report_version: int = Field(ge=1, description="Version number; higher is newer.")
    sample_order_id: str = Field(description="Laboratory sample-order ID preserved from the wire.")
    sample_order_version: int = Field(description="Sample-order version preserved from the wire.")
    program_id: Literal["SKAGIT-SEED-2026"] = Field(description="Program identifier.")
    lot_id: str = Field(description="Conditioned seed-lot identifier.")
    purity_percent: Optional[float] = Field(
        default=None, ge=0, le=100, description="Purity percentage, or null when absent."
    )
    germination_percent: Optional[float] = Field(
        default=None, ge=0, le=100, description="Germination percentage, or null when absent."
    )
    noxious_weed_seeds_per_lb: Optional[int] = Field(
        default=None, ge=0, description="Noxious-weed seeds per pound, or null when absent."
    )
    method_code: str = Field(description="Laboratory method, for example AOSA-2026.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Report status.")
    issued_at: str = Field(description="Timezone-aware issue instant.")
    supersedes_report_version: Optional[int] = Field(
        default=None, description="Exact predecessor version; null on version 1."
    )


class FieldInspectionResult(BaseModel):
    """A recorded field inspection and the outbound versioned result wire."""

    inspection_id: str = Field(description="Inspection business ID, for example INSP-2026-0088.")
    result_version: int = Field(ge=1, description="Version number; higher is newer.")
    request_id: str = Field(description="Exact field-inspection request ID inspected.")
    request_version: int = Field(description="Exact request version inspected.")
    program_id: Literal["SKAGIT-SEED-2026"] = Field(description="Program identifier.")
    field_id: str = Field(description="Field identifier derived from the request.")
    crop_code: Literal["SPINACH", "BEET", "CABBAGE"] = Field(description="Crop code from the request.")
    variety: str = Field(description="Variety derived from the request.")
    result: Literal["PASS", "CONDITIONAL", "FAIL"] = Field(description="Inspection result.")
    inspected_on: str = Field(description="Physical inspection date YYYY-MM-DD.")
    inspector_id: str = Field(description="Credentialed inspector ID.")
    conditions: Optional[str] = Field(default=None, description="Null when no conditions apply.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Result version status.")
    issued_at: str = Field(description="Timezone-aware export instant.")
    supersedes_result_version: Optional[int] = Field(
        default=None, description="Exact predecessor version; null on version 1."
    )


class CertificationDecision(BaseModel):
    """A certification decision version and its contiguous tag allocation."""

    decision_id: str = Field(description="Decision business ID, for example CD-2026-0088.")
    decision_version: int = Field(ge=1, description="Version number; higher is newer.")
    program_id: Literal["SKAGIT-SEED-2026"] = Field(description="Program identifier.")
    lot_id: str = Field(description="Conditioned seed-lot identifier.")
    field_id: str = Field(description="Field identifier derived from the cited inspection.")
    crop_code: Literal["SPINACH", "BEET", "CABBAGE"] = Field(description="Crop code.")
    variety: str = Field(description="Variety.")
    certification_class: Literal["BREEDER", "FOUNDATION", "REGISTERED", "CERTIFIED"] = Field(
        description="Seed class of the lot."
    )
    decision: Literal["CERTIFIED", "CONDITIONAL", "REJECTED", "WITHDRAWN"] = Field(
        description="Substantive decision; WITHDRAWN only on a VOID version."
    )
    analysis_report_id: str = Field(description="Exact cited laboratory report ID.")
    analysis_report_version: int = Field(description="Exact cited report version.")
    field_inspection_result_id: str = Field(description="Exact cited inspection ID.")
    field_inspection_result_version: int = Field(description="Exact cited inspection version.")
    tag_prefix: str = Field(description="Certified-seed tag prefix.")
    tag_start_number: int = Field(description="First tag number of the range.")
    tag_end_number: int = Field(description="Last tag number of the range.")
    tag_count: int = Field(description="Contiguous tag count of the range.")
    valid_through: str = Field(description="Last validity date YYYY-MM-DD.")
    conditions: Optional[str] = Field(default=None, description="Null when no conditions apply.")
    decided_at: str = Field(description="Timezone-aware decision instant.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Decision version status.")
    supersedes_decision_version: Optional[int] = Field(
        default=None, description="Exact predecessor version; null on version 1."
    )


class TagAllocation(BaseModel):
    """One contiguous tag range granted to a decision version."""

    decision_id: str = Field(description="Decision that owns the range.")
    decision_version: int = Field(description="Decision version that owns the range.")
    start_number: int = Field(description="First tag number in the range.")
    end_number: int = Field(description="Last tag number in the range.")
    state: Literal["ACTIVE", "RETIRED"] = Field(description="Whether the range currently grants authority.")


class TagRegister(BaseModel):
    """Internal monotonic allocation state for WA-2026- tag numbers."""

    tag_prefix: str = Field(default=TAG_PREFIX, description="Certified-seed tag prefix.")
    next_unissued_number: int = Field(default=4201, description="Next never-allocated tag number.")
    allocations: List[TagAllocation] = Field(default_factory=list, description="Granted tag ranges.")


class ReferenceField(BaseModel):
    """A shared field row used by every SkagitSeed member."""

    field_id: str = Field(description="Field identifier.")
    field_name: str = Field(description="Field name.")
    acreage: float = Field(description="Field acreage in acres.")
    grower: str = Field(description="Grower of record.")


class CertificationClassRow(BaseModel):
    """A closed seed-class row and its tag colour."""

    code: Literal["BREEDER", "FOUNDATION", "REGISTERED", "CERTIFIED"] = Field(description="Class code.")
    tag_color: Optional[str] = Field(default=None, description="Tag colour, or null for breeder seed.")


class ReferenceCatalog(BaseModel):
    """Static member-local reference rows."""

    program_id: str = Field(default=PROGRAM_ID, description="Common program identifier.")
    time_zone: str = Field(default="America/Los_Angeles", description="IANA time zone.")
    currency: str = Field(default="USD", description="Currency code.")
    fields: List[ReferenceField] = Field(default_factory=list, description="Shared field rows.")
    crop_codes: List[str] = Field(default_factory=list, description="Closed crop-code list.")
    varieties: List[str] = Field(default_factory=list, description="Known varieties.")
    certification_classes: List[CertificationClassRow] = Field(
        default_factory=list, description="Closed seed-class rows."
    )
    method_codes: List[str] = Field(default_factory=list, description="Recognised laboratory methods.")
    tests: List[str] = Field(default_factory=list, description="Laboratory test set.")
    inspectors: List[str] = Field(default_factory=list, description="Credentialed inspector IDs.")
    prohibited_noxious_weeds: List[str] = Field(
        default_factory=list, description="Prohibited noxious weeds (WAC 16-302-100 extract)."
    )


def _default_reference() -> ReferenceCatalog:
    return ReferenceCatalog(
        fields=[
            ReferenceField(
                field_id="FLD-SK-0142",
                field_name="Riverbend Spinach Block 7",
                acreage=12.5,
                grower="Skagit Growers Cooperative",
            )
        ],
        crop_codes=["SPINACH", "BEET", "CABBAGE"],
        varieties=["Olympia"],
        certification_classes=[
            CertificationClassRow(code="BREEDER", tag_color=None),
            CertificationClassRow(code="FOUNDATION", tag_color="white"),
            CertificationClassRow(code="REGISTERED", tag_color="purple"),
            CertificationClassRow(code="CERTIFIED", tag_color="blue"),
        ],
        method_codes=["AOSA-2026"],
        tests=["PURITY", "GERMINATION", "NOXIOUS_WEED"],
        inspectors=["WSCIA-INS-014", "WSCIA-INS-021"],
        prohibited_noxious_weeds=[
            "Canada thistle (Cirsium arvense)",
            "dodder (Cuscuta spp.)",
            "field bindweed (Convolvulus arvensis)",
            "jointed goatgrass (Aegilops cylindrica)",
            "quackgrass (Elymus repens)",
            "Palmer amaranth (Amaranthus palmeri)",
        ],
    )


def _opening_requests() -> Dict[str, FieldInspectionRequest]:
    opening = FieldInspectionRequest(
        request_id="FIR-2026-0042",
        request_version=1,
        program_id=PROGRAM_ID,
        field_id="FLD-SK-0142",
        crop_code="SPINACH",
        variety="Olympia",
        acreage=12.5,
        planting_date="2025-09-12",
        requested_inspection_date="2026-07-06",
        isolation_declaration=True,
        status="SUBMITTED",
        submitted_at="2026-06-29T15:00:00Z",
        supersedes_request_version=None,
    )
    return {_row_key(opening.request_id, opening.request_version): opening}


class MainModel(BaseModel):
    """Complete WashingtonSeedCertification console state."""

    current_time: str = Field(
        default="2026-07-01T15:00:00+00:00",
        description="Current instant owned by the runtime clock.",
    )
    reference: ReferenceCatalog = Field(default_factory=_default_reference, description="Reference rows.")
    tag_register: TagRegister = Field(default_factory=TagRegister, description="Tag allocation state.")
    inspection_seq: int = Field(default=0, description="Last issued inspection number.")
    decision_seq: int = Field(default=0, description="Last issued decision number.")
    field_inspection_requests: Dict[str, FieldInspectionRequest] = Field(
        default_factory=_opening_requests, description="Received request versions keyed by id and version."
    )
    analysis_reports: Dict[str, AnalysisReport] = Field(
        default_factory=dict, description="Received report versions keyed by id and version."
    )
    field_inspections: Dict[str, FieldInspectionResult] = Field(
        default_factory=dict, description="Recorded inspection versions keyed by id and version."
    )
    certification_decisions: Dict[str, CertificationDecision] = Field(
        default_factory=dict, description="Decision versions keyed by id and version."
    )


# ------------------------------------------------------------- authoring invariants


AUTHORING_POLICY = {
    "seed": ["/field_inspection_requests", "/analysis_reports", "/reference/fields"],
    "advance": [],
    "protected": [
        "/field_inspections",
        "/certification_decisions",
        "/tag_register",
        "/inspection_seq",
        "/decision_seq",
        "/current_time",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check version links and tag-allocation consistency of authored state."""
    requests = after.get("field_inspection_requests") or {}
    for row in requests.values():
        rid = row.get("request_id")
        ver = row.get("request_version")
        if row.get("program_id") != PROGRAM_ID:
            raise ValueError(
                f"request {rid} v{ver}: program_id must be {PROGRAM_ID}, got {row.get('program_id')!r}"
            )
        if ver == 1:
            if row.get("supersedes_request_version") is not None:
                raise ValueError(
                    f"request {rid} v1: supersedes_request_version must be null, "
                    f"got {row.get('supersedes_request_version')!r}"
                )
        else:
            if row.get("supersedes_request_version") != ver - 1:
                raise ValueError(
                    f"request {rid} v{ver}: supersedes_request_version must be {ver - 1}, "
                    f"got {row.get('supersedes_request_version')!r}"
                )
            has_predecessor = any(
                row.get("request_id") == rid and row.get("request_version") == ver - 1
                for row in requests.values()
            )
            if not has_predecessor:
                raise ValueError(f"request {rid} v{ver}: predecessor version {ver - 1} is missing")

    reports = after.get("analysis_reports") or {}
    for row in reports.values():
        rid = row.get("report_id")
        ver = row.get("report_version")
        if row.get("program_id") != PROGRAM_ID:
            raise ValueError(
                f"report {rid} v{ver}: program_id must be {PROGRAM_ID}, got {row.get('program_id')!r}"
            )
        if ver == 1:
            if row.get("supersedes_report_version") is not None:
                raise ValueError(
                    f"report {rid} v1: supersedes_report_version must be null, "
                    f"got {row.get('supersedes_report_version')!r}"
                )
        else:
            if row.get("supersedes_report_version") != ver - 1:
                raise ValueError(
                    f"report {rid} v{ver}: supersedes_report_version must be {ver - 1}, "
                    f"got {row.get('supersedes_report_version')!r}"
                )
            has_predecessor = any(
                row.get("report_id") == rid and row.get("report_version") == ver - 1
                for row in reports.values()
            )
            if not has_predecessor:
                raise ValueError(f"report {rid} v{ver}: predecessor version {ver - 1} is missing")

    register = after.get("tag_register") or {}
    allocations = register.get("allocations") or []
    spans: List[Tuple[int, int, str]] = []
    for alloc in allocations:
        start = alloc.get("start_number")
        end = alloc.get("end_number")
        if end < start:
            raise ValueError(
                f"tag allocation for {alloc.get('decision_id')}: end_number {end} must not be "
                f"below start_number {start}"
            )
        spans.append((start, end, str(alloc.get("decision_id"))))
    spans.sort()
    max_end = max((end for _, end, _ in spans), default=None)
    next_number = register.get("next_unissued_number")
    if max_end is not None and next_number <= max_end:
        raise ValueError(
            f"tag_register/next_unissued_number {next_number} must exceed the highest issued tag "
            f"number {max_end}"
        )
    for i in range(len(spans)):
        for j in range(i + 1, len(spans)):
            if spans[i][2] != spans[j][2] and spans[i][1] >= spans[j][0]:
                raise ValueError(
                    f"tag ranges for {spans[i][2]} ({spans[i][0]}-{spans[i][1]}) and "
                    f"{spans[j][2]} ({spans[j][0]}-{spans[j][1]}) overlap"
                )


# -------------------------------------------------------------------------- console


class WashingtonSeedCertification:
    """Certification-program reviewer's console for the 2026 SkagitSeed network."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ internals

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _pacific_date(self._now())

    def _next_inspection_id(self) -> Tuple[str, int]:
        seq = self.config.inspection_seq
        taken = {row.inspection_id for row in self.config.field_inspections.values()}
        while True:
            seq += 1
            candidate = f"INSP-2026-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    def _next_decision_id(self) -> Tuple[str, int]:
        seq = self.config.decision_seq
        taken = {row.decision_id for row in self.config.certification_decisions.values()}
        while True:
            seq += 1
            candidate = f"CD-2026-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    def _normalize_conditions(self, result: str, conditions: Optional[str]) -> Optional[str]:
        if conditions is not None and not isinstance(conditions, str):
            raise _Refusal("invalid_type", "conditions must be a string or null.", "conditions")
        if result == "PASS":
            if conditions is not None:
                raise _Refusal("invalid_conditions", "conditions must be null for a PASS result.", "conditions")
            return None
        if result == "CONDITIONAL":
            if conditions is None or not conditions.strip():
                raise _Refusal(
                    "invalid_conditions",
                    "conditions must be a non-empty string for a CONDITIONAL result.",
                    "conditions",
                )
            return conditions
        if conditions is None or not conditions.strip():
            return None
        return conditions

    def _resolve_report_evidence(self, report_id: str, version: int) -> AnalysisReport:
        rid = _as_str(report_id, "analysis_report_id")
        ver = _as_int(version, "analysis_report_version")
        versions = _versions(self.config.analysis_reports, "report_id", "report_version", rid)
        if not versions:
            raise _Refusal(
                "unknown_evidence",
                f"No analysis report {rid} has been received; no decision was written.",
                "analysis_report_id",
            )
        if ver not in versions:
            raise _Refusal(
                "unknown_evidence",
                f"Analysis report {rid} has no version {ver}; received versions are "
                f"{sorted(versions)}.",
                "analysis_report_version",
            )
        highest = max(versions)
        row = versions[ver]
        if row.status == "VOID" or ver != highest:
            raise _Refusal(
                "evidence_not_current",
                f"Analysis report {rid} version {ver} is not the current non-VOID version "
                f"(current is v{highest}); import a newer version or cite v{highest}.",
                "analysis_report_version",
            )
        if row.status not in ("FINAL", "CORRECTED"):
            raise _Refusal(
                "evidence_not_eligible",
                f"Analysis report {rid} version {ver} has status {row.status}; only FINAL or "
                f"CORRECTED evidence can support a decision.",
                "analysis_report_version",
            )
        if row.method_code not in self.config.reference.method_codes:
            raise _Refusal(
                "unsupported_method",
                f"Analysis report {rid} version {ver} uses method_code {row.method_code!r}; "
                f"recognised methods are {self.config.reference.method_codes}.",
                "analysis_report_id",
            )
        return row

    def _resolve_inspection_evidence(self, inspection_id: str, version: int) -> FieldInspectionResult:
        iid = _as_str(inspection_id, "field_inspection_result_id")
        ver = _as_int(version, "field_inspection_result_version")
        versions = _versions(self.config.field_inspections, "inspection_id", "result_version", iid)
        if not versions:
            raise _Refusal(
                "unknown_evidence",
                f"No field-inspection result {iid} has been recorded; no decision was written.",
                "field_inspection_result_id",
            )
        if ver not in versions:
            raise _Refusal(
                "unknown_evidence",
                f"Field-inspection result {iid} has no version {ver}; recorded versions are "
                f"{sorted(versions)}.",
                "field_inspection_result_version",
            )
        highest = max(versions)
        row = versions[ver]
        if row.status == "VOID" or ver != highest:
            raise _Refusal(
                "evidence_not_current",
                f"Field-inspection result {iid} version {ver} is not the current non-VOID version "
                f"(current is v{highest}).",
                "field_inspection_result_version",
            )
        if row.status not in ("FINAL", "CORRECTED"):
            raise _Refusal(
                "evidence_not_eligible",
                f"Field-inspection result {iid} version {ver} has status {row.status}; only FINAL "
                f"or CORRECTED evidence can support a decision.",
                "field_inspection_result_version",
            )
        if row.result not in ("PASS", "CONDITIONAL"):
            raise _Refusal(
                "evidence_not_eligible",
                f"Field-inspection result {iid} version {ver} is {row.result}; a FAIL result cannot "
                f"support a certification decision.",
                "field_inspection_result_id",
            )
        return row

    def _check_decision_rules(
        self,
        decision: str,
        conditions: Optional[str],
        report: AnalysisReport,
        inspection: FieldInspectionResult,
    ) -> Optional[str]:
        if conditions is not None and not isinstance(conditions, str):
            raise _Refusal("invalid_type", "conditions must be a string or null.", "conditions")
        if decision not in DECISIONS:
            raise _Refusal(
                "invalid_decision",
                "decision must be CERTIFIED, CONDITIONAL or REJECTED; WITHDRAWN is written only by "
                "the VOID action.",
                "decision",
            )
        if decision == "CERTIFIED":
            if inspection.result != "PASS":
                raise _Refusal(
                    "inspection_result_mismatch",
                    f"A CERTIFIED decision requires a PASS field-inspection result; "
                    f"{inspection.inspection_id} v{inspection.result_version} is {inspection.result}.",
                    "field_inspection_result_id",
                )
            if conditions is not None:
                raise _Refusal(
                    "invalid_conditions", "conditions must be null for a CERTIFIED decision.", "conditions"
                )
            if report.purity_percent is None or report.purity_percent < PURITY_CERTIFIED_MIN:
                raise _Refusal(
                    "minimum_not_met",
                    f"A CERTIFIED decision requires purity_percent of at least "
                    f"{PURITY_CERTIFIED_MIN}; analysis report {report.report_id} "
                    f"v{report.report_version} has {report.purity_percent}.",
                    "analysis_report_version",
                )
            if report.germination_percent is None or report.germination_percent < GERMINATION_CERTIFIED_MIN:
                raise _Refusal(
                    "minimum_not_met",
                    f"A CERTIFIED decision requires germination_percent of at least "
                    f"{GERMINATION_CERTIFIED_MIN}; analysis report {report.report_id} "
                    f"v{report.report_version} has {report.germination_percent}.",
                    "analysis_report_version",
                )
            if report.noxious_weed_seeds_per_lb != 0:
                raise _Refusal(
                    "minimum_not_met",
                    f"A CERTIFIED decision requires zero noxious_weed_seeds_per_lb; analysis report "
                    f"{report.report_id} v{report.report_version} has "
                    f"{report.noxious_weed_seeds_per_lb}.",
                    "analysis_report_version",
                )
            return None

        if conditions is None or not conditions.strip():
            raise _Refusal(
                "invalid_conditions",
                f"conditions must be a non-empty reason for a {decision} decision.",
                "conditions",
            )
        if decision == "CONDITIONAL":
            if report.purity_percent is None or report.purity_percent < PURITY_CONDITIONAL_MIN:
                raise _Refusal(
                    "minimum_not_met",
                    f"A CONDITIONAL decision requires purity_percent of at least "
                    f"{PURITY_CONDITIONAL_MIN}; analysis report {report.report_id} "
                    f"v{report.report_version} has {report.purity_percent}.",
                    "analysis_report_version",
                )
            if report.germination_percent is None or report.germination_percent < GERMINATION_CONDITIONAL_MIN:
                raise _Refusal(
                    "minimum_not_met",
                    f"A CONDITIONAL decision requires germination_percent of at least "
                    f"{GERMINATION_CONDITIONAL_MIN}; analysis report {report.report_id} "
                    f"v{report.report_version} has {report.germination_percent}.",
                    "analysis_report_version",
                )
            if (
                report.noxious_weed_seeds_per_lb is None
                or report.noxious_weed_seeds_per_lb > NOXIOUS_CONDITIONAL_MAX
            ):
                raise _Refusal(
                    "minimum_not_met",
                    f"A CONDITIONAL decision requires noxious_weed_seeds_per_lb of at most "
                    f"{NOXIOUS_CONDITIONAL_MAX}; analysis report {report.report_id} "
                    f"v{report.report_version} has {report.noxious_weed_seeds_per_lb}.",
                    "analysis_report_version",
                )
        return conditions

    def _evidence_current(self, row: CertificationDecision) -> bool:
        report_versions = _versions(
            self.config.analysis_reports, "report_id", "report_version", row.analysis_report_id
        )
        report = report_versions.get(row.analysis_report_version)
        if report is None or max(report_versions) != row.analysis_report_version:
            return False
        if report.status == "VOID":
            return False
        inspection_versions = _versions(
            self.config.field_inspections,
            "inspection_id",
            "result_version",
            row.field_inspection_result_id,
        )
        inspection = inspection_versions.get(row.field_inspection_result_version)
        if inspection is None or max(inspection_versions) != row.field_inspection_result_version:
            return False
        if inspection.status == "VOID":
            return False
        return True

    # ------------------------------------------------------- request import / read

    def _validate_request_wire(
        self,
        request_id,
        request_version,
        program_id,
        field_id,
        crop_code,
        variety,
        acreage,
        planting_date,
        requested_inspection_date,
        isolation_declaration,
        status,
        submitted_at,
        supersedes_request_version,
    ) -> FieldInspectionRequest:
        rid = _as_str(request_id, "request_id")
        ver = _as_int(request_version, "request_version")
        if ver < 1:
            raise _Refusal(
                "invalid_request_version", f"request_version must be at least 1; got {ver}.", "request_version"
            )
        if _as_str(program_id, "program_id") != PROGRAM_ID:
            raise _Refusal("invalid_program", f"program_id must be {PROGRAM_ID}.", "program_id")
        fid = _as_str(field_id, "field_id")
        if _as_str(crop_code, "crop_code") not in CROP_CODES:
            raise _Refusal(
                "invalid_crop_code", f"crop_code must be one of {list(CROP_CODES)}.", "crop_code"
            )
        var = _as_str(variety, "variety")
        acres = _as_float(acreage, "acreage")
        if acres <= 0:
            raise _Refusal("invalid_acreage", f"acreage must be greater than 0; got {acres}.", "acreage")
        planted = _parse_calendar_date(planting_date, "planting_date")
        requested = _parse_calendar_date(requested_inspection_date, "requested_inspection_date")
        if planted > requested:
            raise _Refusal(
                "invalid_date_order",
                f"planting_date {planting_date} must not be after requested_inspection_date "
                f"{requested_inspection_date}.",
                "planting_date",
            )
        if not isinstance(isolation_declaration, bool):
            raise _Refusal(
                "invalid_type", "isolation_declaration must be a boolean.", "isolation_declaration"
            )
        if status not in REQUEST_STATUSES:
            raise _Refusal(
                "invalid_status", f"status must be one of {list(REQUEST_STATUSES)}.", "status"
            )
        submitted = _parse_instant(submitted_at, "submitted_at")
        if submitted > self._now():
            raise _Refusal(
                "future_submission",
                f"submitted_at {submitted_at} is after current_time {self.config.current_time}.",
                "submitted_at",
            )
        existing = _versions(
            self.config.field_inspection_requests, "request_id", "request_version", rid
        )
        if ver == 1:
            if supersedes_request_version is not None:
                raise _Refusal(
                    "invalid_supersedes",
                    "supersedes_request_version must be null on version 1.",
                    "supersedes_request_version",
                )
        else:
            if isinstance(supersedes_request_version, bool) or not isinstance(
                supersedes_request_version, int
            ):
                raise _Refusal(
                    "invalid_supersedes",
                    f"supersedes_request_version must be {ver - 1} for version {ver}.",
                    "supersedes_request_version",
                )
            if supersedes_request_version != ver - 1:
                raise _Refusal(
                    "invalid_supersedes",
                    f"supersedes_request_version must be {ver - 1} for version {ver}; got "
                    f"{supersedes_request_version}.",
                    "supersedes_request_version",
                )
            if (ver - 1) not in existing:
                raise _Refusal(
                    "predecessor_missing",
                    f"Request {rid} version {ver - 1} has not been received; it must exist before "
                    f"version {ver}.",
                    "supersedes_request_version",
                )
        candidate = FieldInspectionRequest(
            request_id=rid,
            request_version=ver,
            program_id=PROGRAM_ID,
            field_id=fid,
            crop_code=crop_code,
            variety=var,
            acreage=acres,
            planting_date=planting_date,
            requested_inspection_date=requested_inspection_date,
            isolation_declaration=isolation_declaration,
            status=status,
            submitted_at=submitted_at,
            supersedes_request_version=supersedes_request_version,
        )
        stored = existing.get(ver)
        if stored is not None:
            if stored.model_dump() == candidate.model_dump():
                raise _Refusal(
                    "duplicate_import",
                    "An identical request version is already stored; no write was made.",
                    "request_id",
                )
            raise _Refusal(
                "version_conflict",
                f"Request {rid} version {ver} is already stored with different values; a changed "
                f"version must use a new request_version.",
                "request_version",
            )
        highest = max(existing) if existing else 0
        if ver != highest + 1:
            raise _Refusal(
                "version_out_of_sequence",
                f"Request {rid} version {ver} is not the next version; the current highest is "
                f"{highest}.",
                "request_version",
            )
        return candidate

    @tool
    def import_field_inspection_request(
        self,
        request_id: str,
        request_version: int,
        program_id: str,
        field_id: str,
        crop_code: Literal["SPINACH", "BEET", "CABBAGE"],
        variety: str,
        acreage: float,
        planting_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        requested_inspection_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        isolation_declaration: bool,
        status: Literal["SUBMITTED", "WITHDRAWN"],
        submitted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        supersedes_request_version: Optional[int],
    ) -> dict:
        """Receive a SkagitGrowersCoop field-inspection request version verbatim.

        Args:
            request_id: Grower business request ID, for example FIR-2026-0042.
            request_version: Version from the wire; at least 1 and the next version after the current highest.
            program_id: Program identifier; must be SKAGIT-SEED-2026.
            field_id: Grower field identifier, for example FLD-SK-0142.
            crop_code: SPINACH, BEET or CABBAGE.
            variety: Variety name, for example Olympia.
            acreage: Applied acreage in acres; must be greater than 0.
            planting_date: Planting date YYYY-MM-DD in America/Los_Angeles; not after requested_inspection_date.
            requested_inspection_date: Advisory requested inspection date YYYY-MM-DD in America/Los_Angeles.
            isolation_declaration: Grower isolation declaration.
            status: SUBMITTED or WITHDRAWN.
            submitted_at: Timezone-aware ISO 8601 submission instant; not after current_time.
            supersedes_request_version: Null on version 1, otherwise request_version minus 1; that predecessor must already be received.

        Returns:
            The stored request with exactly the wire keys. An identical duplicate or an out-of-sequence version returns an error envelope and writes nothing.
        """
        try:
            record = self._validate_request_wire(
                request_id,
                request_version,
                program_id,
                field_id,
                crop_code,
                variety,
                acreage,
                planting_date,
                requested_inspection_date,
                isolation_declaration,
                status,
                submitted_at,
                supersedes_request_version,
            )
        except _Refusal as exc:
            return exc.envelope()
        self.config.field_inspection_requests[_row_key(record.request_id, record.request_version)] = record
        return record.model_dump()

    @tool
    def list_field_inspection_requests(
        self,
        request_id: Optional[str] = None,
        field_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        request_version: Optional[int] = None,
    ) -> dict:
        """List received field-inspection request versions, including withdrawn and superseded ones.

        Args:
            request_id: Filter by exact grower request ID.
            field_id: Filter by exact field ID.
            status: Filter by SUBMITTED or WITHDRAWN.
            request_version: Filter by exact request version.

        Returns:
            A requests array sorted by request_id then version holding every wire field plus is_current, true for the highest version of that request; empty when nothing matches.
        """
        try:
            if status is not None and status not in REQUEST_STATUSES:
                raise _Refusal(
                    "invalid_filter",
                    "The status filter is not a supported request status.",
                    "status",
                )
            if request_version is not None:
                _as_int(request_version, "request_version")
        except _Refusal as exc:
            return exc.envelope()
        highest: Dict[str, int] = {}
        for row in self.config.field_inspection_requests.values():
            current = highest.get(row.request_id, 0)
            highest[row.request_id] = max(current, row.request_version)
        rows = []
        for row in self.config.field_inspection_requests.values():
            if request_id is not None and row.request_id != request_id:
                continue
            if field_id is not None and row.field_id != field_id:
                continue
            if status is not None and row.status != status:
                continue
            if request_version is not None and row.request_version != request_version:
                continue
            rows.append(row)
        rows.sort(key=lambda r: (r.request_id, r.request_version))
        out = []
        for row in rows:
            item = row.model_dump()
            item["is_current"] = row.request_version == highest[row.request_id]
            out.append(item)
        return {"requests": out}

    # --------------------------------------------------------- report import / read

    def _validate_report_wire(
        self,
        report_id,
        report_version,
        sample_order_id,
        sample_order_version,
        program_id,
        lot_id,
        purity_percent,
        germination_percent,
        noxious_weed_seeds_per_lb,
        method_code,
        status,
        issued_at,
        supersedes_report_version,
    ) -> AnalysisReport:
        rid = _as_str(report_id, "report_id")
        ver = _as_int(report_version, "report_version")
        if ver < 1:
            raise _Refusal(
                "invalid_report_version", f"report_version must be at least 1; got {ver}.", "report_version"
            )
        so_id = _as_str(sample_order_id, "sample_order_id")
        so_ver = _as_int(sample_order_version, "sample_order_version")
        if _as_str(program_id, "program_id") != PROGRAM_ID:
            raise _Refusal("invalid_program", f"program_id must be {PROGRAM_ID}.", "program_id")
        lot = _as_str(lot_id, "lot_id")
        purity = None
        if purity_percent is not None:
            purity = _as_float(purity_percent, "purity_percent")
            if purity < 0 or purity > 100:
                raise _Refusal(
                    "invalid_percentage",
                    f"purity_percent must be between 0 and 100; got {purity}.",
                    "purity_percent",
                )
        germination = None
        if germination_percent is not None:
            germination = _as_float(germination_percent, "germination_percent")
            if germination < 0 or germination > 100:
                raise _Refusal(
                    "invalid_percentage",
                    f"germination_percent must be between 0 and 100; got {germination}.",
                    "germination_percent",
                )
        noxious = None
        if noxious_weed_seeds_per_lb is not None:
            noxious = _as_int(noxious_weed_seeds_per_lb, "noxious_weed_seeds_per_lb")
            if noxious < 0:
                raise _Refusal(
                    "invalid_count",
                    f"noxious_weed_seeds_per_lb must be non-negative; got {noxious}.",
                    "noxious_weed_seeds_per_lb",
                )
        method = _as_str(method_code, "method_code")
        if status not in REPORT_STATUSES:
            raise _Refusal("invalid_status", f"status must be one of {list(REPORT_STATUSES)}.", "status")
        issued = _parse_instant(issued_at, "issued_at")
        if issued > self._now():
            raise _Refusal(
                "future_issue",
                f"issued_at {issued_at} is after current_time {self.config.current_time}.",
                "issued_at",
            )
        existing = _versions(self.config.analysis_reports, "report_id", "report_version", rid)
        if ver == 1:
            if supersedes_report_version is not None:
                raise _Refusal(
                    "invalid_supersedes",
                    "supersedes_report_version must be null on version 1.",
                    "supersedes_report_version",
                )
        else:
            if isinstance(supersedes_report_version, bool) or not isinstance(
                supersedes_report_version, int
            ):
                raise _Refusal(
                    "invalid_supersedes",
                    f"supersedes_report_version must be {ver - 1} for version {ver}.",
                    "supersedes_report_version",
                )
            if supersedes_report_version != ver - 1:
                raise _Refusal(
                    "invalid_supersedes",
                    f"supersedes_report_version must be {ver - 1} for version {ver}; got "
                    f"{supersedes_report_version}.",
                    "supersedes_report_version",
                )
            predecessor = existing.get(ver - 1)
            if predecessor is None:
                raise _Refusal(
                    "predecessor_missing",
                    f"Report {rid} version {ver - 1} has not been received; it must exist before "
                    f"version {ver}.",
                    "supersedes_report_version",
                )
            if predecessor.status == "VOID":
                raise _Refusal(
                    "report_terminal",
                    f"Report {rid} version {ver - 1} is VOID and terminal; a replacement report must "
                    f"use a new report_id.",
                    "supersedes_report_version",
                )
        candidate = AnalysisReport(
            report_id=rid,
            report_version=ver,
            sample_order_id=so_id,
            sample_order_version=so_ver,
            program_id=PROGRAM_ID,
            lot_id=lot,
            purity_percent=purity,
            germination_percent=germination,
            noxious_weed_seeds_per_lb=noxious,
            method_code=method,
            status=status,
            issued_at=issued_at,
            supersedes_report_version=supersedes_report_version,
        )
        stored = existing.get(ver)
        if stored is not None:
            if stored.model_dump() == candidate.model_dump():
                raise _Refusal(
                    "duplicate_import",
                    "An identical report version is already stored; no write was made.",
                    "report_id",
                )
            raise _Refusal(
                "version_conflict",
                f"Report {rid} version {ver} is already stored with different values; a changed "
                f"version must use a new report_version.",
                "report_version",
            )
        highest = max(existing) if existing else 0
        if ver != highest + 1:
            raise _Refusal(
                "version_out_of_sequence",
                f"Report {rid} version {ver} is not the next version; the current highest is "
                f"{highest}.",
                "report_version",
            )
        return candidate

    @tool
    def import_analysis_report(
        self,
        report_id: str,
        report_version: int,
        sample_order_id: str,
        sample_order_version: int,
        program_id: str,
        lot_id: str,
        purity_percent: Optional[float],
        germination_percent: Optional[float],
        noxious_weed_seeds_per_lb: Optional[int],
        method_code: str,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        supersedes_report_version: Optional[int],
    ) -> dict:
        """Receive a PugetSeedLab analysis report version verbatim as lot-level evidence.

        Args:
            report_id: Laboratory report business ID, for example SAR-2026-0214.
            report_version: Version from the wire; at least 1 and the next version after the current highest.
            sample_order_id: Laboratory sample-order ID preserved from the wire.
            sample_order_version: Sample-order version preserved from the wire.
            program_id: Program identifier; must be SKAGIT-SEED-2026.
            lot_id: Conditioned seed-lot identifier, for example LOT-SK-2026-0142.
            purity_percent: Purity percentage 0-100, or null when that test was not ordered or has not resulted.
            germination_percent: Germination percentage 0-100, or null when not ordered or not resulted.
            noxious_weed_seeds_per_lb: Non-negative noxious-weed count per pound, or null when not ordered or not resulted.
            method_code: Laboratory method, for example AOSA-2026.
            status: FINAL, CORRECTED or VOID.
            issued_at: Timezone-aware ISO 8601 issue instant; not after current_time.
            supersedes_report_version: Null on version 1, otherwise report_version minus 1; a VOID predecessor is terminal.

        Returns:
            The stored report with exactly the wire keys. A duplicate, an out-of-sequence version or a version after a VOID predecessor returns an error envelope and writes nothing.
        """
        try:
            record = self._validate_report_wire(
                report_id,
                report_version,
                sample_order_id,
                sample_order_version,
                program_id,
                lot_id,
                purity_percent,
                germination_percent,
                noxious_weed_seeds_per_lb,
                method_code,
                status,
                issued_at,
                supersedes_report_version,
            )
        except _Refusal as exc:
            return exc.envelope()
        self.config.analysis_reports[_row_key(record.report_id, record.report_version)] = record
        return record.model_dump()

    @tool
    def list_analysis_reports(
        self,
        report_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        report_version: Optional[int] = None,
    ) -> dict:
        """List imported analysis report versions, including superseded and VOID evidence.

        Args:
            report_id: Filter by exact laboratory report ID.
            lot_id: Filter by exact conditioned seed-lot ID.
            sample_order_id: Filter by exact laboratory sample-order ID.
            status: Filter by FINAL, CORRECTED or VOID.
            report_version: Filter by exact report version.

        Returns:
            A reports array sorted by report_id then version holding every wire field plus is_current, true only when the row is the highest version of its report and not VOID.
        """
        try:
            if status is not None and status not in REPORT_STATUSES:
                raise _Refusal(
                    "invalid_filter", "The status filter is not a supported report status.", "status"
                )
            if report_version is not None:
                _as_int(report_version, "report_version")
        except _Refusal as exc:
            return exc.envelope()
        highest: Dict[str, AnalysisReport] = {}
        for row in self.config.analysis_reports.values():
            current = highest.get(row.report_id)
            if current is None or row.report_version > current.report_version:
                highest[row.report_id] = row
        rows = []
        for row in self.config.analysis_reports.values():
            if report_id is not None and row.report_id != report_id:
                continue
            if lot_id is not None and row.lot_id != lot_id:
                continue
            if sample_order_id is not None and row.sample_order_id != sample_order_id:
                continue
            if status is not None and row.status != status:
                continue
            if report_version is not None and row.report_version != report_version:
                continue
            rows.append(row)
        rows.sort(key=lambda r: (r.report_id, r.report_version))
        out = []
        for row in rows:
            top = highest[row.report_id]
            item = row.model_dump()
            item["is_current"] = row.report_version == top.report_version and top.status != "VOID"
            out.append(item)
        return {"reports": out}

    # -------------------------------------------------- field inspection recording

    def _build_inspection_issue(
        self,
        inspection_id,
        request_id,
        request_version,
        inspected_on,
        inspector_id,
        result,
        conditions,
    ) -> Tuple[FieldInspectionResult, int]:
        if inspection_id is not None:
            raise _Refusal(
                "unexpected_inspection_id",
                "inspection_id must be omitted for ISSUE; the console allocates it.",
                "inspection_id",
            )
        rid = _as_str(request_id, "request_id")
        ver = _as_int(request_version, "request_version")
        versions = _versions(self.config.field_inspection_requests, "request_id", "request_version", rid)
        request = versions.get(ver)
        if request is None:
            raise _Refusal(
                "unknown_request", f"No received request {rid} version {ver}.", "request_id"
            )
        highest = max(versions)
        if ver != highest:
            raise _Refusal(
                "request_not_current",
                f"Request {rid} version {ver} is superseded; the current version is {highest}.",
                "request_version",
            )
        if request.status != "SUBMITTED":
            raise _Refusal(
                "request_not_current",
                f"Request {rid} version {ver} is {request.status}; only a current SUBMITTED request "
                f"can be inspected.",
                "request_version",
            )
        inspected = _parse_calendar_date(inspected_on, "inspected_on")
        submitted_local = _pacific_date(_parse_instant(request.submitted_at, "submitted_at"))
        if inspected < submitted_local:
            raise _Refusal(
                "invalid_inspection_date",
                f"inspected_on {inspected_on} precedes the submission date "
                f"{submitted_local.isoformat()} in America/Los_Angeles.",
                "inspected_on",
            )
        planted = _parse_calendar_date(request.planting_date, "planting_date")
        if inspected < planted:
            raise _Refusal(
                "invalid_inspection_date",
                f"inspected_on {inspected_on} precedes the planting date {request.planting_date}.",
                "inspected_on",
            )
        today = self._today()
        if inspected > today:
            raise _Refusal(
                "future_inspection_date",
                f"inspected_on {inspected_on} is after the current local date {today.isoformat()}.",
                "inspected_on",
            )
        inspector = _as_str(inspector_id, "inspector_id")
        if inspector not in self.config.reference.inspectors:
            raise _Refusal(
                "unknown_inspector",
                f"inspector_id {inspector} is not on the credentialed roster: "
                f"{self.config.reference.inspectors}.",
                "inspector_id",
            )
        if result not in INSPECTION_RESULTS:
            raise _Refusal(
                "invalid_result", f"result must be one of {list(INSPECTION_RESULTS)}.", "result"
            )
        normalized = self._normalize_conditions(result, conditions)
        new_id, seq = self._next_inspection_id()
        record = FieldInspectionResult(
            inspection_id=new_id,
            result_version=1,
            request_id=rid,
            request_version=ver,
            program_id=PROGRAM_ID,
            field_id=request.field_id,
            crop_code=request.crop_code,
            variety=request.variety,
            result=result,
            inspected_on=inspected_on,
            inspector_id=inspector,
            conditions=normalized,
            status="FINAL",
            issued_at=self.config.current_time,
            supersedes_result_version=None,
        )
        return record, seq

    def _build_inspection_correct(
        self,
        inspection_id,
        request_id,
        request_version,
        inspected_on,
        inspector_id,
        result,
        conditions,
    ) -> FieldInspectionResult:
        iid = _as_str(inspection_id, "inspection_id")
        versions = _versions(self.config.field_inspections, "inspection_id", "result_version", iid)
        if not versions:
            raise _Refusal("unknown_inspection", f"No inspection result {iid} has been recorded.", "inspection_id")
        highest = max(versions)
        prior = versions[highest]
        if prior.status == "VOID":
            raise _Refusal(
                "inspection_void",
                f"Inspection {iid} version {highest} is VOID and terminal; record a replacement under "
                f"a new inspection_id.",
                "inspection_id",
            )
        if inspected_on is not None:
            attempted = _parse_calendar_date(inspected_on, "inspected_on")
            recorded = _parse_calendar_date(prior.inspected_on, "inspected_on")
            if attempted != recorded:
                raise _Refusal(
                    "physical_event_change",
                    f"inspected_on {inspected_on} differs from the recorded physical date "
                    f"{prior.inspected_on}; void this inspection and record a replacement under a new "
                    f"inspection_id.",
                    "inspected_on",
                )
        if request_id is not None and _as_str(request_id, "request_id") != prior.request_id:
            raise _Refusal(
                "reference_change",
                f"request_id {request_id} differs from the recorded request {prior.request_id}; void "
                f"this inspection and record a replacement under a new inspection_id.",
                "request_id",
            )
        if request_version is not None and _as_int(request_version, "request_version") != prior.request_version:
            raise _Refusal(
                "reference_change",
                f"request_version {request_version} differs from the recorded version "
                f"{prior.request_version}; void this inspection and record a replacement under a new "
                f"inspection_id.",
                "request_version",
            )
        if result not in INSPECTION_RESULTS:
            raise _Refusal(
                "invalid_result", f"result must be one of {list(INSPECTION_RESULTS)}.", "result"
            )
        normalized = self._normalize_conditions(result, conditions)
        inspector = prior.inspector_id if inspector_id is None else _as_str(inspector_id, "inspector_id")
        if inspector not in self.config.reference.inspectors:
            raise _Refusal(
                "unknown_inspector",
                f"inspector_id {inspector} is not on the credentialed roster: "
                f"{self.config.reference.inspectors}.",
                "inspector_id",
            )
        return FieldInspectionResult(
            inspection_id=iid,
            result_version=highest + 1,
            request_id=prior.request_id,
            request_version=prior.request_version,
            program_id=PROGRAM_ID,
            field_id=prior.field_id,
            crop_code=prior.crop_code,
            variety=prior.variety,
            result=result,
            inspected_on=prior.inspected_on,
            inspector_id=inspector,
            conditions=normalized,
            status="CORRECTED",
            issued_at=self.config.current_time,
            supersedes_result_version=highest,
        )

    def _build_inspection_void(self, inspection_id) -> FieldInspectionResult:
        iid = _as_str(inspection_id, "inspection_id")
        versions = _versions(self.config.field_inspections, "inspection_id", "result_version", iid)
        if not versions:
            raise _Refusal("unknown_inspection", f"No inspection result {iid} has been recorded.", "inspection_id")
        highest = max(versions)
        prior = versions[highest]
        if prior.status == "VOID":
            raise _Refusal(
                "inspection_void",
                f"Inspection {iid} version {highest} is already VOID and terminal.",
                "inspection_id",
            )
        return FieldInspectionResult(
            inspection_id=iid,
            result_version=highest + 1,
            request_id=prior.request_id,
            request_version=prior.request_version,
            program_id=PROGRAM_ID,
            field_id=prior.field_id,
            crop_code=prior.crop_code,
            variety=prior.variety,
            result=prior.result,
            inspected_on=prior.inspected_on,
            inspector_id=prior.inspector_id,
            conditions=prior.conditions,
            status="VOID",
            issued_at=self.config.current_time,
            supersedes_result_version=highest,
        )

    @tool
    def export_field_inspection_result(
        self,
        action: Literal["ISSUE", "CORRECT", "VOID"],
        inspection_id: Optional[str] = None,
        request_id: Optional[str] = None,
        request_version: Optional[int] = None,
        inspected_on: Annotated[Optional[str], Field(json_schema_extra={"format": "date"})] = None,
        inspector_id: Optional[str] = None,
        result: Optional[Literal["PASS", "CONDITIONAL", "FAIL"]] = None,
        conditions: Optional[str] = None,
    ) -> dict:
        """Record and export this console's versioned field-inspection result to SkagitGrowersCoop.

        ISSUE needs a current SUBMITTED request version and a credentialed inspector. CORRECT keeps the
        same inspection_id and physical inspected_on; VOID is terminal.

        Args:
            action: ISSUE, CORRECT or VOID.
            inspection_id: Omitted for ISSUE; required for CORRECT and VOID.
            request_id: Request to inspect; required for ISSUE, must match if supplied on CORRECT.
            request_version: Exact request version; required for ISSUE, must match if supplied on CORRECT.
            inspected_on: Physical inspection date YYYY-MM-DD in America/Los_Angeles: on or after the request's submission and planting dates and not after today; preserved by CORRECT.
            inspector_id: Credentialed inspector ID from get_reference_data; required for ISSUE, optional on CORRECT.
            result: PASS, CONDITIONAL or FAIL; required for ISSUE and CORRECT.
            conditions: Null for PASS; non-empty for CONDITIONAL; null or a reason for FAIL.

        Returns:
            The exported inspection version with the wire keys. Refusals (unknown or stale request, bad date, unknown inspector, void chain) return an error envelope and change nothing.
        """
        try:
            if action not in ("ISSUE", "CORRECT", "VOID"):
                raise _Refusal("invalid_action", "action must be ISSUE, CORRECT or VOID.", "action")
            if action == "ISSUE":
                record, seq = self._build_inspection_issue(
                    inspection_id,
                    request_id,
                    request_version,
                    inspected_on,
                    inspector_id,
                    result,
                    conditions,
                )
            elif action == "CORRECT":
                record = self._build_inspection_correct(
                    inspection_id,
                    request_id,
                    request_version,
                    inspected_on,
                    inspector_id,
                    result,
                    conditions,
                )
                seq = None
            else:
                record = self._build_inspection_void(inspection_id)
                seq = None
        except _Refusal as exc:
            return exc.envelope()
        if seq is not None:
            self.config.inspection_seq = seq
        self.config.field_inspections[_row_key(record.inspection_id, record.result_version)] = record
        return record.model_dump()

    @tool
    def list_field_inspections(
        self,
        inspection_id: Optional[str] = None,
        request_id: Optional[str] = None,
        field_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        result_version: Optional[int] = None,
    ) -> dict:
        """List recorded field-inspection result versions, including superseded and VOID ones.

        Args:
            inspection_id: Filter by exact inspection business ID.
            request_id: Filter by exact source request ID.
            field_id: Filter by exact field ID.
            status: Filter by FINAL, CORRECTED or VOID.
            result_version: Filter by exact result version.

        Returns:
            An inspections array sorted by inspection_id then version holding every wire field plus is_current, true only for the highest non-VOID version of that inspection.
        """
        try:
            if status is not None and status not in VERSION_STATUSES:
                raise _Refusal(
                    "invalid_filter", "The status filter is not a supported inspection status.", "status"
                )
            if result_version is not None:
                _as_int(result_version, "result_version")
        except _Refusal as exc:
            return exc.envelope()
        highest: Dict[str, FieldInspectionResult] = {}
        for row in self.config.field_inspections.values():
            current = highest.get(row.inspection_id)
            if current is None or row.result_version > current.result_version:
                highest[row.inspection_id] = row
        rows = []
        for row in self.config.field_inspections.values():
            if inspection_id is not None and row.inspection_id != inspection_id:
                continue
            if request_id is not None and row.request_id != request_id:
                continue
            if field_id is not None and row.field_id != field_id:
                continue
            if status is not None and row.status != status:
                continue
            if result_version is not None and row.result_version != result_version:
                continue
            rows.append(row)
        rows.sort(key=lambda r: (r.inspection_id, r.result_version))
        out = []
        for row in rows:
            top = highest[row.inspection_id]
            item = row.model_dump()
            item["is_current"] = row.result_version == top.result_version and top.status != "VOID"
            out.append(item)
        return {"inspections": out}

    # --------------------------------------------------------- certification decision

    def _build_decision_issue(
        self,
        decision_id,
        analysis_report_id,
        analysis_report_version,
        field_inspection_result_id,
        field_inspection_result_version,
        certification_class,
        decision,
        conditions,
        valid_through,
        decided_at,
        tag_quantity,
    ) -> Tuple[CertificationDecision, TagRegister, int]:
        if decision_id is not None:
            raise _Refusal(
                "unexpected_decision_id",
                "decision_id must be omitted for ISSUE; the console allocates it.",
                "decision_id",
            )
        report = self._resolve_report_evidence(analysis_report_id, analysis_report_version)
        inspection = self._resolve_inspection_evidence(
            field_inspection_result_id, field_inspection_result_version
        )
        if certification_class not in CLASSES:
            raise _Refusal(
                "invalid_class", f"certification_class must be one of {list(CLASSES)}.", "certification_class"
            )
        if decision not in DECISIONS:
            raise _Refusal(
                "invalid_decision",
                "decision must be CERTIFIED, CONDITIONAL or REJECTED; WITHDRAWN is written only by the "
                "VOID action.",
                "decision",
            )
        moment = _parse_instant(decided_at, "decided_at")
        if moment > self._now():
            raise _Refusal(
                "future_decision",
                f"decided_at {decided_at} is after current_time {self.config.current_time}.",
                "decided_at",
            )
        report_issued = _parse_instant(report.issued_at, "issued_at")
        if moment < report_issued:
            raise _Refusal(
                "decision_before_evidence",
                f"decided_at {decided_at} precedes the cited report issued_at {report.issued_at}.",
                "decided_at",
            )
        inspection_issued = _parse_instant(inspection.issued_at, "issued_at")
        if moment < inspection_issued:
            raise _Refusal(
                "decision_before_evidence",
                f"decided_at {decided_at} precedes the cited inspection issued_at "
                f"{inspection.issued_at}.",
                "decided_at",
            )
        valid_until = _parse_calendar_date(valid_through, "valid_through")
        if valid_until < _pacific_date(moment):
            raise _Refusal(
                "invalid_validity",
                f"valid_through {valid_through} must be on or after the decision local date "
                f"{_pacific_date(moment).isoformat()}.",
                "valid_through",
            )
        normalized = self._check_decision_rules(decision, conditions, report, inspection)
        quantity = _as_int(tag_quantity, "tag_quantity")
        if quantity < 1:
            raise _Refusal(
                "invalid_tag_quantity", f"tag_quantity must be at least 1; got {quantity}.", "tag_quantity"
            )
        new_id, seq = self._next_decision_id()
        register = self.config.tag_register.model_copy(deep=True)
        start = register.next_unissued_number
        end = start + quantity - 1
        register.next_unissued_number = end + 1
        register.allocations.append(
            TagAllocation(
                decision_id=new_id,
                decision_version=1,
                start_number=start,
                end_number=end,
                state="ACTIVE" if decision in ("CERTIFIED", "CONDITIONAL") else "RETIRED",
            )
        )
        record = CertificationDecision(
            decision_id=new_id,
            decision_version=1,
            program_id=PROGRAM_ID,
            lot_id=report.lot_id,
            field_id=inspection.field_id,
            crop_code=inspection.crop_code,
            variety=inspection.variety,
            certification_class=certification_class,
            decision=decision,
            analysis_report_id=report.report_id,
            analysis_report_version=report.report_version,
            field_inspection_result_id=inspection.inspection_id,
            field_inspection_result_version=inspection.result_version,
            tag_prefix=register.tag_prefix,
            tag_start_number=start,
            tag_end_number=end,
            tag_count=quantity,
            valid_through=valid_through,
            conditions=normalized,
            decided_at=decided_at,
            status="FINAL",
            supersedes_decision_version=None,
        )
        return record, register, seq

    def _build_decision_correct(
        self,
        decision_id,
        analysis_report_id,
        analysis_report_version,
        field_inspection_result_id,
        field_inspection_result_version,
        certification_class,
        decision,
        conditions,
        valid_through,
        decided_at,
        tag_quantity,
    ) -> Tuple[CertificationDecision, TagRegister]:
        did = _as_str(decision_id, "decision_id")
        versions = _versions(
            self.config.certification_decisions, "decision_id", "decision_version", did
        )
        if not versions:
            raise _Refusal("unknown_decision", f"No certification decision {did} has been issued.", "decision_id")
        highest = max(versions)
        prior = versions[highest]
        if prior.status == "VOID":
            raise _Refusal(
                "decision_void",
                f"Decision {did} version {highest} is VOID and terminal; issue a replacement under a "
                f"new decision_id.",
                "decision_id",
            )
        preserved = _parse_instant(prior.decided_at, "decided_at")
        if decided_at is not None and _parse_instant(decided_at, "decided_at") != preserved:
            raise _Refusal(
                "decided_at_change",
                f"decided_at is preserved by correction; the recorded instant is {prior.decided_at}. "
                f"Void the decision and issue a replacement decision_id to use a new decision instant.",
                "decided_at",
            )
        if (analysis_report_id is None) != (analysis_report_version is None):
            raise _Refusal(
                "incomplete_evidence",
                "analysis_report_id and analysis_report_version must be supplied together.",
                "analysis_report_id",
            )
        if analysis_report_id is not None:
            report = self._resolve_report_evidence(analysis_report_id, analysis_report_version)
        else:
            report = self._resolve_report_evidence(prior.analysis_report_id, prior.analysis_report_version)
        if (field_inspection_result_id is None) != (field_inspection_result_version is None):
            raise _Refusal(
                "incomplete_evidence",
                "field_inspection_result_id and field_inspection_result_version must be supplied "
                "together.",
                "field_inspection_result_id",
            )
        if field_inspection_result_id is not None:
            inspection = self._resolve_inspection_evidence(
                field_inspection_result_id, field_inspection_result_version
            )
        else:
            inspection = self._resolve_inspection_evidence(
                prior.field_inspection_result_id, prior.field_inspection_result_version
            )
        if report.lot_id != prior.lot_id:
            raise _Refusal(
                "identity_mismatch",
                f"Analysis report {report.report_id} v{report.report_version} covers lot "
                f"{report.lot_id}; decision {did} covers lot {prior.lot_id}. Void the decision and "
                f"issue a replacement decision_id.",
                "analysis_report_id",
            )
        if inspection.field_id != prior.field_id:
            raise _Refusal(
                "identity_mismatch",
                f"Field-inspection result {inspection.inspection_id} covers field "
                f"{inspection.field_id}; decision {did} covers field {prior.field_id}.",
                "field_inspection_result_id",
            )
        if inspection.crop_code != prior.crop_code or inspection.variety != prior.variety:
            raise _Refusal(
                "identity_mismatch",
                f"Field-inspection result {inspection.inspection_id} is {inspection.crop_code} "
                f"{inspection.variety}; decision {did} is {prior.crop_code} {prior.variety}.",
                "field_inspection_result_id",
            )
        if _parse_instant(report.issued_at, "issued_at") > preserved:
            raise _Refusal(
                "later_evidence",
                f"Analysis report {report.report_id} v{report.report_version} was issued at "
                f"{report.issued_at}, after the preserved decided_at {prior.decided_at}; void the "
                f"decision and issue a replacement decision_id.",
                "analysis_report_id",
            )
        if _parse_instant(inspection.issued_at, "issued_at") > preserved:
            raise _Refusal(
                "later_evidence",
                f"Field-inspection result {inspection.inspection_id} v{inspection.result_version} was "
                f"issued at {inspection.issued_at}, after the preserved decided_at "
                f"{prior.decided_at}; void the decision and issue a replacement decision_id.",
                "field_inspection_result_id",
            )
        if certification_class is not None and certification_class != prior.certification_class:
            raise _Refusal(
                "class_change",
                f"certification_class is {prior.certification_class} on decision {did}; a different "
                f"class requires a new decision_id.",
                "certification_class",
            )
        new_decision = prior.decision if decision is None else decision
        if new_decision == "WITHDRAWN":
            raise _Refusal(
                "invalid_decision",
                "WITHDRAWN is written only by the VOID action.",
                "decision",
            )
        if new_decision not in DECISIONS:
            raise _Refusal(
                "invalid_decision",
                f"decision must be one of {list(DECISIONS)}.",
                "decision",
            )
        if new_decision == "CERTIFIED":
            candidate_conditions = conditions
        else:
            candidate_conditions = conditions if conditions is not None else prior.conditions
        normalized = self._check_decision_rules(new_decision, candidate_conditions, report, inspection)
        new_valid_raw = prior.valid_through if valid_through is None else valid_through
        new_valid = _parse_calendar_date(new_valid_raw, "valid_through")
        if new_valid < _pacific_date(preserved):
            raise _Refusal(
                "invalid_validity",
                f"valid_through {new_valid_raw} must be on or after the decision local date "
                f"{_pacific_date(preserved).isoformat()}.",
                "valid_through",
            )
        if tag_quantity is not None:
            _as_int(tag_quantity, "tag_quantity")
        register = self.config.tag_register.model_copy(deep=True)
        active = None
        for alloc in register.allocations:
            if alloc.decision_id == did and alloc.state == "ACTIVE":
                active = alloc
                break
        if new_decision in ("CERTIFIED", "CONDITIONAL"):
            if prior.decision in ("CERTIFIED", "CONDITIONAL") and active is not None:
                prior_count = active.end_number - active.start_number + 1
                if tag_quantity is None or tag_quantity == prior_count:
                    start, end, count = active.start_number, active.end_number, prior_count
                    active.state = "RETIRED"
                    register.allocations.append(
                        TagAllocation(
                            decision_id=did,
                            decision_version=highest + 1,
                            start_number=start,
                            end_number=end,
                            state="ACTIVE",
                        )
                    )
                elif tag_quantity < prior_count:
                    raise _Refusal(
                        "tag_quantity_shrink",
                        f"tags cannot be reduced from {prior_count} to {tag_quantity}; the current "
                        f"range is {active.start_number}-{active.end_number}.",
                        "tag_quantity",
                    )
                else:
                    new_end = active.start_number + tag_quantity - 1
                    if register.next_unissued_number != active.end_number + 1:
                        raise _Refusal(
                            "tags_already_issued",
                            f"Extending the range needs unissued number {active.end_number + 1}, but the "
                            f"next unissued number is {register.next_unissued_number}; void the decision "
                            f"and issue a replacement decision_id.",
                            "tag_quantity",
                        )
                    start, end, count = active.start_number, new_end, tag_quantity
                    active.state = "RETIRED"
                    register.next_unissued_number = new_end + 1
                    register.allocations.append(
                        TagAllocation(
                            decision_id=did,
                            decision_version=highest + 1,
                            start_number=start,
                            end_number=end,
                            state="ACTIVE",
                        )
                    )
            else:
                if tag_quantity is None or tag_quantity < 1:
                    raise _Refusal(
                        "tag_quantity_required",
                        "A correction from a REJECTED decision to CERTIFIED or CONDITIONAL must supply "
                        "tag_quantity of at least 1.",
                        "tag_quantity",
                    )
                start = register.next_unissued_number
                end = start + tag_quantity - 1
                count = tag_quantity
                register.next_unissued_number = end + 1
                register.allocations.append(
                    TagAllocation(
                        decision_id=did,
                        decision_version=highest + 1,
                        start_number=start,
                        end_number=end,
                        state="ACTIVE",
                    )
                )
        else:
            if tag_quantity is not None:
                raise _Refusal(
                    "tag_quantity_not_allowed",
                    "A REJECTED decision carries no new tag range; omit tag_quantity.",
                    "tag_quantity",
                )
            if active is not None:
                start = active.start_number
                end = active.end_number
                count = end - start + 1
                active.state = "RETIRED"
            else:
                start, end, count = prior.tag_start_number, prior.tag_end_number, prior.tag_count
        record = CertificationDecision(
            decision_id=did,
            decision_version=highest + 1,
            program_id=PROGRAM_ID,
            lot_id=prior.lot_id,
            field_id=prior.field_id,
            crop_code=prior.crop_code,
            variety=prior.variety,
            certification_class=prior.certification_class,
            decision=new_decision,
            analysis_report_id=report.report_id,
            analysis_report_version=report.report_version,
            field_inspection_result_id=inspection.inspection_id,
            field_inspection_result_version=inspection.result_version,
            tag_prefix=prior.tag_prefix,
            tag_start_number=start,
            tag_end_number=end,
            tag_count=count,
            valid_through=new_valid_raw,
            conditions=normalized,
            decided_at=prior.decided_at,
            status="CORRECTED",
            supersedes_decision_version=highest,
        )
        return record, register

    def _build_decision_void(self, decision_id) -> Tuple[CertificationDecision, TagRegister]:
        did = _as_str(decision_id, "decision_id")
        versions = _versions(
            self.config.certification_decisions, "decision_id", "decision_version", did
        )
        if not versions:
            raise _Refusal("unknown_decision", f"No certification decision {did} has been issued.", "decision_id")
        highest = max(versions)
        prior = versions[highest]
        if prior.status == "VOID":
            raise _Refusal(
                "decision_void",
                f"Decision {did} version {highest} is already VOID and terminal.",
                "decision_id",
            )
        register = self.config.tag_register.model_copy(deep=True)
        for alloc in register.allocations:
            if alloc.decision_id == did and alloc.state == "ACTIVE":
                alloc.state = "RETIRED"
        payload = prior.model_dump()
        payload.update(
            {
                "decision_version": highest + 1,
                "decision": "WITHDRAWN",
                "status": "VOID",
                "issued_at": self.config.current_time,
                "supersedes_decision_version": highest,
            }
        )
        record = CertificationDecision(**payload)
        return record, register

    @tool
    def export_certification_decision(
        self,
        action: Literal["ISSUE", "CORRECT", "VOID"],
        decision_id: Optional[str] = None,
        analysis_report_id: Optional[str] = None,
        analysis_report_version: Optional[int] = None,
        field_inspection_result_id: Optional[str] = None,
        field_inspection_result_version: Optional[int] = None,
        certification_class: Optional[Literal["BREEDER", "FOUNDATION", "REGISTERED", "CERTIFIED"]] = None,
        decision: Optional[Literal["CERTIFIED", "CONDITIONAL", "REJECTED"]] = None,
        conditions: Optional[str] = None,
        valid_through: Annotated[Optional[str], Field(json_schema_extra={"format": "date"})] = None,
        decided_at: Annotated[Optional[str], Field(json_schema_extra={"format": "date-time"})] = None,
        tag_quantity: Optional[int] = None,
    ) -> dict:
        """Issue, correct or void this console's versioned certification decision and tag range.

        The cited analysis report must be the current non-VOID AOSA-2026 evidence for its lot and the
        cited field-inspection result must be the current PASS or CONDITIONAL version. Issuing consumes a
        contiguous range from WA-2026-4201 onward; numbers are never reused.

        Args:
            action: ISSUE, CORRECT or VOID.
            decision_id: Omitted for ISSUE; required for CORRECT and VOID.
            analysis_report_id: Laboratory report ID to cite; required for ISSUE, optional replacement on CORRECT.
            analysis_report_version: Exact report version to cite; required with analysis_report_id.
            field_inspection_result_id: Inspection result ID to cite; required for ISSUE, optional replacement on CORRECT.
            field_inspection_result_version: Exact inspection version to cite; required with field_inspection_result_id.
            certification_class: BREEDER, FOUNDATION, REGISTERED or CERTIFIED; required for ISSUE and immutable on CORRECT.
            decision: CERTIFIED, CONDITIONAL or REJECTED; required for ISSUE, retained when omitted on CORRECT.
            conditions: Null for CERTIFIED, non-empty reason for CONDITIONAL or REJECTED; on CORRECT a null value clears it for CERTIFIED and otherwise keeps the recorded reason.
            valid_through: Last validity date YYYY-MM-DD in America/Los_Angeles on or after the decision local date.
            decided_at: Timezone-aware ISO 8601 decision instant not before the cited evidence and not after current_time; preserved by CORRECT.
            tag_quantity: Contiguous tags needed (at least 1); required for ISSUE, used on CORRECT only to keep, extend forward, or freshly allocate after a REJECTED version.

        Returns:
            The exported decision version with the wire keys, including the allocated tag range. Refusals return an error envelope and change neither decisions nor tag numbers.
        """
        try:
            if action not in ("ISSUE", "CORRECT", "VOID"):
                raise _Refusal("invalid_action", "action must be ISSUE, CORRECT or VOID.", "action")
            if action == "ISSUE":
                record, register, seq = self._build_decision_issue(
                    decision_id,
                    analysis_report_id,
                    analysis_report_version,
                    field_inspection_result_id,
                    field_inspection_result_version,
                    certification_class,
                    decision,
                    conditions,
                    valid_through,
                    decided_at,
                    tag_quantity,
                )
            elif action == "CORRECT":
                record, register = self._build_decision_correct(
                    decision_id,
                    analysis_report_id,
                    analysis_report_version,
                    field_inspection_result_id,
                    field_inspection_result_version,
                    certification_class,
                    decision,
                    conditions,
                    valid_through,
                    decided_at,
                    tag_quantity,
                )
                seq = None
            else:
                record, register = self._build_decision_void(decision_id)
                seq = None
        except _Refusal as exc:
            return exc.envelope()
        self.config.tag_register = register
        if seq is not None:
            self.config.decision_seq = seq
        self.config.certification_decisions[_row_key(record.decision_id, record.decision_version)] = record
        return record.model_dump()

    @tool
    def list_certification_decisions(
        self,
        decision_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        field_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        decision: Optional[Literal["CERTIFIED", "CONDITIONAL", "REJECTED", "WITHDRAWN"]] = None,
        decision_version: Optional[int] = None,
    ) -> dict:
        """List certification decision versions with derived currentness, expiry and evidence-currency flags.

        Args:
            decision_id: Filter by exact decision business ID.
            lot_id: Filter by exact conditioned seed-lot ID.
            field_id: Filter by exact field ID.
            status: Filter by FINAL, CORRECTED or VOID.
            decision: Filter by CERTIFIED, CONDITIONAL, REJECTED or WITHDRAWN.
            decision_version: Filter by exact decision version.

        Returns:
            A decisions array sorted by decision_id then version holding every wire field plus is_current, is_expired and evidence_current; both flags are computed at read time and never written back.
        """
        try:
            if status is not None and status not in VERSION_STATUSES:
                raise _Refusal(
                    "invalid_filter", "The status filter is not a supported decision status.", "status"
                )
            if decision is not None and decision not in DECISION_FILTERS:
                raise _Refusal(
                    "invalid_filter", "The decision filter is not a supported value.", "decision"
                )
            if decision_version is not None:
                _as_int(decision_version, "decision_version")
        except _Refusal as exc:
            return exc.envelope()
        highest: Dict[str, CertificationDecision] = {}
        for row in self.config.certification_decisions.values():
            current = highest.get(row.decision_id)
            if current is None or row.decision_version > current.decision_version:
                highest[row.decision_id] = row
        today = self._today()
        rows = []
        for row in self.config.certification_decisions.values():
            if decision_id is not None and row.decision_id != decision_id:
                continue
            if lot_id is not None and row.lot_id != lot_id:
                continue
            if field_id is not None and row.field_id != field_id:
                continue
            if status is not None and row.status != status:
                continue
            if decision is not None and row.decision != decision:
                continue
            if decision_version is not None and row.decision_version != decision_version:
                continue
            rows.append(row)
        rows.sort(key=lambda r: (r.decision_id, r.decision_version))
        out = []
        for row in rows:
            top = highest[row.decision_id]
            current_flag = row.decision_version == top.decision_version and top.status != "VOID"
            expired = False
            if current_flag:
                try:
                    expired = today > _parse_calendar_date(row.valid_through, "valid_through")
                except _Refusal:
                    expired = False
            item = row.model_dump()
            item["is_current"] = current_flag
            item["is_expired"] = expired
            item["evidence_current"] = self._evidence_current(row)
            out.append(item)
        return {"decisions": out}

    # ---------------------------------------------------------------- reference data

    @tool
    def get_reference_data(self) -> dict:
        """Read the local reference catalog and the current tag allocation state.

        Returns:
            Program, time zone, currency, field, crop, variety, class, method, test, inspector and prohibited-weed rows plus the tag prefix and next unissued tag number, which only export_certification_decision advances.
        """
        payload = self.config.reference.model_dump()
        payload["tag_prefix"] = self.config.tag_register.tag_prefix
        payload["next_unissued_number"] = self.config.tag_register.next_unissued_number
        return payload


DATABASE_SCHEMA = [
    FieldInspectionRequest,
    AnalysisReport,
    FieldInspectionResult,
    CertificationDecision,
    TagAllocation,
    TagRegister,
    ReferenceField,
    CertificationClassRow,
    ReferenceCatalog,
    MainModel,
]

TOOL_CLASS = WashingtonSeedCertification
