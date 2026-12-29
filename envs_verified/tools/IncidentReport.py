"""IncidentReport member of the LogSliceOps reliability desk.

The incident scribe's register for Fernway Commerce incident INC-4417: drafts the
postmortem, imports bounded log excerpts, coverage verdicts and independently
recomputed metrics packets, validates the evidence and publishes immutable report
revisions that alert tickets can cite.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# constants and shared fixtures
# ---------------------------------------------------------------------------

OPENING_TIME = "2026-07-20T14:00:00+00:00"
CASE_WINDOW_START = "2026-07-20T11:00:00Z"
CASE_WINDOW_END = "2026-07-20T13:00:00Z"

CURRENT_LOG_FILE = "checkout-api-2026-07-20.log"
CURRENT_LOG_REVISION = "r7"
CURRENT_LOG_LINES = 1248
CURRENT_CSV_FILE = "checkout-api-buckets-2026-07-20.csv"
CURRENT_CSV_REVISION = "r3"
CURRENT_CSV_ROWS = 1440
STALE_CSV_FILE = "checkout-api-buckets-2026-07-20.r2.csv"
STALE_CSV_REVISION = "r2"
STALE_CSV_ROWS = 1321
DATASET_LOG = "checkout-api-log"
DATASET_BUCKETS = "checkout-api-buckets"
METRIC_DEFINITION_ID = "checkout_5xx_ratio"
METRIC_DEFINITION_REVISION = "1"

Level = Literal["INFO", "WARN", "ERROR"]
Route = Literal["card-payment", "wallet-payment", "three-ds-callback", "checkout-session"]
Severity = Literal["P1", "P2", "P3"]
BlockerCode = Literal[
    "excerpt_missing",
    "excerpt_incomplete",
    "coverage_verdict_missing",
    "event_citation_out_of_scope",
    "absence_unconfirmed",
    "narrative_incomplete",
    "metrics_missing",
    "metrics_incomplete",
    "metrics_not_recomputed",
    "evidence_revision_stale",
]
CheckCode = Literal[
    "revision_current",
    "continuous_range",
    "window_covered",
    "aggregate_grid_complete",
]

CHECK_ORDER = [
    "excerpt_attached",
    "excerpt_continuous",
    "coverage_verdict_complete",
    "citations_in_scope",
    "absence_claims_clear",
    "narrative_complete",
    "metrics_attached",
    "metrics_grid_complete",
    "metrics_recomputed",
    "reconciliation_match",
    "revisions_current",
]

LinePayload = Dict[str, Union[str, int, float, bool, None, Dict[str, Union[str, int, float]]]]
WindowPayload = Dict[str, Union[str, int, float]]
CheckPayload = Dict[str, Union[str, bool]]
CitationPayload = Dict[str, Union[str, int]]
CoveragePayload = Dict[str, Union[int, bool]]
ReconciliationPayload = Dict[str, str]
ZeroMatchPayload = Dict[str, str]

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """Controlled refusal carrying the native error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> Dict[str, Dict[str, str]]:
        body: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        return {"error": body}


def _parse_utc_z(text: str) -> Optional[datetime]:
    """Parse an exact RFC3339 UTC timestamp in ``....Z`` form."""
    if not isinstance(text, str):
        return None
    value = text.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _parse_instant(text: str) -> datetime:
    """Parse any ISO-8601 instant, defaulting to the opening clock."""
    fallback = datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
    if not isinstance(text, str):
        return fallback
    value = text.strip()
    try:
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return fallback
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _id_num(record_id: str) -> int:
    match = re.search(r"(\d+)$", str(record_id))
    return int(match.group(1)) if match else 0


def _ratio4(numerator: int, denominator: int) -> Decimal:
    return (Decimal(int(numerator)) / Decimal(int(denominator))).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )


def _window_minutes(start: datetime, end: datetime) -> Optional[int]:
    """Whole minutes spanned by an inclusive (or exclusive) whole-minute window."""
    if start.second != 0 or start.microsecond != 0:
        return None
    if end <= start:
        return None
    span = int((end - start).total_seconds())
    if span % 60 == 59:
        span += 1
    if span <= 0 or span % 60 != 0:
        return None
    return span // 60


def _default_sources() -> Dict[str, "SourceFileReference"]:
    return {
        CURRENT_LOG_FILE: SourceFileReference(
            file_id=CURRENT_LOG_FILE,
            dataset=DATASET_LOG,
            kind="log",
            revision=CURRENT_LOG_REVISION,
            size=CURRENT_LOG_LINES,
            size_unit="lines",
            is_current=True,
        ),
        CURRENT_CSV_FILE: SourceFileReference(
            file_id=CURRENT_CSV_FILE,
            dataset=DATASET_BUCKETS,
            kind="csv",
            revision=CURRENT_CSV_REVISION,
            size=CURRENT_CSV_ROWS,
            size_unit="rows",
            is_current=True,
        ),
        STALE_CSV_FILE: SourceFileReference(
            file_id=STALE_CSV_FILE,
            dataset=DATASET_BUCKETS,
            kind="csv",
            revision=STALE_CSV_REVISION,
            size=STALE_CSV_ROWS,
            size_unit="rows",
            is_current=False,
        ),
    }


def _default_definitions() -> Dict[str, "MetricDefinition"]:
    return {
        METRIC_DEFINITION_ID: MetricDefinition(
            definition_id=METRIC_DEFINITION_ID,
            revision=METRIC_DEFINITION_REVISION,
            numerator_field="sum(errors_5xx)",
            denominator_field="sum(requests)",
            unit="fraction",
            rounding_dp=4,
            window_alignment="whole-minute",
        )
    }


def _blank(value: Optional[str]) -> bool:
    return value is None or not str(value).strip()


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class SourceFileReference(BaseModel):
    file_id: str
    dataset: Literal["checkout-api-log", "checkout-api-buckets"]
    kind: Literal["log", "csv"]
    revision: str
    size: int = Field(ge=0)
    size_unit: Literal["lines", "rows"]
    is_current: bool


class MetricDefinition(BaseModel):
    definition_id: str
    revision: str
    numerator_field: str
    denominator_field: str
    unit: Literal["fraction"]
    rounding_dp: int = Field(ge=0, le=10)
    window_alignment: Literal["whole-minute"]


class Report(BaseModel):
    report_id: str
    ticket_id: str
    service: str
    region: str
    affected_route: Route
    severity: Severity
    case_window_start_utc: str
    case_window_end_utc: str
    title: str
    summary: str
    cause_statement: Optional[str] = None
    cited_zero_match_literals: List[str] = Field(default_factory=list)
    narrative_revision: int = Field(default=1, ge=1)
    status: Literal["draft", "published"] = "draft"
    current_validation_id: Optional[str] = None
    created_at_utc: str
    updated_at_utc: str


class ExcerptLine(BaseModel):
    line_no: int = Field(ge=1)
    ts_utc: str
    level: Level
    svc: str
    route: Optional[str] = None
    pod: Optional[str] = None
    msg: str
    fields: Dict[str, Union[str, int, float]] = Field(default_factory=dict)


class ExcerptAttachment(BaseModel):
    attachment_id: str
    report_id: str
    source_member: Literal["IncidentFiles"] = "IncidentFiles"
    query_revision: str
    file_id: str
    dataset: Literal["checkout-api-log", "checkout-api-buckets"] = DATASET_LOG
    file_revision: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    expected_lines: int = Field(ge=1)
    lines: List[ExcerptLine] = Field(default_factory=list)
    lines_stored: int = Field(default=0, ge=0)
    complete: bool = False
    matches_returned: int = Field(default=0, ge=0)
    lines_truncated: bool = False
    truncated: bool = False
    next_offset: Optional[int] = None
    revision_current: bool = True
    revision_checked_at_utc: str
    received_at_utc: str
    superseded: bool = False


class CoverageCheck(BaseModel):
    code: CheckCode
    passed: bool


class ZeroMatchRun(BaseModel):
    literal: str
    run_ref: str
    status: Literal["empty_unconfirmed"] = "empty_unconfirmed"


class CoverageVerdict(BaseModel):
    attachment_id: str
    report_id: str
    excerpt_attachment_id: str
    query_revision: str
    file_revision: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    verdict: Literal["complete", "incomplete"]
    checks: List[CoverageCheck] = Field(default_factory=list)
    empty_unconfirmed_runs: List[ZeroMatchRun] = Field(default_factory=list)
    checked_at_utc: str
    received_at_utc: str
    superseded: bool = False


class MetricsWindow(BaseModel):
    window_label: Literal["baseline", "incident", "control"]
    route: Route
    window_start_utc: str
    window_end_utc: str
    numerator: int = Field(ge=0)
    denominator: int = Field(gt=0)
    ratio: float
    series_count: int = Field(ge=1, le=12)
    rows_expected: int = Field(ge=0)
    rows_present: int = Field(ge=0)
    missing_minutes: int = Field(ge=0)
    duplicate_keys: int = Field(ge=0)


class MetricsCoverage(BaseModel):
    rows_imported: int = Field(ge=0)
    rows_expected: int = Field(ge=0)
    truncated: bool


class Reconciliation(BaseModel):
    aggregate_packet_query_id: str
    result: Literal["match", "mismatch"]


class MetricsAttachment(BaseModel):
    attachment_id: str
    report_id: str
    source_member: Literal["IncidentMetrics"] = "IncidentMetrics"
    definition_id: str
    definition_revision: str
    file_id: str
    dataset: Literal["checkout-api-log", "checkout-api-buckets"] = DATASET_BUCKETS
    file_revision: str
    windows_expected: int = Field(ge=1)
    windows: List[MetricsWindow] = Field(default_factory=list)
    windows_stored: int = Field(default=0, ge=0)
    complete: bool = False
    windows_truncated: bool = False
    next_offset: Optional[int] = None
    coverage: MetricsCoverage
    recomputed_from_imported_rows: bool
    reconciliation: Reconciliation
    revision_current: bool = True
    revision_checked_at_utc: str
    received_at_utc: str
    superseded: bool = False


class ReportCitation(BaseModel):
    citation_id: str
    report_id: str
    attachment_id: str
    line_no: int = Field(ge=1)
    role: Literal["causal_change", "decisive_error", "follow_on"]
    resolved_file_revision: Optional[str] = None
    resolved_ts_utc: Optional[str] = None
    resolved_level: Optional[Level] = None
    resolved_svc: Optional[str] = None
    resolved_route: Optional[str] = None
    resolved_pod: Optional[str] = None
    resolved_message_excerpt: Optional[str] = None


class Blocker(BaseModel):
    blocker_id: str
    validation_id: str
    code: BlockerCode
    ref: str
    detail: str
    raised_at_utc: str


class ValidationRecord(BaseModel):
    validation_id: str
    report_id: str
    evidence_fingerprint: str
    narrative_revision: int = Field(ge=1)
    attachment_ids: List[str] = Field(default_factory=list)
    outcome: Literal["ok", "blocked"]
    checks_passed: List[str] = Field(default_factory=list)
    blocker_count: int = Field(ge=0)
    checked_at_utc: str
    is_current: bool = True


class PublishedCitedEvent(BaseModel):
    citation_id: str
    line_no: int = Field(ge=1)
    role: Literal["causal_change", "decisive_error", "follow_on"]
    file_revision: str
    ts_utc: str
    level: Level
    svc: str
    route: Optional[str] = None
    pod: Optional[str] = None
    message_excerpt: str


class NarrativeSnapshot(BaseModel):
    title: str
    summary: str
    cause_statement: str


class ExcerptCitation(BaseModel):
    attachment_id: str
    query_revision: str
    file_id: str
    file_revision: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    truncated: bool
    coverage_verdict: Literal["complete", "incomplete"]


class MetricsCitation(BaseModel):
    attachment_id: str
    definition_id: str
    definition_revision: str
    file_id: str
    file_revision: str
    unit: Literal["fraction"]
    rounding: str
    windows: List[MetricsWindow] = Field(default_factory=list)
    incident_ratio: float
    baseline_ratio: float
    control_ratio: Optional[float] = None
    reconciliation_result: Literal["match", "mismatch"]


class PublicationRevision(BaseModel):
    revision_id: str
    report_id: str
    sequence: int = Field(ge=1)
    published_at_utc: str
    status: Literal["published", "superseded"] = "published"
    supersedes: Optional[str] = None
    superseded_by: Optional[str] = None
    validation_id: str
    evidence_fingerprint: str
    narrative: NarrativeSnapshot
    cited_events: List[PublishedCitedEvent] = Field(default_factory=list)
    excerpt_citation: ExcerptCitation
    metrics_citation: MetricsCitation
    open_questions: List[str] = Field(default_factory=list)


class IncidentReportState(BaseModel):
    current_time: str = OPENING_TIME
    reports: Dict[str, Report] = Field(default_factory=dict)
    citations: Dict[str, ReportCitation] = Field(default_factory=dict)
    excerpts: Dict[str, ExcerptAttachment] = Field(default_factory=dict)
    coverage_verdicts: Dict[str, CoverageVerdict] = Field(default_factory=dict)
    metrics_attachments: Dict[str, MetricsAttachment] = Field(default_factory=dict)
    validations: Dict[str, ValidationRecord] = Field(default_factory=dict)
    blockers: Dict[str, Blocker] = Field(default_factory=dict)
    publications: Dict[str, PublicationRevision] = Field(default_factory=dict)
    source_files: Dict[str, SourceFileReference] = Field(default_factory=_default_sources)
    metric_definitions: Dict[str, MetricDefinition] = Field(default_factory=_default_definitions)
    citation_seq: int = Field(default=0, ge=0)
    excerpt_seq: int = Field(default=0, ge=0)
    verdict_seq: int = Field(default=0, ge=0)
    metrics_seq: int = Field(default=0, ge=0)
    validation_seq: int = Field(default=0, ge=0)
    blocker_seq: int = Field(default=0, ge=0)
    revision_seq: int = Field(default=0, ge=0)


DATABASE_SCHEMA = [
    SourceFileReference,
    MetricDefinition,
    Report,
    ExcerptLine,
    ExcerptAttachment,
    CoverageCheck,
    ZeroMatchRun,
    CoverageVerdict,
    MetricsWindow,
    MetricsCoverage,
    Reconciliation,
    MetricsAttachment,
    ReportCitation,
    Blocker,
    ValidationRecord,
    PublishedCitedEvent,
    NarrativeSnapshot,
    ExcerptCitation,
    MetricsCitation,
    PublicationRevision,
    IncidentReportState,
]

AUTHORING_POLICY = {
    "seed": [
        "/reports",
        "/citations",
        "/excerpts",
        "/coverage_verdicts",
        "/metrics_attachments",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/reports/*/report_id",
        "/reports/*/created_at_utc",
        "/publications/*/revision_id",
        "/publications/*/sequence",
        "/publications/*/published_at_utc",
        "/publications/*/evidence_fingerprint",
        "/validations/*/validation_id",
        "/validations/*/checked_at_utc",
        "/blockers/*/blocker_id",
    ],
    "collections": {
        "/reports": {"key": "report_id"},
        "/citations": {"key": "citation_id", "counter": "/citation_seq", "counter_prefix": "CIT-"},
        "/excerpts": {"key": "attachment_id", "counter": "/excerpt_seq", "counter_prefix": "EXC-"},
        "/coverage_verdicts": {
            "key": "attachment_id",
            "counter": "/verdict_seq",
            "counter_prefix": "VER-",
        },
        "/metrics_attachments": {
            "key": "attachment_id",
            "counter": "/metrics_seq",
            "counter_prefix": "MET-",
        },
        "/publications": {
            "key": "revision_id",
            "counter": "/revision_seq",
            "counter_pattern": r"-r(\d+)$",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes (no tool access for authors)."""
    reports = after.get("reports") or {}
    for report_id, report in reports.items():
        if report.get("report_id") != report_id:
            raise ValueError(
                f"reports/{report_id}.report_id is {report.get('report_id')!r}; accepted values are the collection key {report_id!r}."
            )
        if report.get("status") not in ("draft", "published"):
            raise ValueError(
                f"reports/{report_id}.status is {report.get('status')!r}; accepted values are 'draft' and 'published'."
            )
        start = _parse_utc_z(report.get("case_window_start_utc") or "")
        end = _parse_utc_z(report.get("case_window_end_utc") or "")
        if start is None or end is None or start >= end:
            raise ValueError(
                f"reports/{report_id}.case_window_start_utc must be an RFC3339 Z timestamp before case_window_end_utc; got {report.get('case_window_start_utc')!r}..{report.get('case_window_end_utc')!r}."
            )
    citations = after.get("citations") or {}
    excerpts = after.get("excerpts") or {}
    for citation_id, citation in citations.items():
        if citation.get("report_id") not in reports:
            raise ValueError(
                f"citations/{citation_id}.report_id is {citation.get('report_id')!r}; accepted values are an existing report id such as {sorted(reports)[0] if reports else 'INC-4417'!r}."
            )
        if citation.get("attachment_id") not in excerpts:
            raise ValueError(
                f"citations/{citation_id}.attachment_id is {citation.get('attachment_id')!r}; accepted values are a stored excerpt id such as {sorted(excerpts)[0] if excerpts else 'EXC-1'!r}."
            )
    for attachment_id, attachment in excerpts.items():
        lines = attachment.get("lines") or []
        start = attachment.get("line_start")
        end = attachment.get("line_end")
        if not isinstance(start, int) or not isinstance(end, int) or start > end:
            raise ValueError(
                f"excerpts/{attachment_id}: line_start {start!r} must be <= line_end {end!r}."
            )
        if end - start + 1 != attachment.get("expected_lines"):
            raise ValueError(
                f"excerpts/{attachment_id}.expected_lines is {attachment.get('expected_lines')!r}; accepted value is line_end - line_start + 1 = {end - start + 1}."
            )
        if attachment.get("lines_stored") != len(lines):
            raise ValueError(
                f"excerpts/{attachment_id}.lines_stored is {attachment.get('lines_stored')!r}; accepted value is the stored line count {len(lines)}."
            )
        numbers = [line.get("line_no") for line in lines]
        if numbers != list(range(start, start + len(numbers))):
            raise ValueError(
                f"excerpts/{attachment_id}.lines[].line_no must be consecutive from {start}; got {numbers[:3]}..."
            )
    for verdict_id, verdict in (after.get("coverage_verdicts") or {}).items():
        if verdict.get("excerpt_attachment_id") not in excerpts:
            raise ValueError(
                f"coverage_verdicts/{verdict_id}.excerpt_attachment_id is {verdict.get('excerpt_attachment_id')!r}; accepted values are a stored excerpt id."
            )
    for attachment_id, metrics in (after.get("metrics_attachments") or {}).items():
        windows = metrics.get("windows") or []
        if metrics.get("windows_stored") != len(windows):
            raise ValueError(
                f"metrics_attachments/{attachment_id}.windows_stored is {metrics.get('windows_stored')!r}; accepted value is the stored window count {len(windows)}."
            )
        for index, window in enumerate(windows):
            numerator = window.get("numerator")
            denominator = window.get("denominator")
            if not isinstance(denominator, int) or denominator <= 0:
                raise ValueError(
                    f"metrics_attachments/{attachment_id}.windows[{index}].denominator is {denominator!r}; accepted values are integers > 0."
                )
            if not isinstance(numerator, int) or numerator < 0 or numerator > denominator:
                raise ValueError(
                    f"metrics_attachments/{attachment_id}.windows[{index}].numerator is {numerator!r}; accepted values are integers 0..denominator ({denominator})."
                )
    current_by_report: Dict[str, int] = {}
    for validation_id, validation in (after.get("validations") or {}).items():
        if validation.get("report_id") not in reports:
            raise ValueError(
                f"validations/{validation_id}.report_id is {validation.get('report_id')!r}; accepted values are an existing report id."
            )
        if validation.get("is_current"):
            report_id = validation.get("report_id")
            current_by_report[report_id] = current_by_report.get(report_id, 0) + 1
    for report_id, count in current_by_report.items():
        if count > 1:
            raise ValueError(
                f"validations: report {report_id} has {count} current validations; accepted value is at most 1 current validation per report."
            )
    for revision_id, revision in (after.get("publications") or {}).items():
        if revision.get("report_id") not in reports:
            raise ValueError(
                f"publications/{revision_id}.report_id is {revision.get('report_id')!r}; accepted values are an existing report id."
            )
        expected = f"{revision.get('report_id')}-r{revision.get('sequence')}"
        if revision_id != expected:
            raise ValueError(
                f"publications/{revision_id}.revision_id must equal {expected!r} for sequence {revision.get('sequence')!r}."
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class IncidentReport:
    """IncidentReport environment: evidence-gated incident report publication."""

    def __init__(self, config: dict):
        self.config = IncidentReportState(**config)

    def _invalidate_validations(self, data: IncidentReportState, report_id: str) -> None:
        """A new attachment or narrative edit clears the current validation of the report."""
        for record in data.validations.values():
            if record.report_id == report_id:
                record.is_current = False

    # -- clock ---------------------------------------------------------
    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_z(self) -> str:
        return _fmt_z(self._now_dt())

    def _check_past(self, value: str, field: str) -> None:
        moment = _parse_utc_z(value)
        if moment is None:
            raise _Refusal(
                "invalid_field",
                f"{field} must be an RFC3339 UTC timestamp in Z form (YYYY-MM-DDTHH:MM:SSZ).",
                field,
            )
        if moment > self._now_dt():
            raise _Refusal(
                "invalid_field",
                f"{field} {value} is after the member clock {self._now_z()}; a peer check cannot be stamped in the future.",
                field,
            )

    # -- id allocation --------------------------------------------------
    def _alloc(
        self,
        data: IncidentReportState,
        counter: str,
        prefix: str,
        taken: Dict[
            str,
            Union[ReportCitation, ExcerptAttachment, CoverageVerdict, MetricsAttachment, ValidationRecord, Blocker],
        ],
    ) -> Tuple[int, str]:
        number = int(getattr(data, counter))
        while True:
            number += 1
            candidate = f"{prefix}{number}"
            if candidate not in taken:
                break
        setattr(data, counter, number)
        return number, candidate

    # -- state access ---------------------------------------------------
    def _report(self, data: IncidentReportState, report_id: str) -> Report:
        report = data.reports.get(report_id)
        if report is None:
            raise _Refusal(
                "report_not_found",
                f"No report exists for {report_id}; create the draft with create_report_draft first.",
                "report_id",
            )
        return report

    def _latest_excerpt(self, data: IncidentReportState, report_id: str) -> Optional[ExcerptAttachment]:
        found = [
            att
            for att in data.excerpts.values()
            if att.report_id == report_id and not att.superseded
        ]
        if not found:
            return None
        return max(found, key=lambda att: _id_num(att.attachment_id))

    def _latest_verdict(
        self, data: IncidentReportState, excerpt_id: Optional[str], any_state: bool = False
    ) -> Optional[CoverageVerdict]:
        if excerpt_id is None:
            return None
        found = [
            verdict
            for verdict in data.coverage_verdicts.values()
            if verdict.excerpt_attachment_id == excerpt_id and (any_state or not verdict.superseded)
        ]
        if not found:
            return None
        return max(found, key=lambda verdict: _id_num(verdict.attachment_id))

    def _latest_metrics(self, data: IncidentReportState, report_id: str) -> Optional[MetricsAttachment]:
        found = [
            att
            for att in data.metrics_attachments.values()
            if att.report_id == report_id and not att.superseded
        ]
        if not found:
            return None
        return max(found, key=lambda att: _id_num(att.attachment_id))

    def _citations(self, data: IncidentReportState, report_id: str) -> List[ReportCitation]:
        found = [cite for cite in data.citations.values() if cite.report_id == report_id]
        return sorted(found, key=lambda cite: _id_num(cite.citation_id))

    def _current_attachment_ids(self, data: IncidentReportState, report_id: str) -> List[str]:
        ids: List[str] = []
        excerpt = self._latest_excerpt(data, report_id)
        if excerpt is not None:
            ids.append(excerpt.attachment_id)
            verdict = self._latest_verdict(data, excerpt.attachment_id)
            if verdict is not None:
                ids.append(verdict.attachment_id)
        metrics = self._latest_metrics(data, report_id)
        if metrics is not None:
            ids.append(metrics.attachment_id)
        return sorted(ids)

    def _fingerprint(self, report: Report, attachment_ids: List[str]) -> str:
        payload = "|".join(
            [report.report_id, str(report.narrative_revision), ",".join(attachment_ids)]
        )
        return "fp-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]

    def _win_page(self, offset: int, limit: int, cap: int, default: int) -> Tuple[int, int]:
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            raise _Refusal("invalid_field", "offset must be a non-negative integer.", "offset")
        if limit is None:
            limit = default
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise _Refusal("invalid_field", "limit must be a positive integer.", "limit")
        return offset, min(limit, cap)

    # -- serializers ----------------------------------------------------
    def _report_public(self, report: Report) -> dict:
        return {
            "report_id": report.report_id,
            "ticket_id": report.ticket_id,
            "service": report.service,
            "region": report.region,
            "affected_route": report.affected_route,
            "severity": report.severity,
            "case_window_start_utc": report.case_window_start_utc,
            "case_window_end_utc": report.case_window_end_utc,
            "title": report.title,
            "summary": report.summary,
            "cause_statement": report.cause_statement,
            "cited_zero_match_literals": list(report.cited_zero_match_literals),
            "narrative_revision": report.narrative_revision,
            "status": report.status,
            "current_validation_id": report.current_validation_id,
            "created_at_utc": report.created_at_utc,
            "updated_at_utc": report.updated_at_utc,
        }

    def _citation_public(self, cite: ReportCitation) -> dict:
        return {
            "citation_id": cite.citation_id,
            "attachment_id": cite.attachment_id,
            "line_no": cite.line_no,
            "role": cite.role,
            "resolved_file_revision": cite.resolved_file_revision,
            "resolved_ts_utc": cite.resolved_ts_utc,
            "resolved_level": cite.resolved_level,
            "resolved_svc": cite.resolved_svc,
            "resolved_route": cite.resolved_route,
            "resolved_pod": cite.resolved_pod,
            "resolved_message_excerpt": cite.resolved_message_excerpt,
        }

    def _window_public(self, window: MetricsWindow) -> dict:
        return {
            "window_label": window.window_label,
            "route": window.route,
            "window_start_utc": window.window_start_utc,
            "window_end_utc": window.window_end_utc,
            "numerator": window.numerator,
            "denominator": window.denominator,
            "ratio": window.ratio,
            "series_count": window.series_count,
            "rows_expected": window.rows_expected,
            "rows_present": window.rows_present,
            "missing_minutes": window.missing_minutes,
            "duplicate_keys": window.duplicate_keys,
        }

    def _attachment_summary(self, data: IncidentReportState, attachment_id: str) -> Optional[dict]:
        excerpt = data.excerpts.get(attachment_id)
        if excerpt is not None:
            return {
                "attachment_id": excerpt.attachment_id,
                "type": "excerpt",
                "source_member": excerpt.source_member,
                "file_id": excerpt.file_id,
                "file_revision": excerpt.file_revision,
                "query_revision": excerpt.query_revision,
                "line_start": excerpt.line_start,
                "line_end": excerpt.line_end,
                "expected_lines": excerpt.expected_lines,
                "lines_stored": excerpt.lines_stored,
                "complete": excerpt.complete,
                "truncated": excerpt.truncated,
                "lines_truncated": excerpt.lines_truncated,
                "next_offset": excerpt.next_offset,
                "revision_current": excerpt.revision_current,
                "superseded": excerpt.superseded,
                "received_at_utc": excerpt.received_at_utc,
            }
        verdict = data.coverage_verdicts.get(attachment_id)
        if verdict is not None:
            return {
                "attachment_id": verdict.attachment_id,
                "type": "coverage_verdict",
                "source_member": "IncidentGrep",
                "excerpt_attachment_id": verdict.excerpt_attachment_id,
                "query_revision": verdict.query_revision,
                "file_revision": verdict.file_revision,
                "line_start": verdict.line_start,
                "line_end": verdict.line_end,
                "verdict": verdict.verdict,
                "checks": [{"code": c.code, "passed": c.passed} for c in verdict.checks],
                "empty_unconfirmed_runs": [
                    {"literal": r.literal, "run_ref": r.run_ref, "status": r.status}
                    for r in verdict.empty_unconfirmed_runs
                ],
                "superseded": verdict.superseded,
                "received_at_utc": verdict.received_at_utc,
            }
        metrics = data.metrics_attachments.get(attachment_id)
        if metrics is not None:
            return {
                "attachment_id": metrics.attachment_id,
                "type": "metrics",
                "source_member": metrics.source_member,
                "definition_id": metrics.definition_id,
                "definition_revision": metrics.definition_revision,
                "file_id": metrics.file_id,
                "file_revision": metrics.file_revision,
                "windows_stored": metrics.windows_stored,
                "windows_expected": metrics.windows_expected,
                "complete": metrics.complete,
                "coverage": {
                    "rows_imported": metrics.coverage.rows_imported,
                    "rows_expected": metrics.coverage.rows_expected,
                    "truncated": metrics.coverage.truncated,
                },
                "recomputed_from_imported_rows": metrics.recomputed_from_imported_rows,
                "reconciliation": {
                    "aggregate_packet_query_id": metrics.reconciliation.aggregate_packet_query_id,
                    "result": metrics.reconciliation.result,
                },
                "revision_current": metrics.revision_current,
                "superseded": metrics.superseded,
                "received_at_utc": metrics.received_at_utc,
            }
        return None

    def _validation_summary(self, data: IncidentReportState, record: ValidationRecord) -> dict:
        codes = sorted(
            {blocker.code for blocker in data.blockers.values() if blocker.validation_id == record.validation_id}
        )
        return {
            "validation_id": record.validation_id,
            "outcome": record.outcome,
            "checked_at_utc": record.checked_at_utc,
            "blocker_count": record.blocker_count,
            "blocker_codes": codes,
            "evidence_fingerprint": record.evidence_fingerprint,
            "narrative_revision": record.narrative_revision,
            "attachment_ids": list(record.attachment_ids),
            "is_current": record.is_current,
        }

    def _blocker_public(self, blocker: Blocker) -> dict:
        return {
            "blocker_id": blocker.blocker_id,
            "code": blocker.code,
            "ref": blocker.ref,
            "detail": blocker.detail,
            "raised_at_utc": blocker.raised_at_utc,
        }

    def _revision_public(self, revision: PublicationRevision) -> dict:
        return {
            "revision_id": revision.revision_id,
            "report_id": revision.report_id,
            "sequence": revision.sequence,
            "published_at_utc": revision.published_at_utc,
            "status": revision.status,
            "supersedes": revision.supersedes,
            "superseded_by": revision.superseded_by,
            "validation_id": revision.validation_id,
            "evidence_fingerprint": revision.evidence_fingerprint,
            "narrative": {
                "title": revision.narrative.title,
                "summary": revision.narrative.summary,
                "cause_statement": revision.narrative.cause_statement,
            },
            "cited_events": [
                {
                    "citation_id": event.citation_id,
                    "line_no": event.line_no,
                    "role": event.role,
                    "file_revision": event.file_revision,
                    "ts_utc": event.ts_utc,
                    "level": event.level,
                    "svc": event.svc,
                    "route": event.route,
                    "pod": event.pod,
                    "message_excerpt": event.message_excerpt,
                }
                for event in revision.cited_events
            ],
            "excerpt_citation": {
                "attachment_id": revision.excerpt_citation.attachment_id,
                "query_revision": revision.excerpt_citation.query_revision,
                "file_id": revision.excerpt_citation.file_id,
                "file_revision": revision.excerpt_citation.file_revision,
                "line_start": revision.excerpt_citation.line_start,
                "line_end": revision.excerpt_citation.line_end,
                "truncated": revision.excerpt_citation.truncated,
                "coverage_verdict": revision.excerpt_citation.coverage_verdict,
            },
            "metrics_citation": {
                "attachment_id": revision.metrics_citation.attachment_id,
                "definition_id": revision.metrics_citation.definition_id,
                "definition_revision": revision.metrics_citation.definition_revision,
                "file_id": revision.metrics_citation.file_id,
                "file_revision": revision.metrics_citation.file_revision,
                "unit": revision.metrics_citation.unit,
                "rounding": revision.metrics_citation.rounding,
                "windows": [self._window_public(window) for window in revision.metrics_citation.windows],
                "incident_ratio": revision.metrics_citation.incident_ratio,
                "baseline_ratio": revision.metrics_citation.baseline_ratio,
                "control_ratio": revision.metrics_citation.control_ratio,
                "reconciliation_result": revision.metrics_citation.reconciliation_result,
            },
            "open_questions": list(revision.open_questions),
        }

    def _revisions(self, data: IncidentReportState, report_id: str) -> List[PublicationRevision]:
        found = [rev for rev in data.publications.values() if rev.report_id == report_id]
        return sorted(found, key=lambda rev: rev.sequence, reverse=True)

    # -- evidence evaluation --------------------------------------------
    def _message_line(self, line: ExcerptLine) -> str:
        text = line.msg
        if line.fields:
            text = text + " " + " ".join(f"{key}={value}" for key, value in line.fields.items())
        return text[:200]

    def _resolved_from_excerpt(self, data: IncidentReportState, cite: ReportCitation) -> None:
        attachment = data.excerpts.get(cite.attachment_id)
        line = None
        if attachment is not None:
            line = next((item for item in attachment.lines if item.line_no == cite.line_no), None)
        if line is None or attachment is None:
            cite.resolved_file_revision = None
            cite.resolved_ts_utc = None
            cite.resolved_level = None
            cite.resolved_svc = None
            cite.resolved_route = None
            cite.resolved_pod = None
            cite.resolved_message_excerpt = None
            return
        cite.resolved_file_revision = attachment.file_revision
        cite.resolved_ts_utc = line.ts_utc
        cite.resolved_level = line.level
        cite.resolved_svc = line.svc
        cite.resolved_route = line.route
        cite.resolved_pod = line.pod
        cite.resolved_message_excerpt = self._message_line(line)

    def _stale_detail(
        self,
        kind: str,
        attachment_id: str,
        superseded: bool,
        revision_current: bool,
        file_id: str,
        file_revision: str,
        current_file: str,
        current_revision: str,
        current_size: int,
        size_unit: str,
        pair_label: str,
    ) -> str:
        """Explain why an attachment cannot serve as current evidence."""
        dataset = DATASET_LOG if kind == "excerpt" else DATASET_BUCKETS
        if superseded:
            return (
                f"{kind} {attachment_id} is superseded by a later attachment for dataset {dataset}; a superseded "
                f"attachment cannot support a current-revision check even though {current_file} {current_revision} "
                f"({current_size} {size_unit}) is the current pair. Re-attach the current packet from the producer and "
                "validate again, or publish a new revision from the replacement evidence."
            )
        if not revision_current or file_id != current_file or file_revision != current_revision:
            return (
                f"{kind} {attachment_id} declares {file_id} revision {file_revision} with "
                f"revision_current={revision_current}; the current {pair_label} pair is {current_file} "
                f"{current_revision} ({current_size} {size_unit})."
            )
        return (
            f"{kind} {attachment_id} cannot be used as current evidence for {current_file} {current_revision}; "
            "re-attach the packet from the producer and validate again."
        )

    def _evaluate(
        self,
        report: Report,
        excerpt: Optional[ExcerptAttachment],
        verdict: Optional[CoverageVerdict],
        metrics: Optional[MetricsAttachment],
        citations: List[ReportCitation],
        citation_excerpt_id: Optional[str],
    ) -> Tuple[Dict[str, bool], List[Tuple[str, str, str]]]:
        """Re-derive every gating check and blocker from stored evidence."""
        checks: Dict[str, bool] = {code: False for code in CHECK_ORDER}
        blockers: List[Tuple[str, str, str]] = []
        stale: List[Tuple[str, str]] = []

        # excerpt ---------------------------------------------------------
        if excerpt is None:
            blockers.append(
                (
                    "excerpt_missing",
                    "excerpts",
                    "no current excerpt attachment is stored for dataset checkout-api-log; attach the IncidentFiles page for "
                    "checkout-api-2026-07-20.log r7 lines 887-910.",
                )
            )
        else:
            checks["excerpt_attached"] = True
            numbers = [line.line_no for line in excerpt.lines]
            contiguous = numbers == list(range(excerpt.line_start, excerpt.line_start + len(numbers)))
            continuous = (
                excerpt.complete
                and not excerpt.lines_truncated
                and not excerpt.truncated
                and excerpt.next_offset is None
                and excerpt.lines_stored == excerpt.expected_lines
                and len(excerpt.lines) == excerpt.expected_lines
                and contiguous
            )
            checks["excerpt_continuous"] = continuous
            if not continuous:
                blockers.append(
                    (
                        "excerpt_incomplete",
                        excerpt.attachment_id,
                        f"attachment {excerpt.attachment_id} stores {excerpt.lines_stored} of "
                        f"{excerpt.expected_lines} contiguous lines (lines_truncated={excerpt.lines_truncated}, "
                        f"truncated={excerpt.truncated}, next_offset={excerpt.next_offset}); accepted evidence walks the "
                        "pages until truncated=false, next_offset is null and every line is consecutive.",
                    )
                )
            if not (
                excerpt.revision_current
                and not excerpt.superseded
                and excerpt.file_id == CURRENT_LOG_FILE
                and excerpt.file_revision == CURRENT_LOG_REVISION
            ):
                stale.append(
                    (
                        excerpt.attachment_id,
                        self._stale_detail(
                            kind="excerpt",
                            attachment_id=excerpt.attachment_id,
                            superseded=excerpt.superseded,
                            revision_current=excerpt.revision_current,
                            file_id=excerpt.file_id,
                            file_revision=excerpt.file_revision,
                            current_file=CURRENT_LOG_FILE,
                            current_revision=CURRENT_LOG_REVISION,
                            current_size=CURRENT_LOG_LINES,
                            size_unit="lines",
                            pair_label="log",
                        ),
                    )
                )

        # coverage verdict -------------------------------------------------
        current_verdict = None
        if (
            verdict is not None
            and excerpt is not None
            and verdict.excerpt_attachment_id == excerpt.attachment_id
        ):
            current_verdict = verdict
        if current_verdict is None:
            blockers.append(
                (
                    "coverage_verdict_missing",
                    excerpt.attachment_id if excerpt is not None else "coverage_verdicts",
                    "no coverage verdict covers the current excerpt; IncidentGrep must return a complete verdict for the "
                    "same query revision, file revision and line range.",
                )
            )
        else:
            passed = {item.code: item.passed for item in current_verdict.checks}
            range_match = (
                excerpt is not None
                and current_verdict.query_revision == excerpt.query_revision
                and current_verdict.file_revision == excerpt.file_revision
                and current_verdict.line_start == excerpt.line_start
                and current_verdict.line_end == excerpt.line_end
            )
            required = ("revision_current", "continuous_range", "aggregate_grid_complete")
            ok = (
                current_verdict.verdict == "complete"
                and not current_verdict.superseded
                and range_match
                and all(passed.get(code) is True for code in required)
                and all(item.passed for item in current_verdict.checks)
            )
            checks["coverage_verdict_complete"] = ok
            if not ok:
                blockers.append(
                    (
                        "coverage_verdict_missing",
                        current_verdict.attachment_id,
                        f"verdict {current_verdict.attachment_id} is {current_verdict.verdict} for query "
                        f"{current_verdict.query_revision} {current_verdict.file_revision} lines "
                        f"{current_verdict.line_start}-{current_verdict.line_end}; accepted evidence is a complete verdict "
                        "naming the excerpt's query revision and range with revision_current, continuous_range and "
                        "aggregate_grid_complete passed and no failed check.",
                    )
                )

        # citations --------------------------------------------------------
        window_start = _parse_utc_z(report.case_window_start_utc)
        window_end = _parse_utc_z(report.case_window_end_utc)
        scope_ok = True
        decisive = 0
        for cite in citations:
            if cite.role == "decisive_error":
                decisive += 1
            line = None
            if excerpt is not None and cite.attachment_id == citation_excerpt_id:
                line = next((item for item in excerpt.lines if item.line_no == cite.line_no), None)
            if line is None:
                scope_ok = False
                blockers.append(
                    (
                        "event_citation_out_of_scope",
                        cite.citation_id,
                        f"cited line {cite.line_no} is not stored in attached excerpt {citation_excerpt_id}; only lines of "
                        "the attached range can be cited (the decisive error is line 903 inside 887-910).",
                    )
                )
                continue
            problems: List[str] = []
            if line.svc != report.service:
                problems.append(f"svc {line.svc} is not the report service {report.service}")
            moment = _parse_utc_z(line.ts_utc)
            if moment is None or window_start is None or window_end is None or not (window_start <= moment <= window_end):
                problems.append(
                    f"ts_utc {line.ts_utc} is outside the case window {report.case_window_start_utc}..{report.case_window_end_utc}"
                )
            if line.route is not None and line.route != report.affected_route:
                problems.append(f"route {line.route} is not the affected route {report.affected_route}")
            if problems:
                scope_ok = False
                blockers.append(
                    (
                        "event_citation_out_of_scope",
                        cite.citation_id,
                        f"cited line {cite.line_no}: " + "; ".join(problems) + ".",
                    )
                )
        checks["citations_in_scope"] = scope_ok

        # absence claims ----------------------------------------------------
        literals = [str(item) for item in report.cited_zero_match_literals]
        for literal in literals:
            blockers.append(
                (
                    "absence_unconfirmed",
                    literal,
                    f"literal '{literal}' is recorded by the coverage verdict only as empty_unconfirmed; an empty match "
                    "page is not evidence that the problem was absent.",
                )
            )
        checks["absence_claims_clear"] = not literals

        # narrative ---------------------------------------------------------
        missing: List[str] = []
        if _blank(report.title):
            missing.append("title")
        if _blank(report.summary):
            missing.append("summary")
        if _blank(report.cause_statement):
            missing.append("cause_statement")
        narrative_ok = True
        if missing:
            narrative_ok = False
            blockers.append(
                (
                    "narrative_incomplete",
                    "narrative",
                    f"report {report.report_id} needs non-empty {', '.join(missing)}.",
                )
            )
        if not citations:
            narrative_ok = False
            blockers.append(
                (
                    "narrative_incomplete",
                    "cited_events",
                    "no cited events; cite at least the causal reload at line 887 and the decisive error at line 903 from "
                    "the attached excerpt.",
                )
            )
        elif decisive == 0:
            narrative_ok = False
            blockers.append(
                (
                    "narrative_incomplete",
                    "cited_events",
                    "no citation has role decisive_error; cite line 903 'payment-db pool exhausted'.",
                )
            )
        checks["narrative_complete"] = narrative_ok

        # metrics -----------------------------------------------------------
        if metrics is None:
            blockers.append(
                (
                    "metrics_missing",
                    "metrics_attachments",
                    "no current metrics attachment is stored; import the IncidentMetrics packet for "
                    f"{CURRENT_CSV_FILE} {CURRENT_CSV_REVISION}.",
                )
            )
        else:
            checks["metrics_attached"] = True
            grid: List[str] = []
            if not metrics.complete or metrics.windows_stored != metrics.windows_expected or len(metrics.windows) != metrics.windows_expected:
                grid.append(
                    f"{metrics.windows_stored} of {metrics.windows_expected} windows received (windows page incomplete)"
                )
            if metrics.coverage.truncated:
                grid.append("coverage.truncated=true")
            scoped_spans = {}
            for _w in metrics.windows:
                _span = (_w.window_start_utc, _w.window_end_utc)
                scoped_spans[_span] = max(scoped_spans.get(_span, 0), _w.rows_expected)
            scoped_expected = sum(scoped_spans.values())
            if metrics.coverage.rows_imported != metrics.coverage.rows_expected and not (
                scoped_expected > 0 and metrics.coverage.rows_imported == scoped_expected
            ):
                grid.append(
                    f"rows_imported {metrics.coverage.rows_imported} of rows_expected {metrics.coverage.rows_expected}"
                )
            incident_windows = [
                window
                for window in metrics.windows
                if window.window_label == "incident" and window.route == report.affected_route
            ]
            baseline_windows = [
                window
                for window in metrics.windows
                if window.window_label == "baseline" and window.route == report.affected_route
            ]
            if len(incident_windows) != 1:
                grid.append(
                    f"{len(incident_windows)} incident windows for route {report.affected_route} (exactly 1 required)"
                )
            if len(baseline_windows) != 1:
                grid.append(
                    f"{len(baseline_windows)} baseline windows for route {report.affected_route} (exactly 1 required)"
                )
            for window in metrics.windows:
                start = _parse_utc_z(window.window_start_utc)
                end = _parse_utc_z(window.window_end_utc)
                minutes = _window_minutes(start, end) if start is not None and end is not None else None
                expected_rows = window.series_count * minutes if minutes else -1
                label = f"window {window.window_label} {window.window_start_utc}-{window.window_end_utc}"
                if window.rows_expected != expected_rows:
                    grid.append(
                        f"{label} rows_expected {window.rows_expected} != {window.series_count} series x {minutes} minutes"
                    )
                if window.rows_present != window.rows_expected:
                    grid.append(f"{label} has {window.rows_present} of {window.rows_expected} rows")
                if window.missing_minutes != 0:
                    grid.append(f"{label} has {window.missing_minutes} missing minutes")
                if window.duplicate_keys != 0:
                    grid.append(f"{label} has {window.duplicate_keys} duplicate keys")
            if grid:
                blockers.append(
                    (
                        "metrics_incomplete",
                        metrics.attachment_id,
                        f"metrics attachment {metrics.attachment_id} is incomplete: " + "; ".join(grid) + ".",
                    )
                )
            else:
                checks["metrics_grid_complete"] = True

            recompute: List[str] = []
            if not metrics.recomputed_from_imported_rows:
                recompute.append(
                    "recomputed_from_imported_rows=false (numerator and denominator were not re-derived from imported rows)"
                )
            for window in metrics.windows:
                expected_ratio = _ratio4(window.numerator, window.denominator)
                declared_ratio = Decimal(str(window.ratio)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                if expected_ratio != declared_ratio:
                    recompute.append(
                        f"window {window.window_label} ratio {window.ratio} != round({window.numerator}/{window.denominator}, 4) = {expected_ratio}"
                    )
            if metrics.reconciliation.result != "match":
                recompute.append(
                    f"reconciliation.result={metrics.reconciliation.result} against aggregate packet "
                    f"{metrics.reconciliation.aggregate_packet_query_id}"
                )
            if recompute:
                blockers.append(
                    (
                        "metrics_not_recomputed",
                        metrics.attachment_id,
                        f"metrics attachment {metrics.attachment_id}: " + "; ".join(recompute) + ".",
                    )
                )
            else:
                checks["metrics_recomputed"] = True
            checks["reconciliation_match"] = metrics.reconciliation.result == "match"
            if not (
                metrics.revision_current
                and not metrics.superseded
                and metrics.file_id == CURRENT_CSV_FILE
                and metrics.file_revision == CURRENT_CSV_REVISION
            ):
                stale.append(
                    (
                        metrics.attachment_id,
                        self._stale_detail(
                            kind="metrics",
                            attachment_id=metrics.attachment_id,
                            superseded=metrics.superseded,
                            revision_current=metrics.revision_current,
                            file_id=metrics.file_id,
                            file_revision=metrics.file_revision,
                            current_file=CURRENT_CSV_FILE,
                            current_revision=CURRENT_CSV_REVISION,
                            current_size=CURRENT_CSV_ROWS,
                            size_unit="rows",
                            pair_label="CSV",
                        ),
                    )
                )

        for ref, detail in stale:
            blockers.append(("evidence_revision_stale", ref, detail))
        checks["revisions_current"] = not stale
        return checks, blockers

    def _passed_codes(self, checks: Dict[str, bool]) -> List[str]:
        return [code for code in CHECK_ORDER if checks.get(code)]

    # -- tool: create_report_draft ---------------------------------------
    @tool
    def create_report_draft(
        self,
        incident_id: str,
        ticket_id: str,
        service: str,
        region: str,
        affected_route: Literal["card-payment", "wallet-payment", "three-ds-callback", "checkout-session"],
        severity: Literal["P1", "P2", "P3"],
        case_window_start_utc: str,
        case_window_end_utc: str,
        title: str,
        summary: str,
    ) -> dict:
        """Open the single report draft for an incident from the paging ticket's case identity.

        Args:
            incident_id: Incident id read from the paging ticket, e.g. INC-4417; it becomes report_id.
            ticket_id: Paging ticket id from IncidentAlerts, e.g. T-8841; recorded as provenance, never evidence.
            service: Affected service from the ticket, e.g. checkout-api; every citation must carry this svc.
            region: Affected region from the ticket, e.g. prod-eu-west-1.
            affected_route: Route under investigation: card-payment, wallet-payment, three-ds-callback or
                checkout-session; an underscore spelling is not corrected.
            severity: Ticket severity, P1, P2 or P3.
            case_window_start_utc: Case window start; must be exactly 2026-07-20T11:00:00Z.
            case_window_end_utc: Case window end; must be exactly 2026-07-20T13:00:00Z.
            title: Report title, non-empty.
            summary: Report summary, non-empty.

        Returns:
            {created, report}. A byte-identical repeat returns created=false with the stored draft; a different
            identity is refused with report_exists, so read the draft with get_report instead.
        """
        try:
            for name, value in (
                ("incident_id", incident_id),
                ("ticket_id", ticket_id),
                ("service", service),
                ("region", region),
                ("title", title),
                ("summary", summary),
            ):
                if not isinstance(value, str) or not value.strip():
                    raise _Refusal("invalid_field", f"{name} must be a non-empty string.", name)
            if affected_route not in (
                "card-payment",
                "wallet-payment",
                "three-ds-callback",
                "checkout-session",
            ):
                raise _Refusal(
                    "invalid_field",
                    "affected_route must be one of card-payment, wallet-payment, three-ds-callback, checkout-session.",
                    "affected_route",
                )
            if severity not in ("P1", "P2", "P3"):
                raise _Refusal("invalid_field", "severity must be one of P1, P2, P3.", "severity")
            if case_window_start_utc != CASE_WINDOW_START or case_window_end_utc != CASE_WINDOW_END:
                raise _Refusal(
                    "invalid_field",
                    f"case_window_start_utc and case_window_end_utc must be exactly {CASE_WINDOW_START} and {CASE_WINDOW_END} for incident {incident_id}.",
                    "case_window_start_utc",
                )
            existing = self.config.reports.get(incident_id)
            if existing is not None:
                same = (
                    existing.ticket_id == ticket_id
                    and existing.service == service
                    and existing.region == region
                    and existing.affected_route == affected_route
                    and existing.severity == severity
                    and existing.case_window_start_utc == case_window_start_utc
                    and existing.case_window_end_utc == case_window_end_utc
                    and existing.title == title
                    and existing.summary == summary
                )
                if same:
                    return {"created": False, "report": self._report_public(existing)}
                raise _Refusal(
                    "report_exists",
                    f"A report draft already exists for {incident_id} with a different identity or narrative; read it with get_report and change it with edit_report_draft.",
                    "incident_id",
                )
            now = self._now_z()
            data = self.config.model_copy(deep=True)
            data.reports[incident_id] = Report(
                report_id=incident_id,
                ticket_id=ticket_id,
                service=service,
                region=region,
                affected_route=affected_route,
                severity=severity,
                case_window_start_utc=case_window_start_utc,
                case_window_end_utc=case_window_end_utc,
                title=title,
                summary=summary,
                cause_statement=None,
                cited_zero_match_literals=[],
                narrative_revision=1,
                status="draft",
                current_validation_id=None,
                created_at_utc=now,
                updated_at_utc=now,
            )
            self.config = IncidentReportState.model_validate(data.model_dump())
            return {
                "created": True,
                "report": self._report_public(self.config.reports[incident_id]),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # -- tool: edit_report_draft -----------------------------------------
    @tool
    def edit_report_draft(
        self,
        report_id: str,
        title: Optional[str] = None,
        summary: Optional[str] = None,
        cause_statement: Optional[str] = None,
        affected_route: Optional[
            Literal["card-payment", "wallet-payment", "three-ds-callback", "checkout-session"]
        ] = None,
        cited_zero_match_literals: Optional[List[str]] = None,
        cited_events: Optional[List[CitationPayload]] = None,
    ) -> dict:
        """Correct the narrative, affected route, absence literals or cited event set of a report draft.

        Args:
            report_id: Report id such as INC-4417, from create_report_draft or get_report.
            title: Replacement title, non-empty.
            summary: Replacement summary, non-empty.
            cause_statement: Causal narrative, non-empty; validation refuses a draft without one.
            affected_route: Corrected route under investigation: card-payment, wallet-payment,
                three-ds-callback or checkout-session.
            cited_zero_match_literals: Literals the scribe treats as absence evidence, at most 10; any entry
                raises absence_unconfirmed at validation.
            cited_events: Replacement citation set, at most 20 items, each {attachment_id string EXC-n,
                line_no integer inside that excerpt's range, role causal_change|decisive_error|follow_on}.

        Returns:
            {updated, report, cited_events} with every citation's fields resolved from the stored excerpt lines;
            no change returns updated=false without bumping the narrative revision or clearing the validation.
        """
        try:
            data = self.config.model_copy(deep=True)
            report = self._report(data, report_id)
            changed = False
            if title is not None:
                if not isinstance(title, str) or not title.strip():
                    raise _Refusal("invalid_field", "title must be a non-empty string.", "title")
                if title != report.title:
                    report.title = title
                    changed = True
            if summary is not None:
                if not isinstance(summary, str) or not summary.strip():
                    raise _Refusal("invalid_field", "summary must be a non-empty string.", "summary")
                if summary != report.summary:
                    report.summary = summary
                    changed = True
            if cause_statement is not None:
                if not isinstance(cause_statement, str) or not cause_statement.strip():
                    raise _Refusal(
                        "invalid_field", "cause_statement must be a non-empty string.", "cause_statement"
                    )
                if cause_statement != report.cause_statement:
                    report.cause_statement = cause_statement
                    changed = True
            if affected_route is not None:
                if affected_route not in (
                    "card-payment",
                    "wallet-payment",
                    "three-ds-callback",
                    "checkout-session",
                ):
                    raise _Refusal(
                        "invalid_field",
                        "affected_route must be one of card-payment, wallet-payment, three-ds-callback, checkout-session.",
                        "affected_route",
                    )
                if affected_route != report.affected_route:
                    report.affected_route = affected_route
                    changed = True
            if cited_zero_match_literals is not None:
                if not isinstance(cited_zero_match_literals, list) or len(cited_zero_match_literals) > 10:
                    raise _Refusal(
                        "invalid_field",
                        "cited_zero_match_literals must be a list of at most 10 strings.",
                        "cited_zero_match_literals",
                    )
                cleaned: List[str] = []
                for index, literal in enumerate(cited_zero_match_literals):
                    if not isinstance(literal, str) or not literal.strip():
                        raise _Refusal(
                            "invalid_field",
                            f"cited_zero_match_literals[{index}] must be a non-empty string.",
                            f"cited_zero_match_literals[{index}]",
                        )
                    cleaned.append(literal)
                if cleaned != list(report.cited_zero_match_literals):
                    report.cited_zero_match_literals = cleaned
                    changed = True
            if cited_events is not None:
                if not isinstance(cited_events, list) or len(cited_events) > 20:
                    raise _Refusal(
                        "invalid_field",
                        "cited_events must be a list of at most 20 citation objects.",
                        "cited_events",
                    )
                specs: List[Tuple[str, int, str]] = []
                for index, item in enumerate(cited_events):
                    field = f"cited_events[{index}]"
                    if not isinstance(item, dict):
                        raise _Refusal("invalid_field", f"{field} must be an object.", field)
                    for key in ("attachment_id", "line_no", "role"):
                        if key not in item:
                            raise _Refusal("invalid_field", f"{field}.{key} is required.", f"{field}.{key}")
                    attachment_id = item.get("attachment_id")
                    line_no = item.get("line_no")
                    role = item.get("role")
                    if not isinstance(attachment_id, str) or not attachment_id.strip():
                        raise _Refusal(
                            "invalid_field", f"{field}.attachment_id must be a non-empty string.", f"{field}.attachment_id"
                        )
                    if isinstance(line_no, bool) or not isinstance(line_no, int):
                        raise _Refusal(
                            "invalid_field", f"{field}.line_no must be a JSON integer.", f"{field}.line_no"
                        )
                    if role not in ("causal_change", "decisive_error", "follow_on"):
                        raise _Refusal(
                            "invalid_field",
                            f"{field}.role must be one of causal_change, decisive_error, follow_on.",
                            f"{field}.role",
                        )
                    attachment = data.excerpts.get(attachment_id)
                    if attachment is None or attachment.report_id != report_id:
                        raise _Refusal(
                            "attachment_not_found",
                            f"attachment_id {attachment_id} is not an excerpt attachment of report {report_id}.",
                            f"{field}.attachment_id",
                        )
                    if line_no < attachment.line_start or line_no > attachment.line_end:
                        raise _Refusal(
                            "citation_line_out_of_range",
                            f"line_no {line_no} is outside excerpt attachment {attachment_id} range "
                            f"{attachment.line_start}-{attachment.line_end}.",
                            f"{field}.line_no",
                        )
                    specs.append((attachment_id, line_no, role))
                current = [(cite.attachment_id, cite.line_no, cite.role) for cite in self._citations(data, report_id)]
                if specs != current:
                    for cite in [
                        cite for cite in data.citations.values() if cite.report_id == report_id
                    ]:
                        data.citations.pop(cite.citation_id, None)
                    for attachment_id, line_no, role in specs:
                        _, citation_id = self._alloc(data, "citation_seq", "CIT-", data.citations)
                        cite = ReportCitation(
                            citation_id=citation_id,
                            report_id=report_id,
                            attachment_id=attachment_id,
                            line_no=line_no,
                            role=role,
                        )
                        self._resolved_from_excerpt(data, cite)
                        data.citations[citation_id] = cite
                    changed = True
            if not changed:
                return {
                    "updated": False,
                    "report": self._report_public(report),
                    "cited_events": [self._citation_public(cite) for cite in self._citations(data, report_id)],
                }
            report.narrative_revision = report.narrative_revision + 1
            report.current_validation_id = None
            self._invalidate_validations(data, report_id)
            report.status = "draft"
            report.updated_at_utc = self._now_z()
            for cite in self._citations(data, report_id):
                self._resolved_from_excerpt(data, cite)
            self.config = IncidentReportState.model_validate(data.model_dump())
            return {
                "updated": True,
                "report": self._report_public(self.config.reports[report_id]),
                "cited_events": [
                    self._citation_public(cite) for cite in self._citations(self.config, report_id)
                ],
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # -- argument helpers ------------------------------------------------
    def _int_arg(self, value, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("invalid_field", f"{field} must be a JSON integer.", field)
        return value

    def _bool_arg(self, value, field: str) -> bool:
        if not isinstance(value, bool):
            raise _Refusal("invalid_field", f"{field} must be a JSON boolean.", field)
        return value

    def _text_arg(self, value, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise _Refusal("invalid_field", f"{field} must be a non-empty string.", field)
        return value

    def _line_from_payload(self, item: LinePayload, expected_no: int, field: str, now: datetime) -> ExcerptLine:
        if not isinstance(item, dict):
            raise _Refusal("invalid_field", f"{field} must be an object.", field)
        for key in ("line_no", "ts_utc", "level", "svc", "msg"):
            if key not in item:
                raise _Refusal("invalid_field", f"{field}.{key} is required.", f"{field}.{key}")
        line_no = self._int_arg(item.get("line_no"), f"{field}.line_no")
        if line_no != expected_no:
            raise _Refusal(
                "invalid_field",
                f"{field}.line_no is {line_no}; accepted values are consecutive from {expected_no} for this page offset.",
                f"{field}.line_no",
            )
        ts_utc = self._text_arg(item.get("ts_utc"), f"{field}.ts_utc")
        moment = _parse_utc_z(ts_utc)
        if moment is None:
            raise _Refusal(
                "invalid_field",
                f"{field}.ts_utc must be an RFC3339 UTC timestamp in Z form (YYYY-MM-DDTHH:MM:SSZ).",
                f"{field}.ts_utc",
            )
        if moment > now:
            raise _Refusal(
                "invalid_field",
                f"{field}.ts_utc {ts_utc} is after the member clock {_fmt_z(now)}.",
                f"{field}.ts_utc",
            )
        level = item.get("level")
        if level not in ("INFO", "WARN", "ERROR"):
            raise _Refusal(
                "invalid_field", f"{field}.level must be one of INFO, WARN, ERROR.", f"{field}.level"
            )
        svc = self._text_arg(item.get("svc"), f"{field}.svc")
        msg = self._text_arg(item.get("msg"), f"{field}.msg")
        route = item.get("route")
        if route is not None and (not isinstance(route, str) or not route.strip()):
            raise _Refusal("invalid_field", f"{field}.route must be a non-empty string or null.", f"{field}.route")
        pod = item.get("pod")
        if pod is not None and (not isinstance(pod, str) or not pod.strip()):
            raise _Refusal("invalid_field", f"{field}.pod must be a non-empty string or null.", f"{field}.pod")
        raw_fields = item.get("fields")
        fields: Dict[str, Union[str, int, float]] = {}
        if raw_fields is not None:
            if not isinstance(raw_fields, dict):
                raise _Refusal("invalid_field", f"{field}.fields must be an object.", f"{field}.fields")
            for key, value in raw_fields.items():
                if not isinstance(key, str) or not key.strip():
                    raise _Refusal("invalid_field", f"{field}.fields keys must be non-empty strings.", f"{field}.fields")
                if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                    raise _Refusal(
                        "invalid_field",
                        f"{field}.fields.{key} must be a string, integer or float.",
                        f"{field}.fields.{key}",
                    )
                fields[key] = value
        return ExcerptLine(
            line_no=line_no,
            ts_utc=ts_utc,
            level=level,
            svc=svc,
            route=route,
            pod=pod,
            msg=msg,
            fields=fields,
        )

    # -- tool: attach_excerpt_packet --------------------------------------
    @tool
    def attach_excerpt_packet(
        self,
        report_id: str,
        query_revision: str,
        file_id: str,
        file_revision: str,
        line_start: int,
        line_end: int,
        lines_offset: int,
        lines: List[LinePayload],
        lines_truncated: bool,
        truncated: bool,
        next_offset: Optional[int],
        matches_returned: int,
        revision_current: bool,
        revision_checked_at_utc: str,
    ) -> dict:
        """Import one bounded page of IncidentFiles' event excerpt, accumulating a continuous line range.

        Args:
            report_id: Report id such as INC-4417, from create_report_draft or get_report.
            query_revision: IncidentGrep plan revision echoed by IncidentFiles, e.g. Q-2:3.
            file_id: Source file id; must be checkout-api-2026-07-20.log (1,248 lines).
            file_revision: Declared log revision, r7 for the current bytes.
            line_start: First line of the declared continuous range, e.g. 887.
            line_end: Last line of the declared range, e.g. 910; at most 1,248 and at most 200 lines total.
            lines_offset: 0-based offset of this page inside the declared range; 0 for a new attachment,
                otherwise the attachment's lines_stored.
            lines: 1-50 line objects {line_no integer consecutive from line_start+lines_offset, ts_utc Z-form,
                level INFO|WARN|ERROR, svc, route string|null, pod string|null, msg, fields object optional}.
            lines_truncated: Producer flag that this line-range page is not the last one.
            truncated: Producer match-page truncation flag; false is required for publishable evidence.
            next_offset: Producer search next offset, or null when the match page is exhausted.
            matches_returned: Match count reported for the producing page, e.g. 12.
            revision_current: Producer declaration that the declared revision is current.
            revision_checked_at_utc: When IncidentFiles checked the revision, Z form, not after the clock.

        Returns:
            Attachment summary {attachment_id, received, lines_stored, complete, next_offset, superseded_attachment_ids};
            send the next page with lines_offset equal to lines_stored until complete is true.
        """
        try:
            data = self.config.model_copy(deep=True)
            report = self._report(data, report_id)
            query_revision = self._text_arg(query_revision, "query_revision")
            file_id = self._text_arg(file_id, "file_id")
            file_revision = self._text_arg(file_revision, "file_revision")
            source = self.config.source_files.get(file_id)
            if source is None:
                raise _Refusal(
                    "unknown_file",
                    f"file_id {file_id} is not in the reference catalogue; accepted values are "
                    + ", ".join(sorted(self.config.source_files))
                    + ".",
                    "file_id",
                )
            if source.kind != "log":
                raise _Refusal(
                    "invalid_file_kind",
                    f"file_id {file_id} is a {source.kind} catalogue entry; an excerpt needs the log "
                    f"{CURRENT_LOG_FILE}.",
                    "file_id",
                )
            line_start = self._int_arg(line_start, "line_start")
            line_end = self._int_arg(line_end, "line_end")
            lines_offset = self._int_arg(lines_offset, "lines_offset")
            matches_returned = self._int_arg(matches_returned, "matches_returned")
            self._bool_arg(lines_truncated, "lines_truncated")
            self._bool_arg(truncated, "truncated")
            self._bool_arg(revision_current, "revision_current")
            if line_start < 1 or line_end < line_start:
                raise _Refusal(
                    "invalid_field",
                    f"line_start {line_start} and line_end {line_end} must satisfy 1 <= line_start <= line_end.",
                    "line_start",
                )
            if line_end > source.size:
                raise _Refusal(
                    "invalid_field",
                    f"line_end {line_end} exceeds {file_id} revision {source.revision} size of {source.size} {source.size_unit}.",
                    "line_end",
                )
            expected = line_end - line_start + 1
            if expected > 200:
                raise _Refusal(
                    "invalid_field",
                    f"the declared range spans {expected} lines; accepted excerpts are at most 200 lines.",
                    "line_end",
                )
            if lines_offset < 0:
                raise _Refusal("invalid_field", "lines_offset must be >= 0.", "lines_offset")
            if next_offset is not None:
                self._int_arg(next_offset, "next_offset")
            if matches_returned < 0:
                raise _Refusal("invalid_field", "matches_returned must be >= 0.", "matches_returned")
            self._check_past(revision_checked_at_utc, "revision_checked_at_utc")
            if not isinstance(lines, list) or not lines or len(lines) > 50:
                raise _Refusal("invalid_field", "lines must be a list of 1 to 50 line objects.", "lines")
            now = self._now_dt()
            page: List[ExcerptLine] = []
            for index, item in enumerate(lines):
                page.append(
                    self._line_from_payload(
                        item, line_start + lines_offset + index, f"lines[{index}]", now
                    )
                )
            if lines_offset + len(page) > expected:
                raise _Refusal(
                    "invalid_field",
                    f"this page ends at line {line_start + lines_offset + len(page) - 1}, beyond the declared line_end {line_end}.",
                    "lines",
                )
            key_attachment = None
            for candidate in data.excerpts.values():
                if candidate.report_id != report_id or candidate.superseded:
                    continue
                if (
                    candidate.query_revision,
                    candidate.file_id,
                    candidate.file_revision,
                    candidate.line_start,
                    candidate.line_end,
                ) != (query_revision, file_id, file_revision, line_start, line_end):
                    continue
                if key_attachment is None or _id_num(candidate.attachment_id) > _id_num(key_attachment.attachment_id):
                    key_attachment = candidate
            superseded_ids: List[str] = []
            now_z = self._now_z()
            if key_attachment is not None:
                stored = key_attachment.lines
                overlap_end = lines_offset + len(page)
                if overlap_end <= len(stored):
                    if stored[lines_offset:overlap_end] == page:
                        summary = self._attachment_summary(data, key_attachment.attachment_id)
                        summary["received"] = False
                        return summary
                    raise _Refusal(
                        "conflict_resend",
                        f"lines_offset {lines_offset} is already stored in attachment {key_attachment.attachment_id} with "
                        "different content; re-send the stored page or continue from lines_offset "
                        f"{key_attachment.lines_stored}.",
                        "lines",
                    )
                if lines_offset < key_attachment.lines_stored:
                    raise _Refusal(
                        "conflict_resend",
                        f"lines_offset {lines_offset} overlaps stored lines of attachment "
                        f"{key_attachment.attachment_id} (lines_stored {key_attachment.lines_stored}); continue from "
                        f"lines_offset {key_attachment.lines_stored}.",
                        "lines_offset",
                    )
                if lines_offset > key_attachment.lines_stored:
                    raise _Refusal(
                        "offset_mismatch",
                        f"lines_offset must be {key_attachment.lines_stored} to continue excerpt attachment "
                        f"{key_attachment.attachment_id}.",
                        "lines_offset",
                    )
                attachment = key_attachment
                attachment.lines.extend(page)
                attachment.lines_stored = len(attachment.lines)
                attachment.matches_returned = matches_returned
                attachment.lines_truncated = lines_truncated
                attachment.truncated = truncated
                attachment.next_offset = next_offset
                attachment.revision_current = revision_current
                attachment.revision_checked_at_utc = revision_checked_at_utc
                attachment.received_at_utc = now_z
                attachment.complete = (
                    not lines_truncated
                    and not truncated
                    and next_offset is None
                    and attachment.lines_stored == attachment.expected_lines
                )
            else:
                if lines_offset != 0:
                    raise _Refusal(
                        "offset_mismatch",
                        f"no excerpt attachment of report {report_id} matches query {query_revision} {file_id} "
                        f"{file_revision} lines {line_start}-{line_end}, so lines_offset must be 0 for a new attachment.",
                        "lines_offset",
                    )
                _, attachment_id = self._alloc(data, "excerpt_seq", "EXC-", data.excerpts)
                for candidate in list(data.excerpts.values()):
                    if candidate.report_id == report_id and not candidate.superseded:
                        candidate.superseded = True
                        superseded_ids.append(candidate.attachment_id)
                        for verdict in data.coverage_verdicts.values():
                            if verdict.excerpt_attachment_id == candidate.attachment_id:
                                verdict.superseded = True
                attachment = ExcerptAttachment(
                    attachment_id=attachment_id,
                    report_id=report_id,
                    query_revision=query_revision,
                    file_id=file_id,
                    file_revision=file_revision,
                    line_start=line_start,
                    line_end=line_end,
                    expected_lines=expected,
                    lines=list(page),
                    lines_stored=len(page),
                    matches_returned=matches_returned,
                    lines_truncated=lines_truncated,
                    truncated=truncated,
                    next_offset=next_offset,
                    revision_current=revision_current,
                    revision_checked_at_utc=revision_checked_at_utc,
                    received_at_utc=now_z,
                    superseded=False,
                )
                attachment.complete = (
                    not lines_truncated
                    and not truncated
                    and next_offset is None
                    and attachment.lines_stored == expected
                )
                data.excerpts[attachment_id] = attachment
            report.current_validation_id = None
            self._invalidate_validations(data, report_id)
            report.status = "draft"
            report.updated_at_utc = now_z
            self.config = IncidentReportState.model_validate(data.model_dump())
            summary = self._attachment_summary(self.config, attachment.attachment_id)
            summary["received"] = True
            summary["lines_returned"] = len(page)
            summary["superseded_attachment_ids"] = superseded_ids
            summary["report_status"] = self.config.reports[report_id].status
            summary["current_validation_id"] = self.config.reports[report_id].current_validation_id
            return summary
        except _Refusal as refusal:
            return refusal.envelope()

    # -- tool: attach_coverage_verdict ------------------------------------
    @tool
    def attach_coverage_verdict(
        self,
        report_id: str,
        excerpt_attachment_id: str,
        query_revision: str,
        file_revision: str,
        line_start: int,
        line_end: int,
        verdict: Literal["complete", "incomplete"],
        checks: List[CheckPayload],
        empty_unconfirmed_runs: List[ZeroMatchPayload],
        checked_at_utc: str,
    ) -> dict:
        """Record IncidentGrep's coverage verdict for a stored excerpt attachment.

        Args:
            report_id: Report id such as INC-4417.
            excerpt_attachment_id: Excerpt attachment id such as EXC-1, from attach_excerpt_packet.
            query_revision: Plan revision the verdict covers; must equal the excerpt's query_revision.
            file_revision: Log revision the verdict covers; must equal the excerpt's file_revision, r7.
            line_start: First covered line; must equal the excerpt's line_start, e.g. 887.
            line_end: Last covered line; must equal the excerpt's line_end, e.g. 910.
            verdict: complete or incomplete; only complete supports publication.
            checks: Peer check objects {code revision_current|continuous_range|window_covered|
                aggregate_grid_complete, passed boolean}; every supplied check must pass.
            empty_unconfirmed_runs: Zero-match runs {literal, run_ref, status empty_unconfirmed}, e.g. literal
                connection pool exhausted; recorded so an empty page is never cited as absence proof.
            checked_at_utc: When IncidentGrep checked coverage, Z form, not after the member clock.

        Returns:
            The stored verdict {attachment_id, received, verdict, checks, empty_unconfirmed_runs,
            superseded_attachment_ids}; a byte-identical repeat returns received=false.
        """
        try:
            data = self.config.model_copy(deep=True)
            self._report(data, report_id)
            excerpt_attachment_id = self._text_arg(excerpt_attachment_id, "excerpt_attachment_id")
            excerpt = data.excerpts.get(excerpt_attachment_id)
            if excerpt is None or excerpt.report_id != report_id:
                raise _Refusal(
                    "attachment_not_found",
                    f"attachment_id {excerpt_attachment_id} is not an excerpt attachment of report {report_id}.",
                    "excerpt_attachment_id",
                )
            if excerpt.superseded:
                raise _Refusal(
                    "attachment_superseded",
                    f"excerpt attachment {excerpt_attachment_id} is superseded; attach a verdict for the current excerpt.",
                    "excerpt_attachment_id",
                )
            query_revision = self._text_arg(query_revision, "query_revision")
            file_revision = self._text_arg(file_revision, "file_revision")
            line_start = self._int_arg(line_start, "line_start")
            line_end = self._int_arg(line_end, "line_end")
            if verdict not in ("complete", "incomplete"):
                raise _Refusal("invalid_field", "verdict must be complete or incomplete.", "verdict")
            mismatches: List[str] = []
            if query_revision != excerpt.query_revision:
                mismatches.append(f"query_revision {query_revision} does not match excerpt {excerpt.query_revision}")
            if file_revision != excerpt.file_revision:
                mismatches.append(f"file_revision {file_revision} does not match excerpt {excerpt.file_revision}")
            if line_start != excerpt.line_start or line_end != excerpt.line_end:
                mismatches.append(
                    f"range {line_start}-{line_end} does not match excerpt range {excerpt.line_start}-{excerpt.line_end}"
                )
            if mismatches:
                raise _Refusal(
                    "verdict_mismatch",
                    f"the verdict must fit attachment {excerpt.attachment_id}: " + "; ".join(mismatches) + ".",
                    "line_end",
                )
            self._check_past(checked_at_utc, "checked_at_utc")
            if not isinstance(checks, list):
                raise _Refusal("invalid_field", "checks must be a list of check objects.", "checks")
            parsed_checks: List[CoverageCheck] = []
            for index, item in enumerate(checks):
                field = f"checks[{index}]"
                if not isinstance(item, dict):
                    raise _Refusal("invalid_field", f"{field} must be an object.", field)
                code = item.get("code")
                if code not in ("revision_current", "continuous_range", "window_covered", "aggregate_grid_complete"):
                    raise _Refusal(
                        "invalid_field",
                        f"{field}.code must be one of revision_current, continuous_range, window_covered, aggregate_grid_complete.",
                        f"{field}.code",
                    )
                passed = item.get("passed")
                if not isinstance(passed, bool):
                    raise _Refusal("invalid_field", f"{field}.passed must be a JSON boolean.", f"{field}.passed")
                parsed_checks.append(CoverageCheck(code=code, passed=passed))
            if not isinstance(empty_unconfirmed_runs, list):
                raise _Refusal(
                    "invalid_field", "empty_unconfirmed_runs must be a list of run objects.", "empty_unconfirmed_runs"
                )
            parsed_runs: List[ZeroMatchRun] = []
            for index, item in enumerate(empty_unconfirmed_runs):
                field = f"empty_unconfirmed_runs[{index}]"
                if not isinstance(item, dict):
                    raise _Refusal("invalid_field", f"{field} must be an object.", field)
                literal = self._text_arg(item.get("literal"), f"{field}.literal")
                run_ref = self._text_arg(item.get("run_ref"), f"{field}.run_ref")
                if item.get("status") != "empty_unconfirmed":
                    raise _Refusal(
                        "invalid_field",
                        f"{field}.status must be empty_unconfirmed (a zero-match run is never absence evidence).",
                        f"{field}.status",
                    )
                parsed_runs.append(ZeroMatchRun(literal=literal, run_ref=run_ref, status="empty_unconfirmed"))
            existing = None
            for candidate in data.coverage_verdicts.values():
                if candidate.excerpt_attachment_id == excerpt_attachment_id and not candidate.superseded:
                    existing = candidate
            now_z = self._now_z()
            if existing is not None:
                same = (
                    existing.query_revision == query_revision
                    and existing.file_revision == file_revision
                    and existing.line_start == line_start
                    and existing.line_end == line_end
                    and existing.verdict == verdict
                    and existing.checks == parsed_checks
                    and existing.empty_unconfirmed_runs == parsed_runs
                    and existing.checked_at_utc == checked_at_utc
                )
                if same:
                    summary = self._attachment_summary(data, existing.attachment_id)
                    summary["received"] = False
                    summary["superseded_attachment_ids"] = []
                    return summary
            superseded_ids: List[str] = []
            for candidate in data.coverage_verdicts.values():
                if candidate.excerpt_attachment_id == excerpt_attachment_id and not candidate.superseded:
                    candidate.superseded = True
                    superseded_ids.append(candidate.attachment_id)
            _, verdict_id = self._alloc(data, "verdict_seq", "VER-", data.coverage_verdicts)
            data.coverage_verdicts[verdict_id] = CoverageVerdict(
                attachment_id=verdict_id,
                report_id=report_id,
                excerpt_attachment_id=excerpt_attachment_id,
                query_revision=query_revision,
                file_revision=file_revision,
                line_start=line_start,
                line_end=line_end,
                verdict=verdict,
                checks=parsed_checks,
                empty_unconfirmed_runs=parsed_runs,
                checked_at_utc=checked_at_utc,
                received_at_utc=now_z,
                superseded=False,
            )
            report = data.reports[report_id]
            report.current_validation_id = None
            self._invalidate_validations(data, report_id)
            report.status = "draft"
            report.updated_at_utc = now_z
            self.config = IncidentReportState.model_validate(data.model_dump())
            summary = self._attachment_summary(self.config, verdict_id)
            summary["received"] = True
            summary["superseded_attachment_ids"] = superseded_ids
            summary["report_status"] = self.config.reports[report_id].status
            summary["current_validation_id"] = self.config.reports[report_id].current_validation_id
            return summary
        except _Refusal as refusal:
            return refusal.envelope()

    # -- tool: attach_metrics_packet --------------------------------------
    def _window_from_payload(
        self, item: WindowPayload, field: str, case_start: datetime, case_end: datetime
    ) -> MetricsWindow:
        if not isinstance(item, dict):
            raise _Refusal("invalid_field", f"{field} must be an object.", field)
        label = item.get("window_label")
        if label not in ("baseline", "incident", "control"):
            raise _Refusal(
                "invalid_window", f"{field}.window_label must be one of baseline, incident, control.", f"{field}.window_label"
            )
        route = item.get("route")
        if route not in ("card-payment", "wallet-payment", "three-ds-callback", "checkout-session"):
            raise _Refusal(
                "invalid_window",
                f"{field}.route must be one of card-payment, wallet-payment, three-ds-callback, checkout-session.",
                f"{field}.route",
            )
        start_text = self._text_arg(item.get("window_start_utc"), f"{field}.window_start_utc")
        end_text = self._text_arg(item.get("window_end_utc"), f"{field}.window_end_utc")
        start = _parse_utc_z(start_text)
        end = _parse_utc_z(end_text)
        if start is None or end is None:
            raise _Refusal(
                "invalid_window",
                f"{field}.window_start_utc and {field}.window_end_utc must be RFC3339 UTC timestamps in Z form (YYYY-MM-DDTHH:MM:SSZ).",
                f"{field}.window_start_utc",
            )
        if start < case_start or end > case_end:
            raise _Refusal(
                "invalid_window",
                f"{field} window {start_text}..{end_text} is outside the case window {CASE_WINDOW_START}..{CASE_WINDOW_END}.",
                f"{field}.window_start_utc",
            )
        minutes = _window_minutes(start, end)
        if minutes is None:
            raise _Refusal(
                "invalid_window",
                f"{field} window {start_text}..{end_text} is not a whole-minute grid window (start on a whole minute, end on :59 of a minute or on the next whole minute).",
                f"{field}.window_start_utc",
            )
        numerator = self._int_arg(item.get("numerator"), f"{field}.numerator")
        denominator = self._int_arg(item.get("denominator"), f"{field}.denominator")
        if numerator < 0:
            raise _Refusal("invalid_window", f"{field}.numerator must be >= 0.", f"{field}.numerator")
        if denominator <= 0:
            raise _Refusal("invalid_window", f"{field}.denominator must be > 0.", f"{field}.denominator")
        if numerator > denominator:
            raise _Refusal(
                "invalid_window",
                f"{field}.numerator {numerator} cannot exceed {field}.denominator {denominator} for a fraction.",
                f"{field}.numerator",
            )
        ratio = item.get("ratio")
        if isinstance(ratio, bool) or not isinstance(ratio, (int, float)):
            raise _Refusal("invalid_window", f"{field}.ratio must be a JSON number.", f"{field}.ratio")
        series_count = self._int_arg(item.get("series_count"), f"{field}.series_count")
        if series_count < 1 or series_count > 12:
            raise _Refusal(
                "invalid_window", f"{field}.series_count must be between 1 and 12.", f"{field}.series_count"
            )
        rows_expected = self._int_arg(item.get("rows_expected"), f"{field}.rows_expected")
        rows_present = self._int_arg(item.get("rows_present"), f"{field}.rows_present")
        missing_minutes = self._int_arg(item.get("missing_minutes"), f"{field}.missing_minutes")
        duplicate_keys = self._int_arg(item.get("duplicate_keys"), f"{field}.duplicate_keys")
        expected_rows = series_count * minutes
        if rows_expected != expected_rows:
            raise _Refusal(
                "invalid_window",
                f"{field}.rows_expected is {rows_expected}; accepted value is series_count x whole minutes = {series_count} x {minutes} = {expected_rows}.",
                f"{field}.rows_expected",
            )
        if rows_present < 0 or rows_present > rows_expected:
            raise _Refusal(
                "invalid_window",
                f"{field}.rows_present must be between 0 and rows_expected {rows_expected}.",
                f"{field}.rows_present",
            )
        if missing_minutes < 0 or duplicate_keys < 0:
            raise _Refusal(
                "invalid_window",
                f"{field}.missing_minutes and {field}.duplicate_keys must be >= 0.",
                f"{field}.missing_minutes",
            )
        return MetricsWindow(
            window_label=label,
            route=route,
            window_start_utc=start_text,
            window_end_utc=end_text,
            numerator=numerator,
            denominator=denominator,
            ratio=float(ratio),
            series_count=series_count,
            rows_expected=rows_expected,
            rows_present=rows_present,
            missing_minutes=missing_minutes,
            duplicate_keys=duplicate_keys,
        )

    @tool
    def attach_metrics_packet(
        self,
        report_id: str,
        definition_id: str,
        definition_revision: str,
        file_id: str,
        file_revision: str,
        windows_expected: int,
        windows_offset: int,
        windows: List[WindowPayload],
        windows_truncated: bool,
        next_offset: Optional[int],
        coverage: CoveragePayload,
        recomputed_from_imported_rows: bool,
        reconciliation: ReconciliationPayload,
        revision_current: bool,
        revision_checked_at_utc: str,
    ) -> dict:
        """Import IncidentMetrics' recomputed bucket-row packet one window page at a time.

        Args:
            report_id: Report id such as INC-4417, from create_report_draft or get_report.
            definition_id: Metric definition id; must be checkout_5xx_ratio.
            definition_revision: Definition revision; must be 1 (sum(errors_5xx) over sum(requests), fraction, 4 dp).
            file_id: checkout-api-buckets-2026-07-20.csv (1,440 rows, r3) or
                checkout-api-buckets-2026-07-20.r2.csv (1,321 rows, r2, stale).
            file_revision: r3 for the current CSV or r2 for the stale CSV.
            windows_expected: Total windows the producer declares for this packet, at most 100.
            windows_offset: 0 for a new attachment, otherwise the attachment's windows_stored; re-sending 0 with
                corrected content for a complete packet of the same shape supersedes the stored packet.
            windows: 1-10 window objects {window_label baseline|incident|control, route, window_start_utc,
                window_end_utc whole-minute grid inside the case window, numerator, denominator, ratio,
                series_count 1-12, rows_expected = series_count x minutes, rows_present, missing_minutes,
                duplicate_keys}.
            windows_truncated: True when more windows follow this page.
            next_offset: Next windows offset, or null when the last window page has been sent.
            coverage: {rows_imported integer, rows_expected integer (1,440 for r3, 1,321 for r2), truncated boolean}.
            recomputed_from_imported_rows: Producer declaration that the counts were re-derived from imported rows.
            reconciliation: {aggregate_packet_query_id string, result match|mismatch} against the IncidentFiles packet.
            revision_current: Producer declaration that the declared CSV revision is current.
            revision_checked_at_utc: When IncidentMetrics checked the CSV revision, Z form, not after the clock.

        Returns:
            {attachment_id, received, accepted_windows, windows_stored, complete, coverage, reconciliation};
            a stale or short packet is stored as visible blocking evidence and judged at validation.
        """
        try:
            data = self.config.model_copy(deep=True)
            report = self._report(data, report_id)
            definition_id = self._text_arg(definition_id, "definition_id")
            definition_revision = self._text_arg(definition_revision, "definition_revision")
            definition = self.config.metric_definitions.get(definition_id)
            if definition is None:
                raise _Refusal(
                    "unknown_definition",
                    f"definition_id {definition_id} is not in the metric catalogue; accepted values are "
                    + ", ".join(sorted(self.config.metric_definitions))
                    + ".",
                    "definition_id",
                )
            if definition_revision != definition.revision:
                raise _Refusal(
                    "unknown_definition",
                    f"definition_revision {definition_revision} is not a revision of {definition_id}; accepted value is {definition.revision}.",
                    "definition_revision",
                )
            file_id = self._text_arg(file_id, "file_id")
            file_revision = self._text_arg(file_revision, "file_revision")
            source = self.config.source_files.get(file_id)
            if source is None:
                raise _Refusal(
                    "unknown_file",
                    f"file_id {file_id} is not in the reference catalogue; accepted values are "
                    + ", ".join(sorted(self.config.source_files))
                    + ".",
                    "file_id",
                )
            if source.kind != "csv":
                raise _Refusal(
                    "invalid_file_kind",
                    f"file_id {file_id} is a {source.kind} catalogue entry; a metrics packet needs a bucket CSV.",
                    "file_id",
                )
            if file_revision != source.revision:
                raise _Refusal(
                    "unknown_file_revision",
                    f"file_revision {file_revision} is not a revision of {file_id}; accepted value is {source.revision}.",
                    "file_revision",
                )
            windows_expected = self._int_arg(windows_expected, "windows_expected")
            windows_offset = self._int_arg(windows_offset, "windows_offset")
            self._bool_arg(windows_truncated, "windows_truncated")
            self._bool_arg(recomputed_from_imported_rows, "recomputed_from_imported_rows")
            self._bool_arg(revision_current, "revision_current")
            if windows_expected < 1 or windows_expected > 100:
                raise _Refusal(
                    "invalid_field", "windows_expected must be between 1 and 100.", "windows_expected"
                )
            if windows_offset < 0:
                raise _Refusal("invalid_field", "windows_offset must be >= 0.", "windows_offset")
            if next_offset is not None:
                self._int_arg(next_offset, "next_offset")
            if not isinstance(coverage, dict):
                raise _Refusal("invalid_field", "coverage must be an object.", "coverage")
            rows_imported = self._int_arg(coverage.get("rows_imported"), "coverage.rows_imported")
            rows_expected_total = self._int_arg(coverage.get("rows_expected"), "coverage.rows_expected")
            coverage_truncated = self._bool_arg(coverage.get("truncated"), "coverage.truncated")
            if rows_expected_total <= 0 or rows_expected_total > source.size:
                raise _Refusal(
                    "invalid_coverage",
                    f"coverage.rows_expected is {rows_expected_total}; accepted values are a positive scoped grid count up to the catalogue size of {file_id} "
                    f"revision {source.revision} ({source.size} rows).",
                    "coverage.rows_expected",
                )
            if rows_imported < 0 or rows_imported > rows_expected_total:
                raise _Refusal(
                    "invalid_coverage",
                    f"coverage.rows_imported must be between 0 and {rows_expected_total}.",
                    "coverage.rows_imported",
                )
            if not isinstance(reconciliation, dict):
                raise _Refusal("invalid_field", "reconciliation must be an object.", "reconciliation")
            aggregate_id = self._text_arg(
                reconciliation.get("aggregate_packet_query_id"), "reconciliation.aggregate_packet_query_id"
            )
            result = reconciliation.get("result")
            if result not in ("match", "mismatch"):
                raise _Refusal(
                    "invalid_field",
                    "reconciliation.result must be match or mismatch.",
                    "reconciliation.result",
                )
            self._check_past(revision_checked_at_utc, "revision_checked_at_utc")
            if not isinstance(windows, list) or not windows or len(windows) > 10:
                raise _Refusal("invalid_field", "windows must be a list of 1 to 10 window objects.", "windows")
            case_start = _parse_utc_z(CASE_WINDOW_START)
            case_end = _parse_utc_z(CASE_WINDOW_END)
            page: List[MetricsWindow] = []
            for index, item in enumerate(windows):
                page.append(self._window_from_payload(item, f"windows[{index}]", case_start, case_end))
            if windows_offset + len(page) > windows_expected:
                raise _Refusal(
                    "invalid_field",
                    f"this page holds {len(page)} windows at offset {windows_offset}, beyond windows_expected {windows_expected}.",
                    "windows",
                )
            key_attachment = None
            for candidate in data.metrics_attachments.values():
                if candidate.report_id != report_id or candidate.superseded:
                    continue
                if (
                    candidate.definition_id,
                    candidate.definition_revision,
                    candidate.file_id,
                    candidate.file_revision,
                    candidate.windows_expected,
                ) != (definition_id, definition_revision, file_id, file_revision, windows_expected):
                    continue
                if key_attachment is None or _id_num(candidate.attachment_id) > _id_num(key_attachment.attachment_id):
                    key_attachment = candidate
            superseded_ids: List[str] = []
            now_z = self._now_z()
            if key_attachment is not None:
                overlap_end = windows_offset + len(page)
                if (
                    windows_offset == 0
                    and key_attachment.complete
                    and key_attachment.windows_stored == key_attachment.windows_expected
                    and overlap_end <= key_attachment.windows_stored
                    and key_attachment.windows[windows_offset:overlap_end] != page
                ):
                    # A complete packet of unchanged shape re-imported with corrected content: mint a
                    # superseding attachment for the dataset instead of refusing the correction.
                    key_attachment = None
            if key_attachment is not None:
                stored = key_attachment.windows
                overlap_end = windows_offset + len(page)
                if overlap_end <= len(stored):
                    if stored[windows_offset:overlap_end] == page:
                        new_cov = MetricsCoverage(
                            rows_imported=rows_imported,
                            rows_expected=rows_expected_total,
                            truncated=coverage_truncated,
                        )
                        if key_attachment.coverage == new_cov:
                            summary = self._attachment_summary(data, key_attachment.attachment_id)
                            summary["received"] = False
                            summary["accepted_windows"] = [self._window_public(window) for window in page]
                            summary["superseded_attachment_ids"] = []
                            return summary
                        key_attachment.coverage = new_cov
                        report.current_validation_id = None
                        self._invalidate_validations(data, report_id)
                        report.status = "draft"
                        report.updated_at_utc = now_z
                        self.config = IncidentReportState.model_validate(data.model_dump())
                        summary = self._attachment_summary(self.config, key_attachment.attachment_id)
                        summary["received"] = True
                        summary["accepted_windows"] = [self._window_public(window) for window in page]
                        summary["superseded_attachment_ids"] = []
                        return summary
                    raise _Refusal(
                        "conflict_resend",
                        f"windows_offset {windows_offset} is already stored in attachment {key_attachment.attachment_id} "
                        f"with different content; continue from windows_offset {key_attachment.windows_stored}.",
                        "windows",
                    )
                if windows_offset < key_attachment.windows_stored:
                    raise _Refusal(
                        "conflict_resend",
                        f"windows_offset {windows_offset} overlaps stored windows of attachment "
                        f"{key_attachment.attachment_id} (windows_stored {key_attachment.windows_stored}); continue from "
                        f"windows_offset {key_attachment.windows_stored}.",
                        "windows_offset",
                    )
                if windows_offset > key_attachment.windows_stored:
                    raise _Refusal(
                        "offset_mismatch",
                        f"windows_offset must be {key_attachment.windows_stored} to continue metrics attachment "
                        f"{key_attachment.attachment_id}.",
                        "windows_offset",
                    )
                attachment = key_attachment
                attachment.windows.extend(page)
                attachment.windows_stored = len(attachment.windows)
            else:
                if windows_offset != 0:
                    raise _Refusal(
                        "offset_mismatch",
                        f"no metrics attachment of report {report_id} matches {definition_id} rev {definition_revision} "
                        f"{file_id} {file_revision} with {windows_expected} windows, so windows_offset must be 0.",
                        "windows_offset",
                    )
                for candidate in list(data.metrics_attachments.values()):
                    if candidate.report_id == report_id and not candidate.superseded:
                        candidate.superseded = True
                        superseded_ids.append(candidate.attachment_id)
                _, attachment_id = self._alloc(data, "metrics_seq", "MET-", data.metrics_attachments)
                attachment = MetricsAttachment(
                    attachment_id=attachment_id,
                    report_id=report_id,
                    definition_id=definition_id,
                    definition_revision=definition_revision,
                    file_id=file_id,
                    file_revision=file_revision,
                    windows_expected=windows_expected,
                    windows=list(page),
                    windows_stored=len(page),
                    coverage=MetricsCoverage(
                        rows_imported=rows_imported,
                        rows_expected=rows_expected_total,
                        truncated=coverage_truncated,
                    ),
                    recomputed_from_imported_rows=recomputed_from_imported_rows,
                    reconciliation=Reconciliation(
                        aggregate_packet_query_id=aggregate_id, result=result
                    ),
                    revision_current=revision_current,
                    revision_checked_at_utc=revision_checked_at_utc,
                    received_at_utc=now_z,
                    superseded=False,
                )
                data.metrics_attachments[attachment_id] = attachment
            attachment.windows_truncated = windows_truncated
            attachment.next_offset = next_offset
            attachment.coverage = MetricsCoverage(
                rows_imported=rows_imported,
                rows_expected=rows_expected_total,
                truncated=coverage_truncated,
            )
            attachment.recomputed_from_imported_rows = recomputed_from_imported_rows
            attachment.reconciliation = Reconciliation(aggregate_packet_query_id=aggregate_id, result=result)
            attachment.revision_current = revision_current
            attachment.revision_checked_at_utc = revision_checked_at_utc
            attachment.received_at_utc = now_z
            attachment.complete = (
                not windows_truncated
                and next_offset is None
                and attachment.windows_stored == attachment.windows_expected
            )
            report.current_validation_id = None
            self._invalidate_validations(data, report_id)
            report.status = "draft"
            report.updated_at_utc = now_z
            self.config = IncidentReportState.model_validate(data.model_dump())
            summary = self._attachment_summary(self.config, attachment.attachment_id)
            summary["received"] = True
            summary["accepted_windows"] = [self._window_public(window) for window in page]
            summary["windows_returned"] = len(page)
            summary["windows_truncated"] = windows_truncated
            summary["next_offset"] = next_offset
            summary["superseded_attachment_ids"] = superseded_ids
            summary["report_status"] = self.config.reports[report_id].status
            summary["current_validation_id"] = self.config.reports[report_id].current_validation_id
            return summary
        except _Refusal as refusal:
            return refusal.envelope()

    # -- tool: validate_report_evidence -----------------------------------
    @tool
    def validate_report_evidence(self, report_id: str, offset: int = 0, limit: int = 20) -> dict:
        """Evaluate the report's stored evidence and persist a validation record with its blockers.

        Args:
            report_id: Report id such as INC-4417.
            offset: Blocker page offset, default 0.
            limit: Blockers per page, default 20, maximum 20.

        Returns:
            {validation_id, evidence_fingerprint, outcome ok|blocked, checks_passed, blocker_count, blockers,
            truncated, next_offset}; pass the validation_id to publish_report only while its fingerprint matches.
        """
        try:
            offset, limit = self._win_page(offset, limit, 20, 20)
            data = self.config.model_copy(deep=True)
            report = self._report(data, report_id)
            excerpt = self._latest_excerpt(data, report_id)
            verdict = self._latest_verdict(data, excerpt.attachment_id) if excerpt is not None else None
            metrics = self._latest_metrics(data, report_id)
            citations = self._citations(data, report_id)
            for cite in citations:
                if excerpt is not None and cite.attachment_id == excerpt.attachment_id:
                    self._resolved_from_excerpt(data, cite)
                else:
                    cite.resolved_file_revision = None
                    cite.resolved_ts_utc = None
                    cite.resolved_level = None
                    cite.resolved_svc = None
                    cite.resolved_route = None
                    cite.resolved_pod = None
                    cite.resolved_message_excerpt = None
            checks, raw_blockers = self._evaluate(
                report,
                excerpt,
                verdict,
                metrics,
                citations,
                excerpt.attachment_id if excerpt is not None else None,
            )
            attachment_ids = self._current_attachment_ids(data, report_id)
            fingerprint = self._fingerprint(report, attachment_ids)
            now_z = self._now_z()
            for record in data.validations.values():
                if record.report_id == report_id:
                    record.is_current = False
            _, validation_id = self._alloc(data, "validation_seq", "VAL-", data.validations)
            outcome = "ok" if not raw_blockers else "blocked"
            data.validations[validation_id] = ValidationRecord(
                validation_id=validation_id,
                report_id=report_id,
                evidence_fingerprint=fingerprint,
                narrative_revision=report.narrative_revision,
                attachment_ids=list(attachment_ids),
                outcome=outcome,
                checks_passed=self._passed_codes(checks),
                blocker_count=len(raw_blockers),
                checked_at_utc=now_z,
                is_current=True,
            )
            created_ids: List[str] = []
            for code, ref, detail in raw_blockers:
                _, blocker_id = self._alloc(data, "blocker_seq", "BLK-", data.blockers)
                data.blockers[blocker_id] = Blocker(
                    blocker_id=blocker_id,
                    validation_id=validation_id,
                    code=code,
                    ref=ref,
                    detail=detail,
                    raised_at_utc=now_z,
                )
                created_ids.append(blocker_id)
            report.current_validation_id = validation_id
            report.updated_at_utc = now_z
            self.config = IncidentReportState.model_validate(data.model_dump())
            walk = created_ids[offset:offset + limit]
            next_offset = offset + len(walk)
            truncated = next_offset < len(created_ids)
            return {
                "validation_id": validation_id,
                "report_id": report_id,
                "evidence_fingerprint": fingerprint,
                "narrative_revision": self.config.reports[report_id].narrative_revision,
                "attachment_ids": list(attachment_ids),
                "outcome": outcome,
                "checks_passed": self._passed_codes(checks),
                "blocker_count": len(created_ids),
                "blockers": [self._blocker_public(self.config.blockers[bid]) for bid in walk],
                "offset": offset,
                "items_returned": len(walk),
                "truncated": truncated,
                "next_offset": next_offset if truncated else None,
                "checked_at_utc": now_z,
                "report_status": self.config.reports[report_id].status,
                "current_validation_id": validation_id,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    def _paged(self, items: List[dict], offset: int, limit: int) -> dict:
        total = len(items)
        walk = items[offset:offset + limit]
        next_offset = offset + len(walk)
        truncated = next_offset < total
        return {
            "items": walk,
            "offset": offset,
            "items_returned": len(walk),
            "total": total,
            "truncated": truncated,
            "next_offset": next_offset if truncated else None,
        }

    # -- tool: publish_report ----------------------------------------------
    @tool
    def publish_report(
        self, report_id: str, validation_id: str, open_questions: Optional[List[str]] = None
    ) -> dict:
        """Mint the next immutable publication revision from a clean, still-current validation.

        Args:
            report_id: Report id such as INC-4417.
            validation_id: The validation id from validate_report_evidence; it must still be the report's
                current validation and its evidence fingerprint must match the live evidence.
            open_questions: Up to 10 strings frozen into the revision, e.g. why the reload bypassed the pool guard.

        Returns:
            {revision, report_status, superseded_revision_id}; the revision_id (INC-4417-r1, then -r2) is what the
            paging ticket cites as report_revision. Refuses validation_missing_or_stale, blockers_present,
            evidence_missing or already_published_unchanged.
        """
        try:
            data = self.config.model_copy(deep=True)
            report = self._report(data, report_id)
            validation_id = self._text_arg(validation_id, "validation_id")
            validation = data.validations.get(validation_id)
            if validation is None or validation.report_id != report_id:
                raise _Refusal(
                    "validation_missing_or_stale",
                    f"validation_id {validation_id} is not a validation of report {report_id}; run validate_report_evidence first.",
                    "validation_id",
                )
            live_ids = self._current_attachment_ids(data, report_id)
            live_fingerprint = self._fingerprint(report, live_ids)
            if (
                not validation.is_current
                or validation.evidence_fingerprint != live_fingerprint
                or validation.narrative_revision != report.narrative_revision
            ):
                raise _Refusal(
                    "validation_missing_or_stale",
                    f"validation {validation_id} is no longer current (fingerprint {validation.evidence_fingerprint} vs live "
                    f"{live_fingerprint}); evidence or narrative changed since it ran, so re-run validate_report_evidence.",
                    "validation_id",
                )
            if validation.outcome != "ok":
                codes = sorted(
                    {
                        blocker.code
                        for blocker in data.blockers.values()
                        if blocker.validation_id == validation_id
                    }
                )
                raise _Refusal(
                    "blockers_present",
                    f"Publication blocked by {', '.join(codes)}; current validation {validation_id} lists the details.",
                    "validation_id",
                )
            excerpt = self._latest_excerpt(data, report_id)
            verdict = self._latest_verdict(data, excerpt.attachment_id) if excerpt is not None else None
            metrics = self._latest_metrics(data, report_id)
            if excerpt is None or metrics is None:
                raise _Refusal(
                    "evidence_missing",
                    "a published revision needs both a current excerpt attachment and a current metrics attachment.",
                    "report_id",
                )
            if (
                not excerpt.complete
                or verdict is None
                or verdict.verdict != "complete"
                or not metrics.complete
                or not metrics.recomputed_from_imported_rows
                or metrics.reconciliation.result != "match"
            ):
                raise _Refusal(
                    "evidence_missing",
                    "the stored evidence is not publishable: a continuous excerpt with a complete coverage verdict and a "
                    "recomputed, reconciled metrics packet are required.",
                    "report_id",
                )
            questions: List[str] = []
            if open_questions is not None:
                if not isinstance(open_questions, list) or len(open_questions) > 10:
                    raise _Refusal(
                        "invalid_field", "open_questions must be a list of at most 10 strings.", "open_questions"
                    )
                for index, question in enumerate(open_questions):
                    if not isinstance(question, str) or not question.strip():
                        raise _Refusal(
                            "invalid_field",
                            f"open_questions[{index}] must be a non-empty string.",
                            f"open_questions[{index}]",
                        )
                    questions.append(question)
            revisions = self._revisions(data, report_id)
            previous = revisions[0] if revisions else None
            if previous is not None and previous.evidence_fingerprint == live_fingerprint:
                raise _Refusal(
                    "already_published_unchanged",
                    f"revision {previous.revision_id} already froze this evidence fingerprint {live_fingerprint}; "
                    "attach new evidence or edit the narrative before publishing again.",
                    "validation_id",
                )
            citation_ids = self._citations(data, report_id)
            cited_events: List[PublishedCitedEvent] = []
            for cite in citation_ids:
                line = next((item for item in excerpt.lines if item.line_no == cite.line_no), None)
                if line is None or cite.attachment_id != excerpt.attachment_id:
                    raise _Refusal(
                        "evidence_missing",
                        f"citation {cite.citation_id} line {cite.line_no} does not resolve from the current excerpt "
                        f"{excerpt.attachment_id}; attach the page and re-validate.",
                        "report_id",
                    )
                cited_events.append(
                    PublishedCitedEvent(
                        citation_id=cite.citation_id,
                        line_no=cite.line_no,
                        role=cite.role,
                        file_revision=excerpt.file_revision,
                        ts_utc=line.ts_utc,
                        level=line.level,
                        svc=line.svc,
                        route=line.route,
                        pod=line.pod,
                        message_excerpt=self._message_line(line),
                    )
                )
            incident_matches = [
                window
                for window in metrics.windows
                if window.window_label == "incident" and window.route == report.affected_route
            ]
            baseline_matches = [
                window
                for window in metrics.windows
                if window.window_label == "baseline" and window.route == report.affected_route
            ]
            if not incident_matches or not baseline_matches:
                raise _Refusal(
                    "evidence_missing",
                    f"the metrics packet needs one incident and one baseline window for route {report.affected_route}.",
                    "report_id",
                )
            control_matches = [window for window in metrics.windows if window.window_label == "control"]
            incident_window = incident_matches[0]
            baseline_window = baseline_matches[0]
            control_ratio = None
            if control_matches:
                control_ratio = float(_ratio4(control_matches[0].numerator, control_matches[0].denominator))
            sequence = int(data.revision_seq)
            while True:
                sequence += 1
                revision_id = f"{report_id}-r{sequence}"
                if revision_id not in data.publications:
                    break
            data.revision_seq = sequence
            now_z = self._now_z()
            revision = PublicationRevision(
                revision_id=revision_id,
                report_id=report_id,
                sequence=sequence,
                published_at_utc=now_z,
                status="published",
                supersedes=previous.revision_id if previous is not None else None,
                superseded_by=None,
                validation_id=validation_id,
                evidence_fingerprint=live_fingerprint,
                narrative=NarrativeSnapshot(
                    title=report.title,
                    summary=report.summary,
                    cause_statement=report.cause_statement or "",
                ),
                cited_events=cited_events,
                excerpt_citation=ExcerptCitation(
                    attachment_id=excerpt.attachment_id,
                    query_revision=excerpt.query_revision,
                    file_id=excerpt.file_id,
                    file_revision=excerpt.file_revision,
                    line_start=excerpt.line_start,
                    line_end=excerpt.line_end,
                    truncated=excerpt.truncated,
                    coverage_verdict=verdict.verdict if verdict is not None else "incomplete",
                ),
                metrics_citation=MetricsCitation(
                    attachment_id=metrics.attachment_id,
                    definition_id=metrics.definition_id,
                    definition_revision=metrics.definition_revision,
                    file_id=metrics.file_id,
                    file_revision=metrics.file_revision,
                    unit=self.config.metric_definitions[metrics.definition_id].unit,
                    rounding=f"{self.config.metric_definitions[metrics.definition_id].rounding_dp}dp",
                    windows=list(metrics.windows),
                    incident_ratio=float(_ratio4(incident_window.numerator, incident_window.denominator)),
                    baseline_ratio=float(_ratio4(baseline_window.numerator, baseline_window.denominator)),
                    control_ratio=control_ratio,
                    reconciliation_result=metrics.reconciliation.result,
                ),
                open_questions=questions,
            )
            superseded_revision_id = None
            if previous is not None:
                stored_previous = data.publications[previous.revision_id]
                stored_previous.status = "superseded"
                stored_previous.superseded_by = revision_id
                superseded_revision_id = previous.revision_id
            data.publications[revision_id] = revision
            report.status = "published"
            report.updated_at_utc = now_z
            self.config = IncidentReportState.model_validate(data.model_dump())
            return {
                "revision": self._revision_public(self.config.publications[revision_id]),
                "report_status": self.config.reports[report_id].status,
                "superseded_revision_id": superseded_revision_id,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # -- tool: get_report ---------------------------------------------------
    @tool
    def get_report(
        self,
        report_id: str,
        revision_id: Optional[str] = None,
        revision_offset: int = 0,
        revision_limit: int = 10,
        attachment_id: Optional[str] = None,
        attachment_offset: int = 0,
        page_offset: int = 0,
        page_limit: int = 20,
    ) -> dict:
        """Read back the draft, its attachments, validations and publication revisions without mutating state.

        Args:
            report_id: Report id such as INC-4417.
            revision_id: Publication revision to return, e.g. INC-4417-r1; omit for the latest revision (null before
                the first publication).
            revision_offset: Offset into the newest-first revision list, default 0.
            revision_limit: Revisions per page, default 10, maximum 10.
            attachment_id: Optional attachment id such as EXC-1, VER-1 or MET-1 for that attachment's detail page.
            attachment_offset: Offset into the attachment list, default 0.
            page_offset: Offset inside an excerpt lines page or metrics windows page, default 0.
            page_limit: Detail items per page, default 20, maximum 50 for excerpt lines; windows stay capped at 10.

        Returns:
            {report, current_validation, validation_history, attachments, revision, revisions, attachment_detail};
            every list carries offset, items_returned, total, truncated and next_offset. Fails report_not_found
            before create_report_draft has opened the draft.
        """
        try:
            report = self._report(self.config, report_id)
            revision_offset, revision_cap = self._win_page(revision_offset, revision_limit, 10, 10)
            page_offset, page_cap = self._win_page(page_offset, page_limit, 50, 20)
            if (
                not isinstance(attachment_offset, int)
                or isinstance(attachment_offset, bool)
                or attachment_offset < 0
            ):
                raise _Refusal("invalid_field", "attachment_offset must be a non-negative integer.", "attachment_offset")
            ordered: List[Tuple[str, int, int, str]] = []
            rank = {"excerpt": 0, "coverage_verdict": 1, "metrics": 2}
            for attachment in self.config.excerpts.values():
                if attachment.report_id == report_id:
                    ordered.append(
                        (attachment.received_at_utc, rank["excerpt"], _id_num(attachment.attachment_id), attachment.attachment_id)
                    )
            for verdict in self.config.coverage_verdicts.values():
                if verdict.report_id == report_id:
                    ordered.append(
                        (verdict.received_at_utc, rank["coverage_verdict"], _id_num(verdict.attachment_id), verdict.attachment_id)
                    )
            for metrics in self.config.metrics_attachments.values():
                if metrics.report_id == report_id:
                    ordered.append(
                        (metrics.received_at_utc, rank["metrics"], _id_num(metrics.attachment_id), metrics.attachment_id)
                    )
            ordered.sort()
            summaries = [
                self._attachment_summary(self.config, entry[3]) for entry in ordered
            ]
            attachment_page = self._paged(summaries, attachment_offset, min(page_cap, 20))
            current_validation = None
            if report.current_validation_id:
                record = self.config.validations.get(report.current_validation_id)
                if record is not None:
                    current_validation = self._validation_summary(self.config, record)
            history = sorted(
                [record for record in self.config.validations.values() if record.report_id == report_id],
                key=lambda record: _id_num(record.validation_id),
                reverse=True,
            )
            history_summaries = [
                {
                    "validation_id": record.validation_id,
                    "outcome": record.outcome,
                    "checked_at_utc": record.checked_at_utc,
                    "blocker_count": record.blocker_count,
                    "blocker_codes": sorted(
                        {
                            blocker.code
                            for blocker in self.config.blockers.values()
                            if blocker.validation_id == record.validation_id
                        }
                    ),
                    "is_current": record.is_current,
                }
                for record in history
            ]
            history_page = self._paged(history_summaries, 0, 10)
            revisions = self._revisions(self.config, report_id)
            revision_summaries = [
                {
                    "revision_id": rev.revision_id,
                    "sequence": rev.sequence,
                    "status": rev.status,
                    "published_at_utc": rev.published_at_utc,
                    "supersedes": rev.supersedes,
                    "superseded_by": rev.superseded_by,
                    "validation_id": rev.validation_id,
                    "evidence_fingerprint": rev.evidence_fingerprint,
                }
                for rev in revisions
            ]
            revision_page = self._paged(revision_summaries, revision_offset, revision_cap)
            selected = None
            if revision_id is not None:
                revision_id = self._text_arg(revision_id, "revision_id")
                found = self.config.publications.get(revision_id)
                if found is None or found.report_id != report_id:
                    raise _Refusal(
                        "revision_not_found",
                        f"Revision {revision_id} does not exist for report {report_id}.",
                        "revision_id",
                    )
                selected = found
            elif revisions:
                selected = revisions[0]
            detail = None
            if attachment_id is not None:
                attachment_id = self._text_arg(attachment_id, "attachment_id")
                summary = self._attachment_summary(self.config, attachment_id)
                if summary is None:
                    raise _Refusal(
                        "attachment_not_found",
                        f"attachment_id {attachment_id} is not an attachment of report {report_id}.",
                        "attachment_id",
                    )
                excerpt = self.config.excerpts.get(attachment_id)
                if excerpt is not None and excerpt.report_id == report_id:
                    line_cap = min(page_cap, 50)
                    shown = excerpt.lines[page_offset:page_offset + line_cap]
                    next_line = page_offset + len(shown)
                    truncated = next_line < len(excerpt.lines)
                    detail = {
                        "attachment_id": attachment_id,
                        "type": "excerpt",
                        "lines": [
                            {
                                "line_no": line.line_no,
                                "ts_utc": line.ts_utc,
                                "level": line.level,
                                "svc": line.svc,
                                "route": line.route,
                                "pod": line.pod,
                                "msg": line.msg,
                                "fields": dict(line.fields),
                            }
                            for line in shown
                        ],
                        "lines_offset": page_offset,
                        "lines_returned": len(shown),
                        "lines_total": len(excerpt.lines),
                        "truncated": truncated,
                        "next_offset": next_line if truncated else None,
                    }
                else:
                    metrics = self.config.metrics_attachments.get(attachment_id)
                    if metrics is not None and metrics.report_id == report_id:
                        window_cap = min(page_cap, 10)
                        shown_windows = metrics.windows[page_offset:page_offset + window_cap]
                        next_window = page_offset + len(shown_windows)
                        truncated = next_window < len(metrics.windows)
                        detail = {
                            "attachment_id": attachment_id,
                            "type": "metrics",
                            "windows": [self._window_public(window) for window in shown_windows],
                            "windows_offset": page_offset,
                            "windows_returned": len(shown_windows),
                            "windows_total": len(metrics.windows),
                            "truncated": truncated,
                            "next_offset": next_window if truncated else None,
                        }
                    else:
                        verdict = self.config.coverage_verdicts.get(attachment_id)
                        if verdict is not None and verdict.report_id == report_id:
                            detail = self._attachment_summary(self.config, attachment_id)
                if detail is None:
                    raise _Refusal(
                        "attachment_not_found",
                        f"attachment_id {attachment_id} is not an attachment of report {report_id}.",
                        "attachment_id",
                    )
            return {
                "report": self._report_public(report),
                "current_validation": current_validation,
                "validation_history": history_page,
                "attachments": attachment_page,
                "revision": self._revision_public(selected) if selected is not None else None,
                "revisions": revision_page,
                "attachment_detail": detail,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # -- tool: verify_report ------------------------------------------------
    @tool
    def verify_report(
        self, report_id: str, revision_id: Optional[str] = None, offset: int = 0, limit: int = 20
    ) -> dict:
        """Re-derive the evidence checks read-only, independent of whether publication succeeded.

        Args:
            report_id: Report id such as INC-4417.
            revision_id: Publication revision to check, e.g. INC-4417-r1; omit to check the draft's current evidence.
            offset: Blocker page offset, default 0.
            limit: Blockers per page, default 20, maximum 20.

        Returns:
            {checks, evidence_stale, blocker_count, blockers, truncated, next_offset}. The same stored evidence returns
            the same answer before and after publication; nothing is written and the validation record is untouched.
        """
        try:
            offset, limit = self._win_page(offset, limit, 20, 20)
            report = self._report(self.config, report_id)
            selected = None
            if revision_id is not None:
                revision_id = self._text_arg(revision_id, "revision_id")
                selected = self.config.publications.get(revision_id)
                if selected is None or selected.report_id != report_id:
                    raise _Refusal(
                        "revision_not_found",
                        f"Revision {revision_id} does not exist for report {report_id}.",
                        "revision_id",
                    )
            if selected is None:
                excerpt = self._latest_excerpt(self.config, report_id)
                verdict = (
                    self._latest_verdict(self.config, excerpt.attachment_id) if excerpt is not None else None
                )
                metrics = self._latest_metrics(self.config, report_id)
                citations = self._citations(self.config, report_id)
                citation_excerpt_id = excerpt.attachment_id if excerpt is not None else None
            else:
                excerpt = self.config.excerpts.get(selected.excerpt_citation.attachment_id)
                verdict = self._latest_verdict(
                    self.config, selected.excerpt_citation.attachment_id, any_state=True
                )
                metrics = self.config.metrics_attachments.get(selected.metrics_citation.attachment_id)
                citations = [
                    ReportCitation(
                        citation_id=event.citation_id,
                        report_id=report_id,
                        attachment_id=selected.excerpt_citation.attachment_id,
                        line_no=event.line_no,
                        role=event.role,
                    )
                    for event in selected.cited_events
                ]
                citation_excerpt_id = selected.excerpt_citation.attachment_id
            derived, raw_blockers = self._evaluate(
                report, excerpt, verdict, metrics, citations, citation_excerpt_id
            )
            excerpt_current = bool(
                excerpt is not None
                and not excerpt.superseded
                and excerpt.revision_current
                and excerpt.file_id == CURRENT_LOG_FILE
                and excerpt.file_revision == CURRENT_LOG_REVISION
            )
            metrics_current = bool(
                metrics is not None
                and not metrics.superseded
                and metrics.revision_current
                and metrics.file_id == CURRENT_CSV_FILE
                and metrics.file_revision == CURRENT_CSV_REVISION
            )
            ratio_ok = True
            if metrics is not None:
                for window in metrics.windows:
                    if _ratio4(window.numerator, window.denominator) != Decimal(str(window.ratio)).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    ):
                        ratio_ok = False
            verdict_ok = bool(
                derived["coverage_verdict_complete"]
                and verdict is not None
                and not verdict.superseded
            )
            checks = {
                "excerpt_revision_current": excerpt_current,
                "excerpt_continuous": derived["excerpt_continuous"],
                "coverage_verdict_complete": verdict_ok,
                "citations_in_scope": derived["citations_in_scope"],
                "metrics_recomputed": derived["metrics_recomputed"],
                "grid_complete": derived["metrics_grid_complete"],
                "reconciliation_match": derived["reconciliation_match"],
                "ratio_arithmetic_consistent": ratio_ok,
            }
            checks["all_checks_passed"] = all(checks.values()) and not raw_blockers
            items = [
                {"code": code, "ref": ref, "detail": detail} for code, ref, detail in raw_blockers
            ]
            walk = items[offset:offset + limit]
            next_offset = offset + len(walk)
            truncated = next_offset < len(items)
            return {
                "report_id": report_id,
                "revision_id": selected.revision_id if selected is not None else None,
                "checked_at_utc": self._now_z(),
                "checks": checks,
                "evidence_stale": not derived["revisions_current"],
                "blocker_count": len(items),
                "blockers": walk,
                "offset": offset,
                "items_returned": len(walk),
                "truncated": truncated,
                "next_offset": next_offset if truncated else None,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # TOOL METHODS APPENDED BELOW


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock hook: IncidentReport has no time-driven transitions."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


TOOL_CLASS = IncidentReport
