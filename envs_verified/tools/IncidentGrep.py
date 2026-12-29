"""IncidentGrep: saved search plans and evidence-coverage control for the INC-4417 desk.

IncidentGrep owns revisioned investigation queries, bounded search-page metadata,
excerpt and aggregate coverage checks, and the coverage verdict handed to
IncidentReport.  It never holds log lines, CSV rows or metric ratios.
"""

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Set, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Reference data (shared LogSliceOps facts)
# --------------------------------------------------------------------------- #

CASE_INCIDENT = "INC-4417"
CASE_SERVICE = "checkout-api"
CASE_REGION = "prod-eu-west-1"
CASE_AFFECTED_ROUTE = "card-payment"
CASE_FROM = "2026-07-20T11:00:00Z"
CASE_TO = "2026-07-20T13:00:00Z"

LOG_FILE_ID = "checkout-api-2026-07-20.log"
CURRENT_CSV_FILE_ID = "checkout-api-buckets-2026-07-20.csv"
STALE_CSV_FILE_ID = "checkout-api-buckets-2026-07-20.r2.csv"

LEVELS: List[str] = ["INFO", "WARN", "ERROR"]
ROUTES: List[str] = [
    "card-payment",
    "wallet-payment",
    "three-ds-callback",
    "checkout-session",
]
PODS: List[str] = [
    "checkout-api-6f9c",
    "checkout-api-7b2d",
    "checkout-api-8d41",
]
FILTER_KEYS: List[str] = ["svc", "level", "route", "pod"]

GREP_MATCH_PAGE_CAP = 50
EXCERPT_LINE_CAP = 100
AGGREGATE_ROWS_REQUIRED = 240
AGGREGATE_SERIES_REQUIRED = 12

INCIDENT_WINDOW = ("2026-07-20T12:20:00Z", "2026-07-20T12:39:59Z")
BASELINE_WINDOW = ("2026-07-20T11:00:00Z", "2026-07-20T11:19:59Z")

COVERAGE_RULE = (
    "Page each active run until truncated=false; "
    "truncated=true never supports an absence claim."
)

LEVEL = Literal["INFO", "WARN", "ERROR"]
Route = Literal[
    "card-payment",
    "wallet-payment",
    "three-ds-callback",
    "checkout-session",
]
Pod = Literal[
    "checkout-api-6f9c",
    "checkout-api-7b2d",
    "checkout-api-8d41",
]
Severity = Literal["P1", "P2", "P3"]
TicketState = Literal["open", "acknowledged", "resolved", "suppressed"]
RunStatus = Literal["planned", "open", "covered", "empty_unconfirmed", "superseded"]
VerdictStatus = Literal["ready_for_report", "blocked"]
WindowKind = Literal["incident", "baseline"]
CheckStatus = Literal["pass", "fail", "warn"]

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

WireScalar = Union[str, int, float, bool, None]
WireLine = Dict[str, Union[str, int, float, bool, None]]
WireValue = Union[WireScalar, List[WireScalar], WireLine, List[WireLine]]


class ToolRefusal(Exception):
    """Internal control-flow exception carrying the public refusal envelope."""

    def __init__(self, code: str, message: str, field: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> Dict[str, Dict[str, str]]:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant with an explicit offset; naive or partial text fails."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text[-1] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    try:
        return parsed.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        return None


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _unique(values: List[str]) -> List[str]:
    ordered: List[str] = []
    for value in values:
        if value not in ordered:
            ordered.append(value)
    return ordered


# --------------------------------------------------------------------------- #
# Entities
# --------------------------------------------------------------------------- #


class CaseRef(BaseModel):
    """Static reference for the single active reliability case."""

    incident_id: str = Field(default=CASE_INCIDENT, description="Active incident identifier.")
    service: str = Field(default=CASE_SERVICE, description="Active service.")
    region: str = Field(default=CASE_REGION, description="Active region.")
    affected_route: Route = Field(
        default=CASE_AFFECTED_ROUTE, description="Route implicated by the incident."
    )
    window_from_utc: str = Field(default=CASE_FROM, description="Inclusive case-window start.")
    window_to_utc: str = Field(default=CASE_TO, description="Inclusive case-window end.")


class FileCatalogEntry(BaseModel):
    """Reference entry for a file owned by IncidentFiles; no bytes are held here."""

    file_id: str = Field(description="Exact file identity used in packets.")
    file_kind: Literal["log", "bucket_csv"] = Field(description="log or bucket_csv.")
    known_revisions: List[str] = Field(
        default_factory=list, description="Known revision tokens for this file."
    )
    page_cap: int = Field(ge=1, description="Producer page cap for this file.")


def _default_catalog() -> Dict[str, FileCatalogEntry]:
    return {
        LOG_FILE_ID: FileCatalogEntry(
            file_id=LOG_FILE_ID,
            file_kind="log",
            known_revisions=["r7"],
            page_cap=GREP_MATCH_PAGE_CAP,
        ),
        CURRENT_CSV_FILE_ID: FileCatalogEntry(
            file_id=CURRENT_CSV_FILE_ID,
            file_kind="bucket_csv",
            known_revisions=["r3"],
            page_cap=200,
        ),
        STALE_CSV_FILE_ID: FileCatalogEntry(
            file_id=STALE_CSV_FILE_ID,
            file_kind="bucket_csv",
            known_revisions=["r2"],
            page_cap=200,
        ),
    }


class AlertHandoff(BaseModel):
    """Immutable snapshot of the peer paging ticket that justified a query."""

    ticket_id: str = Field(description="Peer ticket identifier, for example T-8841.")
    incident_id: str = Field(description="Incident named on the ticket at handoff time.")
    service: str = Field(description="Service named on the ticket at handoff time.")
    region: str = Field(description="Region named on the ticket at handoff time.")
    rule: str = Field(description="Alert rule, for example checkout-api-5xx-rate.")
    severity: Severity = Field(description="P1, P2 or P3.")
    fired_at: str = Field(description="ISO UTC fire time copied from the ticket.")
    state: TicketState = Field(description="Ticket state at handoff time.")
    assignee: Optional[str] = Field(default=None, description="Assignee string or null.")


class SearchRun(BaseModel):
    """One literal search inside a query revision, with its own page progress."""

    run_id: str = Field(description="Local run identifier such as RUN-3.")
    ordinal: int = Field(ge=1, description="One-based position of the literal in the plan.")
    literal: str = Field(description="Case-sensitive substring to search for.")
    query_revision: str = Field(description="Revision token the run belongs to.")
    field_filters: Dict[str, str] = Field(
        default_factory=dict, description="Resolved field filters copied from the query."
    )
    page_size: int = Field(ge=1, le=GREP_MATCH_PAGE_CAP, description="Matches per page, 1-50.")
    status: RunStatus = Field(default="planned", description="Run lifecycle status.")
    active: bool = Field(default=True, description="True only for the current query revision.")
    next_offset: int = Field(default=0, ge=0, description="Zero-based next scan offset.")
    matched_line_numbers: List[int] = Field(
        default_factory=list, description="Unique accepted matched line numbers."
    )
    warning_codes: List[str] = Field(default_factory=list, description="Non-blocking warnings.")
    created_at: str = Field(description="ISO UTC creation time.")


class SearchPageRecord(BaseModel):
    """Page metadata for one IncidentFiles page attempt; no line bodies are stored."""

    page_id: str = Field(description="Local page identifier such as P-3.")
    sequence: int = Field(ge=1, description="One-based attempt order inside the query.")
    query_revision: str = Field(description="Revision token echoed by the page packet.")
    run_id: str = Field(description="Run the page belongs to.")
    file_id: str = Field(description="File identity echoed by the page packet.")
    file_revision: str = Field(description="File revision echoed by the page packet.")
    offset: int = Field(description="Zero-based scan offset claimed by the page.")
    page_size: int = Field(description="Matches per page requested for the page.")
    line_start: int = Field(description="One-based first line of the scanned range.")
    line_end: int = Field(description="One-based inclusive last line of the scanned range.")
    matches_returned: int = Field(description="Matched lines claimed for the page.")
    next_offset: Optional[int] = Field(default=None, description="Next scan offset, null if terminal.")
    truncated: bool = Field(description="Producer truncation flag.")
    matched_line_numbers: List[int] = Field(
        default_factory=list, description="Unique matched line numbers on this page."
    )
    accepted: bool = Field(description="True only when every page check passed.")
    rejection_codes: List[str] = Field(
        default_factory=list, description="Stable validation codes; empty when accepted."
    )
    recorded_at: str = Field(description="ISO UTC time the attempt was recorded.")


class ExcerptCheck(BaseModel):
    """Validated reference to a bounded continuous log excerpt owned by IncidentFiles."""

    check_id: str = Field(description="Local identifier such as E-1.")
    attempt_seq: int = Field(default=0, ge=0, description="Monotonic attempt order for readback.")
    query_revision: str = Field(description="Revision token echoed by the excerpt packet.")
    file_id: str = Field(description="Log file identity.")
    file_revision: str = Field(description="Log revision echoed by the packet.")
    line_start: int = Field(description="One-based inclusive first line of the excerpt.")
    line_end: int = Field(description="One-based inclusive last line of the excerpt.")
    line_count: int = Field(default=0, description="Derived line_end - line_start + 1.")
    matched_line_numbers: List[int] = Field(
        default_factory=list, description="Matched line numbers contained in the range."
    )
    truncated: bool = Field(default=False, description="Must be false for an accepted excerpt.")
    scope_ok: bool = Field(default=False, description="Every line in window and on the case service.")
    has_error_card_payment: bool = Field(
        default=False, description="At least one ERROR line on route card-payment."
    )
    accepted: bool = Field(default=False, description="True only when every excerpt check passed.")
    rejection_codes: List[str] = Field(
        default_factory=list, description="Stable validation codes; empty when accepted."
    )
    checked_at: str = Field(description="ISO UTC time the attempt was checked.")


class AggregateGroup(BaseModel):
    """One pass-through route group from an aggregate packet; no ratio is stored."""

    group: Route = Field(description="Route value of the group.")
    numerator: int = Field(description="Pass-through numerator as supplied.")
    denominator: int = Field(description="Pass-through denominator as supplied.")


class AggregateCoverageCheck(BaseModel):
    """Coverage metadata and pass-through counts for one required bucket window."""

    check_id: str = Field(description="Local identifier such as A-1.")
    attempt_seq: int = Field(default=0, ge=0, description="Monotonic attempt order for readback.")
    query_revision: str = Field(description="Revision token echoed by the aggregate packet.")
    file_id: str = Field(description="Bucket CSV identity.")
    file_revision: str = Field(description="CSV revision echoed by the packet.")
    window_kind: Optional[WindowKind] = Field(
        default=None, description="incident, baseline, or null for another window."
    )
    group_by: str = Field(default="", description="Grouping field; route for the workflow.")
    bucket_from_utc: str = Field(default="", description="Inclusive whole-minute window start.")
    bucket_to_utc: str = Field(default="", description="Inclusive window end at 59 seconds.")
    series_count: int = Field(default=0, description="Route-pod series reported by the packet.")
    row_offset: int = Field(default=0, description="Row offset of the aggregate page.")
    row_limit: int = Field(default=0, description="Row limit of the aggregate page.")
    rows_returned: int = Field(default=0, description="Rows returned in the aggregate.")
    total_rows: int = Field(default=0, description="Total rows reported for the file revision.")
    groups: List[AggregateGroup] = Field(
        default_factory=list, description="Well-typed pass-through route groups."
    )
    accepted: bool = Field(default=False, description="True only when coverage shape passes.")
    rejection_codes: List[str] = Field(
        default_factory=list, description="Stable coverage codes; empty when accepted."
    )
    checked_at: str = Field(description="ISO UTC time the attempt was checked.")


class CheckResult(BaseModel):
    """One named coverage check with its outcome."""

    check: str = Field(description="Check name such as runs or event_excerpt.")
    status: CheckStatus = Field(description="pass, fail or warn.")
    detail: str = Field(description="Short human-readable statement.")


class EventExcerptRef(BaseModel):
    """Reference to the accepted event excerpt, never its lines."""

    check_id: str = Field(description="Excerpt check identifier.")
    file_id: str = Field(description="Log file identity.")
    file_revision: str = Field(description="Log revision of the accepted excerpt.")
    line_start: int = Field(description="One-based inclusive first line.")
    line_end: int = Field(description="One-based inclusive last line.")
    matched_line_numbers: List[int] = Field(
        default_factory=list, description="Matched line numbers inside the range."
    )


class AggregateRef(BaseModel):
    """Reference to an accepted aggregate coverage check."""

    check_id: str = Field(description="Aggregate check identifier.")
    window_kind: WindowKind = Field(description="incident or baseline.")
    file_id: str = Field(description="Bucket CSV identity.")
    file_revision: str = Field(description="CSV revision of the accepted packet.")
    rows_returned: int = Field(description="Rows returned by the aggregate page.")
    total_rows: int = Field(description="Total rows reported for the file revision.")
    series_count: int = Field(description="Series count reported by the packet.")


class EmptyRun(BaseModel):
    """Active terminal zero-match run; a warning, never absence evidence."""

    run_id: str = Field(description="Run identifier.")
    literal: str = Field(description="Literal that produced no matches.")
    status: str = Field(default="empty_unconfirmed", description="Always empty_unconfirmed.")


class CoverageVerdict(BaseModel):
    """Point-in-time evidence-coverage decision for one query revision."""

    verdict_id: str = Field(description="Local identifier such as V-1.")
    query_id: str = Field(description="Query assessed.")
    query_revision: str = Field(description="Current revision at assessment time.")
    current_file_revisions: Dict[str, str] = Field(
        default_factory=dict, description="Caller-supplied file identity to revision map."
    )
    status: VerdictStatus = Field(description="ready_for_report or blocked.")
    check_results: List[CheckResult] = Field(default_factory=list, description="Named checks.")
    blockers: List[str] = Field(default_factory=list, description="Blocking codes.")
    warnings: List[str] = Field(default_factory=list, description="Non-blocking codes.")
    event_excerpt_ref: Optional[EventExcerptRef] = Field(
        default=None, description="Accepted current excerpt reference, or null."
    )
    aggregate_refs: List[AggregateRef] = Field(
        default_factory=list, description="Accepted current aggregate references."
    )
    empty_runs: List[EmptyRun] = Field(
        default_factory=list, description="Active zero-match runs."
    )
    assessed_at: str = Field(description="ISO UTC assessment time.")


class InvestigationQuery(BaseModel):
    """Revisioned saved search plan for one incident."""

    query_id: str = Field(description="Local monotonic identifier such as Q-1.")
    query_revision: str = Field(description="Opaque token of the form query_id:integer.")
    revision_number: int = Field(ge=1, description="Integer part of query_revision.")
    title: str = Field(description="Human plan title.")
    incident_id: str = Field(description="Case identity pinned from the handoff.")
    service: str = Field(description="Service pinned from the handoff.")
    region: str = Field(description="Region pinned from the handoff.")
    window_from_utc: str = Field(description="Inclusive search-window start.")
    window_to_utc: str = Field(description="Inclusive search-window end.")
    field_filters: Dict[str, str] = Field(
        default_factory=dict, description="Allowed keys svc, level, route, pod."
    )
    page_size: int = Field(ge=1, le=GREP_MATCH_PAGE_CAP, description="Matches per grep page.")
    handoff: AlertHandoff = Field(description="Handoff snapshot accepted at revision 1.")
    created_at: str = Field(description="ISO UTC creation time.")
    updated_at: str = Field(description="ISO UTC time of the latest revision.")
    runs: List[SearchRun] = Field(default_factory=list, description="Runs, old revisions included.")
    page_records: List[SearchPageRecord] = Field(
        default_factory=list, description="Page attempt audit records."
    )
    excerpt_checks: List[ExcerptCheck] = Field(
        default_factory=list, description="Excerpt attempt audit records."
    )
    aggregate_checks: List[AggregateCoverageCheck] = Field(
        default_factory=list, description="Aggregate attempt audit records."
    )
    verdicts: List[CoverageVerdict] = Field(
        default_factory=list, description="Coverage verdict history."
    )


class IncidentGrepState(BaseModel):
    """Complete state of the IncidentGrep member."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00", description="Member clock, advanced by the runtime."
    )
    case_ref: CaseRef = Field(default_factory=CaseRef, description="Active case reference.")
    file_catalog: Dict[str, FileCatalogEntry] = Field(
        default_factory=_default_catalog, description="Peer file identities and page caps."
    )
    queries: Dict[str, InvestigationQuery] = Field(
        default_factory=dict, description="Saved investigation queries keyed by query_id."
    )
    query_seq: int = Field(default=0, ge=0, description="Last issued query number.")
    run_seq: int = Field(default=0, ge=0, description="Last issued run number.")
    page_seq: int = Field(default=0, ge=0, description="Last issued page number.")
    excerpt_seq: int = Field(default=0, ge=0, description="Last issued excerpt check number.")
    aggregate_seq: int = Field(default=0, ge=0, description="Last issued aggregate check number.")
    verdict_seq: int = Field(default=0, ge=0, description="Last issued verdict number.")
    evidence_seq: int = Field(default=0, ge=0, description="Last issued evidence attempt number.")


DATABASE_SCHEMA = [
    CaseRef,
    FileCatalogEntry,
    AlertHandoff,
    SearchRun,
    SearchPageRecord,
    ExcerptCheck,
    AggregateGroup,
    AggregateCoverageCheck,
    CheckResult,
    EventExcerptRef,
    AggregateRef,
    EmptyRun,
    CoverageVerdict,
    InvestigationQuery,
    IncidentGrepState,
]


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/case_ref",
        "/file_catalog",
        "/queries",
        "/query_seq",
        "/run_seq",
        "/page_seq",
        "/excerpt_seq",
        "/aggregate_seq",
        "/verdict_seq",
        "/evidence_seq",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check that Seed/Advance writes keep reference data fixed and query links coherent."""
    for key in ("case_ref", "file_catalog"):
        if before.get(key) != after.get(key):
            raise ValueError(
                f"/{key} is fixed reference data for {CASE_INCIDENT} and cannot be rewritten by {mode}."
            )
    counters = (
        "query_seq",
        "run_seq",
        "page_seq",
        "excerpt_seq",
        "aggregate_seq",
        "verdict_seq",
        "evidence_seq",
    )
    for key in counters:
        old = before.get(key, 0)
        new = after.get(key, 0)
        if not _is_int(new) or not _is_int(old) or new < old:
            raise ValueError(f"/{key} must be a non-decreasing integer; got {new!r} after {old!r}.")
    case_ref = after.get("case_ref") or {}
    queries = after.get("queries") or {}
    if not isinstance(queries, dict):
        raise ValueError("/queries must be an object keyed by query_id.")
    for query_id, query in queries.items():
        if not isinstance(query, dict):
            raise ValueError(f"/queries/{query_id} must be an object.")
        if query.get("query_id") != query_id:
            raise ValueError(
                f"/queries/{query_id}/query_id must be {query_id!r}; got {query.get('query_id')!r}."
            )
        if query.get("incident_id") != case_ref.get("incident_id"):
            raise ValueError(
                f"/queries/{query_id}/incident_id must be {case_ref.get('incident_id')!r}; "
                f"got {query.get('incident_id')!r}."
            )
        revision_number = query.get("revision_number")
        token = str(query.get("query_revision") or "")
        prefix = f"{query_id}:"
        suffix = token[len(prefix):] if token.startswith(prefix) else ""
        if not suffix.isdigit() or not _is_int(revision_number) or int(suffix) != revision_number:
            raise ValueError(
                f"/queries/{query_id}/query_revision must be {prefix}{revision_number}; got {token!r}."
            )
        for run in query.get("runs") or []:
            run_token = str(run.get("query_revision") or "")
            run_suffix = run_token[len(prefix):] if run_token.startswith(prefix) else ""
            if not run_suffix.isdigit():
                raise ValueError(
                    f"/queries/{query_id}/runs/{run.get('run_id')}/query_revision must be a token "
                    f"of {query_id}; got {run_token!r}."
                )
            if int(run_suffix) > revision_number:
                raise ValueError(
                    f"/queries/{query_id}/runs/{run.get('run_id')}/query_revision {run_token!r} "
                    f"is newer than the query revision {token!r}."
                )


class IncidentGrep:
    """On-call investigator's saved-query and evidence-coverage surface for INC-4417."""

    def __init__(self, config: dict):
        self.config = IncidentGrepState(**config)

    # ------------------------------------------------------------------ #
    # helpers
    # ------------------------------------------------------------------ #

    def _now(self) -> str:
        return self.config.current_time

    def _case_bounds(self) -> Tuple[datetime, datetime]:
        case = self.config.case_ref
        start = _parse_instant(case.window_from_utc)
        end = _parse_instant(case.window_to_utc)
        return start, end

    def _require_window(self, from_utc: str, to_utc: str) -> Tuple[str, str]:
        from_dt = _parse_instant(from_utc)
        if from_dt is None:
            raise ToolRefusal(
                "invalid_window",
                "from_utc must be an ISO-8601 timestamp with an explicit UTC offset.",
                "from_utc",
            )
        to_dt = _parse_instant(to_utc)
        if to_dt is None:
            raise ToolRefusal(
                "invalid_window",
                "to_utc must be an ISO-8601 timestamp with an explicit UTC offset.",
                "to_utc",
            )
        if from_dt >= to_dt:
            raise ToolRefusal("invalid_window", "from_utc must be earlier than to_utc.", "from_utc")
        case_from, case_to = self._case_bounds()
        if from_dt < case_from or to_dt > case_to:
            raise ToolRefusal(
                "window_outside_case",
                (
                    "The search window must stay inside the "
                    f"{CASE_INCIDENT} case window {CASE_FROM}-{CASE_TO}."
                ),
                "from_utc",
            )
        return from_utc, to_utc

    def _validate_filters(self, raw) -> Tuple[Dict[str, str], List[str]]:
        if not isinstance(raw, dict):
            raise ToolRefusal(
                "invalid_filter",
                "field_filters must be an object with allowed keys svc, level, route and pod.",
                "field_filters",
            )
        for key, value in raw.items():
            if not isinstance(key, str) or key not in FILTER_KEYS:
                raise ToolRefusal(
                    "invalid_filter_key",
                    f"Unsupported filter key {key!r}; allowed keys are svc, level, route and pod.",
                    "field_filters",
                )
            if not isinstance(value, str) or value == "":
                raise ToolRefusal(
                    "invalid_filter_value",
                    f"Filter {key} must be a non-empty string; values are exact and case-sensitive.",
                    f"field_filters.{key}",
                )
        svc = raw.get("svc", CASE_SERVICE)
        if svc != CASE_SERVICE:
            raise ToolRefusal(
                "service_filter_mismatch",
                f"svc is always pinned to {CASE_SERVICE} for this active-incident query.",
                "field_filters.svc",
            )
        warnings: List[str] = []
        if "level" in raw and raw["level"] not in LEVELS:
            warnings.append("filter_value_unrecognized")
        if "route" in raw and raw["route"] not in ROUTES:
            warnings.append("filter_value_unrecognized")
        if "pod" in raw and raw["pod"] not in PODS:
            warnings.append("filter_value_unrecognized")
        ordered: Dict[str, str] = {"svc": CASE_SERVICE}
        for key in FILTER_KEYS[1:]:
            if key in raw:
                ordered[key] = raw[key]
        return ordered, _unique(warnings)

    def _validate_literals(self, literals) -> List[str]:
        if not isinstance(literals, list) or not literals:
            raise ToolRefusal(
                "invalid_literal",
                "literals must be a non-empty array of case-sensitive substrings.",
                "literals",
            )
        cleaned: List[str] = []
        for literal in literals:
            if not isinstance(literal, str) or literal == "":
                raise ToolRefusal(
                    "invalid_literal",
                    "Every literal must be a non-empty string; literals are not trimmed or normalised.",
                    "literals",
                )
            if literal in cleaned:
                raise ToolRefusal(
                    "duplicate_literal",
                    f"Literal {literal!r} appears more than once in the plan.",
                    "literals",
                )
            cleaned.append(literal)
        if len(cleaned) > 20:
            raise ToolRefusal(
                "too_many_literals", "A plan holds at most 20 literals.", "literals"
            )
        return cleaned

    def _validate_page_size(self, page_size) -> int:
        if not _is_int(page_size) or page_size < 1 or page_size > GREP_MATCH_PAGE_CAP:
            raise ToolRefusal(
                "invalid_page_size",
                f"page_size must be an integer between 1 and {GREP_MATCH_PAGE_CAP}.",
                "page_size",
            )
        return page_size

    def _validate_pagination(self, offset, limit, field: str) -> None:
        if not _is_int(offset) or offset < 0:
            raise ToolRefusal(
                "invalid_pagination", f"{field}_offset must be a non-negative integer.", f"{field}_offset"
            )
        if not _is_int(limit) or limit < 1 or limit > 50:
            raise ToolRefusal(
                "invalid_pagination", f"{field}_limit must be an integer between 1 and 50.", f"{field}_limit"
            )

    def _query_or_refuse(self, query_id: str) -> InvestigationQuery:
        query = self.config.queries.get(query_id) if isinstance(query_id, str) else None
        if query is None:
            raise ToolRefusal(
                "query_not_found",
                "No investigation query exists with that identifier.",
                "query_id",
            )
        return query

    def _taken_run_ids(self) -> Set[str]:
        return {run.run_id for query in self.config.queries.values() for run in query.runs}

    def _taken_page_ids(self) -> Set[str]:
        return {
            record.page_id
            for query in self.config.queries.values()
            for record in query.page_records
        }

    def _taken_check_ids(self, prefix: str) -> Set[str]:
        taken: Set[str] = set()
        for query in self.config.queries.values():
            if prefix == "E-":
                for check in query.excerpt_checks:
                    taken.add(check.check_id)
            else:
                for check in query.aggregate_checks:
                    taken.add(check.check_id)
        return taken

    def _taken_verdict_ids(self) -> Set[str]:
        return {
            verdict.verdict_id
            for query in self.config.queries.values()
            for verdict in query.verdicts
        }

    def _peek_id(self, prefix: str, start: int, taken: Set[str]) -> Tuple[str, int]:
        number = start
        while True:
            number += 1
            candidate = f"{prefix}{number}"
            if candidate not in taken:
                return candidate, number

    def _build_runs(
        self,
        query_revision: str,
        literals: List[str],
        filters: Dict[str, str],
        page_size: int,
        warnings: List[str],
        now: str,
    ) -> Tuple[List[SearchRun], int]:
        taken = self._taken_run_ids()
        number = self.config.run_seq
        runs: List[SearchRun] = []
        for ordinal, literal in enumerate(literals, start=1):
            run_id, number = self._peek_id("RUN-", number, taken)
            taken.add(run_id)
            runs.append(
                SearchRun(
                    run_id=run_id,
                    ordinal=ordinal,
                    literal=literal,
                    query_revision=query_revision,
                    field_filters=dict(filters),
                    page_size=page_size,
                    status="planned",
                    active=True,
                    next_offset=0,
                    matched_line_numbers=[],
                    warning_codes=list(warnings),
                    created_at=now,
                )
            )
        return runs, number

    def _execution_request(self, query: InvestigationQuery, run: SearchRun):
        return {
            "query_revision": run.query_revision,
            "literal": run.literal,
            "field_filters": dict(run.field_filters),
            "from_utc": query.window_from_utc,
            "to_utc": query.window_to_utc,
            "page_size": run.page_size,
            "offset": run.next_offset,
        }

    def _run_payload(self, query: InvestigationQuery, run: SearchRun):
        return {
            "run_id": run.run_id,
            "ordinal": run.ordinal,
            "literal": run.literal,
            "query_revision": run.query_revision,
            "field_filters": dict(run.field_filters),
            "page_size": run.page_size,
            "status": run.status,
            "active": run.active,
            "next_offset": run.next_offset,
            "matched_line_numbers": list(run.matched_line_numbers),
            "warning_codes": list(run.warning_codes),
            "execution_request": (
                self._execution_request(query, run)
                if run.active and run.status in ("planned", "open")
                else None
            ),
        }

    def _page_payload(self, record: SearchPageRecord):
        return record.model_dump()

    def _excerpt_payload(self, check: ExcerptCheck):
        return check.model_dump()

    def _aggregate_payload(self, check: AggregateCoverageCheck):
        return check.model_dump()

    def _latest_verdict(self, query: InvestigationQuery) -> Optional[CoverageVerdict]:
        for verdict in reversed(query.verdicts):
            if verdict.query_revision == query.query_revision:
                return verdict
        return None

    def _latest_excerpt(self, query: InvestigationQuery) -> Optional[ExcerptCheck]:
        candidates = [
            check
            for check in query.excerpt_checks
            if check.query_revision == query.query_revision and check.accepted
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda check: check.attempt_seq)

    def _latest_excerpt_attempt(self, query: InvestigationQuery) -> Optional[ExcerptCheck]:
        candidates = [
            check for check in query.excerpt_checks if check.query_revision == query.query_revision
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda check: check.attempt_seq)

    def _latest_aggregate(
        self, query: InvestigationQuery, window_kind: str
    ) -> Optional[AggregateCoverageCheck]:
        candidates = [
            check
            for check in query.aggregate_checks
            if check.query_revision == query.query_revision
            and check.window_kind == window_kind
            and check.accepted
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda check: check.attempt_seq)

    def _latest_aggregate_attempt(
        self, query: InvestigationQuery, window_kind: str
    ) -> Optional[AggregateCoverageCheck]:
        candidates = [
            check
            for check in query.aggregate_checks
            if check.query_revision == query.query_revision and check.window_kind == window_kind
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda check: check.attempt_seq)

    def _active_runs(self, query: InvestigationQuery) -> List[SearchRun]:
        return [run for run in query.runs if run.active]

    # ------------------------------------------------------------------ #
    # tools
    # ------------------------------------------------------------------ #

    @tool
    def open_investigation_query(
        self,
        handoff: Dict[str, Optional[str]],
        title: str,
        from_utc: DateTimeStr,
        to_utc: DateTimeStr,
        field_filters: Dict[str, str],
        literals: List[str],
        page_size: int = 50,
    ) -> dict:
        """Create revision 1 of a saved search plan from a paging-ticket handoff.

        Accepts only an `open` or `acknowledged` ticket whose incident, service and
        region match the active INC-4417 case; the search window must lie inside
        the case window and `svc` is always pinned to checkout-api. Every literal
        becomes one ordered, still-unexecuted run; IncidentFiles executes them.

        Args:
            handoff: Ticket snapshot with keys ticket_id, incident_id, service,
                region, rule, severity (P1|P2|P3), fired_at (ISO 8601 UTC), state
                (open|acknowledged|resolved|suppressed) and assignee (string or null).
            title: Human plan title, for example `checkout-api pool change`.
            from_utc: Inclusive search-window start inside 2026-07-20T11:00:00Z-13:00:00Z.
            to_utc: Inclusive search-window end, after from_utc and inside the case window.
            field_filters: Exact case-sensitive filters; allowed keys svc, level,
                route, pod. Documented values are level INFO|WARN|ERROR, route
                card-payment|wallet-payment|three-ds-callback|checkout-session and
                pod checkout-api-6f9c|checkout-api-7b2d|checkout-api-8d41.
            literals: Ordered non-empty case-sensitive substrings, 1-20 unique values.
            page_size: Maximum matches per grep page, 1-50. Defaults to 50.

        Returns:
            The query id and revision token, the pinned case and handoff echo, the
            ordered runs each with its portable IncidentFiles execution request,
            the documented filter enums, file identities with page caps and the
            coverage rule. Refusals carry an `error` object and change nothing.
        """
        try:
            case = self.config.case_ref
            if not isinstance(handoff, dict):
                raise ToolRefusal(
                    "invalid_handoff",
                    "handoff must be an object carrying the ticket fields.",
                    "handoff",
                )
            for key in (
                "ticket_id",
                "incident_id",
                "service",
                "region",
                "rule",
                "severity",
                "fired_at",
                "state",
            ):
                if not isinstance(handoff.get(key), str):
                    raise ToolRefusal(
                        "invalid_handoff",
                        f"handoff.{key} must be a string copied from the paging ticket.",
                        f"handoff.{key}",
                    )
            assignee = handoff.get("assignee")
            if assignee is not None and not isinstance(assignee, str):
                raise ToolRefusal(
                    "invalid_handoff", "handoff.assignee must be a string or null.", "handoff.assignee"
                )
            if handoff["incident_id"] != case.incident_id:
                raise ToolRefusal(
                    "incident_mismatch",
                    f"handoff.incident_id must be {case.incident_id}; T-8834 belongs to INC-4402.",
                    "handoff.incident_id",
                )
            if handoff["service"] != case.service:
                raise ToolRefusal(
                    "service_mismatch",
                    f"handoff.service must be {case.service} for the active incident.",
                    "handoff.service",
                )
            if handoff["region"] != case.region:
                raise ToolRefusal(
                    "region_mismatch",
                    f"handoff.region must be {case.region} for the active incident.",
                    "handoff.region",
                )
            if handoff["state"] not in ("open", "acknowledged"):
                raise ToolRefusal(
                    "ticket_not_active",
                    "Only an open or acknowledged ticket can open an investigation query.",
                    "handoff.state",
                )
            if handoff["severity"] not in ("P1", "P2", "P3"):
                raise ToolRefusal(
                    "invalid_severity",
                    "handoff.severity must be P1, P2 or P3.",
                    "handoff.severity",
                )
            if _parse_instant(handoff["fired_at"]) is None:
                raise ToolRefusal(
                    "invalid_fired_at",
                    "handoff.fired_at must be an ISO-8601 UTC timestamp with an explicit offset.",
                    "handoff.fired_at",
                )
            if not isinstance(title, str):
                raise ToolRefusal("invalid_title", "title must be a string.", "title")
            window_from, window_to = self._require_window(from_utc, to_utc)
            resolved_page_size = self._validate_page_size(page_size)
            literal_list = self._validate_literals(literals)
            filters, warnings = self._validate_filters(field_filters)

            now = self._now()
            query_id, query_number = self._peek_id(
                "Q-", self.config.query_seq, set(self.config.queries.keys())
            )
            revision = f"{query_id}:1"
            snapshot = AlertHandoff(
                ticket_id=handoff["ticket_id"],
                incident_id=handoff["incident_id"],
                service=handoff["service"],
                region=handoff["region"],
                rule=handoff["rule"],
                severity=handoff["severity"],
                fired_at=handoff["fired_at"],
                state=handoff["state"],
                assignee=assignee,
            )
            runs, run_number = self._build_runs(
                revision, literal_list, filters, resolved_page_size, warnings, now
            )
            query = InvestigationQuery.model_validate(
                {
                    "query_id": query_id,
                    "query_revision": revision,
                    "revision_number": 1,
                    "title": title,
                    "incident_id": case.incident_id,
                    "service": case.service,
                    "region": case.region,
                    "window_from_utc": window_from,
                    "window_to_utc": window_to,
                    "field_filters": filters,
                    "page_size": resolved_page_size,
                    "handoff": snapshot.model_dump(),
                    "created_at": now,
                    "updated_at": now,
                    "runs": [run.model_dump() for run in runs],
                    "page_records": [],
                    "excerpt_checks": [],
                    "aggregate_checks": [],
                    "verdicts": [],
                }
            )
            self.config.queries[query_id] = query
            self.config.query_seq = query_number
            self.config.run_seq = run_number
            return {
                "query_id": query.query_id,
                "query_revision": query.query_revision,
                "revision_number": query.revision_number,
                "incident_id": query.incident_id,
                "title": query.title,
                "service": query.service,
                "region": query.region,
                "from_utc": query.window_from_utc,
                "to_utc": query.window_to_utc,
                "field_filters": dict(query.field_filters),
                "page_size": query.page_size,
                "case": {
                    "incident_id": case.incident_id,
                    "service": case.service,
                    "region": case.region,
                    "affected_route": case.affected_route,
                    "window_from_utc": case.window_from_utc,
                    "window_to_utc": case.window_to_utc,
                },
                "handoff": snapshot.model_dump(),
                "runs": [self._run_payload(query, run) for run in query.runs],
                "documented_filters": {
                    "level": list(LEVELS),
                    "route": list(ROUTES),
                    "pod": list(PODS),
                },
                "files": [
                    entry.model_dump() for entry in self.config.file_catalog.values()
                ],
                "coverage_rule": COVERAGE_RULE,
                "created_at": query.created_at,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def revise_investigation_query(
        self,
        query_id: str,
        expected_revision: str,
        title: Optional[str] = None,
        from_utc: Optional[DateTimeStr] = None,
        to_utc: Optional[DateTimeStr] = None,
        field_filters: Optional[Dict[str, str]] = None,
        page_size: Optional[int] = None,
        literals: Optional[List[str]] = None,
        add_literals: Optional[List[str]] = None,
    ) -> dict:
        """Create a new query revision, superseding the current runs and keeping old evidence as audit.

        The caller must echo the revision it last read; a mismatch refuses the
        whole change. Old pages, excerpt checks and aggregate checks stay readable
        but stop contributing to the current verdict, so evidence must be re-run
        or re-recorded under the new revision token.

        Args:
            query_id: Identifier returned by open_investigation_query.
            expected_revision: Current revision token the caller last read, such as Q-1:1.
            title: Replacement plan title.
            from_utc: Replacement inclusive search-window start inside the case window.
            to_utc: Replacement inclusive search-window end inside the case window.
            field_filters: Complete replacement filter object (svc, level, route, pod);
                svc is re-pinned to checkout-api.
            page_size: Replacement maximum matches per page, 1-50.
            literals: Complete replacement literal list, 1-20 unique non-empty strings.
            add_literals: Literals appended after the current list.

        Returns:
            The new revision token and number, the superseded run ids and the fresh
            planned runs with their execution requests. Refusals carry an `error`
            object and leave the query untouched.
        """
        try:
            query = self._query_or_refuse(query_id)
            if expected_revision != query.query_revision:
                raise ToolRefusal(
                    "revision_conflict",
                    (
                        f"expected_revision is not the current query revision "
                        f"{query.query_revision}."
                    ),
                    "expected_revision",
                )
            changes = (title, from_utc, to_utc, field_filters, page_size, literals, add_literals)
            if all(change is None for change in changes):
                raise ToolRefusal(
                    "no_changes",
                    (
                        "Supply at least one of title, from_utc, to_utc, field_filters, "
                        "page_size, literals or add_literals."
                    ),
                    "query_id",
                )
            if literals is not None and add_literals is not None:
                raise ToolRefusal(
                    "literal_mode_conflict",
                    "Supply either literals (full replacement) or add_literals, not both.",
                    "literals",
                )
            new_title = query.title if title is None else title
            if not isinstance(new_title, str):
                raise ToolRefusal("invalid_title", "title must be a string.", "title")
            new_from = query.window_from_utc if from_utc is None else from_utc
            new_to = query.window_to_utc if to_utc is None else to_utc
            new_from, new_to = self._require_window(new_from, new_to)
            new_page_size = (
                query.page_size if page_size is None else self._validate_page_size(page_size)
            )
            raw_filters = dict(query.field_filters) if field_filters is None else field_filters
            new_filters, warnings = self._validate_filters(raw_filters)

            current_literals = [
                run.literal
                for run in sorted(self._active_runs(query), key=lambda item: item.ordinal)
            ]
            if literals is not None:
                new_literals = self._validate_literals(literals)
            elif add_literals is not None:
                additions = self._validate_literals(add_literals)
                for literal in additions:
                    if literal in current_literals:
                        raise ToolRefusal(
                            "duplicate_literal",
                            f"Literal {literal!r} is already in the plan.",
                            "add_literals",
                        )
                new_literals = current_literals + additions
                if len(new_literals) > 20:
                    raise ToolRefusal(
                        "too_many_literals", "A plan holds at most 20 literals.", "add_literals"
                    )
            else:
                new_literals = list(current_literals)

            new_number = query.revision_number + 1
            new_revision = f"{query.query_id}:{new_number}"
            now = self._now()
            superseded: List[str] = []
            carried_runs: List[SearchRun] = []
            for run in query.runs:
                if run.active:
                    superseded.append(run.run_id)
                    carried_runs.append(
                        run.model_copy(update={"status": "superseded", "active": False})
                    )
                else:
                    carried_runs.append(run)
            fresh_runs, run_number = self._build_runs(
                new_revision, new_literals, new_filters, new_page_size, warnings, now
            )
            candidate = query.model_copy(
                update={
                    "query_revision": new_revision,
                    "revision_number": new_number,
                    "title": new_title,
                    "window_from_utc": new_from,
                    "window_to_utc": new_to,
                    "field_filters": new_filters,
                    "page_size": new_page_size,
                    "updated_at": now,
                    "runs": carried_runs + fresh_runs,
                }
            )
            revised = InvestigationQuery.model_validate(candidate.model_dump())
            self.config.queries[revised.query_id] = revised
            self.config.run_seq = run_number
            return {
                "query_id": revised.query_id,
                "query_revision": revised.query_revision,
                "revision_number": revised.revision_number,
                "title": revised.title,
                "from_utc": revised.window_from_utc,
                "to_utc": revised.window_to_utc,
                "field_filters": dict(revised.field_filters),
                "page_size": revised.page_size,
                "superseded_run_ids": superseded,
                "runs": [
                    self._run_payload(revised, run)
                    for run in revised.runs
                    if run.active
                ],
                "coverage_rule": COVERAGE_RULE,
                "updated_at": revised.updated_at,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def record_search_page(self, query_id: str, run_id: str, page: Dict[str, WireValue]) -> dict:
        """Validate one IncidentFiles grep-page packet and advance the run only when every rule passes.

        The packet is checked for the current query revision, offset chaining, the
        producer match cap, match counts, line range, duplicate lines, window and
        filter scope, and the truncation/next-offset contract. A rejected packet is
        kept as audit metadata and never mutates the run, and no match is ever
        invented by this tool.

        Args:
            query_id: Query that owns the run.
            run_id: Active run returned by open_investigation_query or revise_investigation_query.
            page: IncidentFiles page packet with keys query_revision, file_id,
                file_revision, offset (0-based), page_size, line_start (1-based),
                line_end (inclusive), matches_returned, next_offset (integer or
                null), truncated (boolean), total_lines (integer or null),
                matched_line_numbers (integers), and matched_lines (objects with
                line_number, ts_utc, level, svc, route, pod). Raw msg text is ignored.

        Returns:
            `accepted`, the stored page record with its rejection_codes, the run's
            compact status with next_offset and matched line numbers, and the next
            execution request to hand to IncidentFiles while the run stays open.
        """
        try:
            query = self._query_or_refuse(query_id)
            run: Optional[SearchRun] = None
            for candidate_run in query.runs:
                if candidate_run.run_id == run_id:
                    run = candidate_run
                    break
            if run is None:
                raise ToolRefusal(
                    "run_not_found",
                    "No run with that identifier belongs to the query.",
                    "run_id",
                )
            if not run.active:
                raise ToolRefusal(
                    "run_superseded",
                    "That run belongs to an older query revision and cannot accept pages.",
                    "run_id",
                )
            if not isinstance(page, dict):
                raise ToolRefusal(
                    "invalid_page",
                    "page must be an object as returned by IncidentFiles.",
                    "page",
                )
            page_revision = page.get("query_revision")
            file_id = page.get("file_id")
            file_revision = page.get("file_revision")
            offset = page.get("offset")
            page_size = page.get("page_size")
            line_start = page.get("line_start")
            line_end = page.get("line_end")
            matches_returned = page.get("matches_returned")
            next_offset = page.get("next_offset")
            truncated = page.get("truncated")
            total_lines = page.get("total_lines")
            matched_numbers = page.get("matched_line_numbers")
            matched_lines = page.get("matched_lines", [])
            for name, value in (
                ("query_revision", page_revision),
                ("file_id", file_id),
                ("file_revision", file_revision),
            ):
                if not isinstance(value, str):
                    raise ToolRefusal(
                        "invalid_page", f"page.{name} must be a string.", f"page.{name}"
                    )
            if not all(
                _is_int(value)
                for value in (offset, page_size, line_start, line_end, matches_returned)
            ):
                raise ToolRefusal(
                    "invalid_page",
                    (
                        "page.offset, page.page_size, page.line_start, page.line_end and "
                        "page.matches_returned must be integers."
                    ),
                    "page",
                )
            if next_offset is not None and not _is_int(next_offset):
                raise ToolRefusal(
                    "invalid_page", "page.next_offset must be an integer or null.", "page.next_offset"
                )
            if total_lines is not None and not _is_int(total_lines):
                raise ToolRefusal(
                    "invalid_page", "page.total_lines must be an integer or null.", "page.total_lines"
                )
            if not isinstance(truncated, bool):
                raise ToolRefusal(
                    "invalid_page", "page.truncated must be a boolean.", "page.truncated"
                )
            if not isinstance(matched_numbers, list) or not all(
                _is_int(item) for item in matched_numbers
            ):
                raise ToolRefusal(
                    "invalid_page",
                    "page.matched_line_numbers must be an array of integers.",
                    "page.matched_line_numbers",
                )
            if not isinstance(matched_lines, list):
                raise ToolRefusal(
                    "invalid_page",
                    "page.matched_lines must be an array of line objects.",
                    "page.matched_lines",
                )
            parsed_lines: List[Dict[str, Optional[str]]] = []
            for entry in matched_lines:
                if not isinstance(entry, dict):
                    raise ToolRefusal(
                        "invalid_page",
                        "Each entry of page.matched_lines must be an object.",
                        "page.matched_lines",
                    )
                number = entry.get("line_number")
                ts_utc = entry.get("ts_utc")
                level = entry.get("level")
                svc = entry.get("svc")
                route = entry.get("route")
                pod = entry.get("pod")
                if not _is_int(number):
                    raise ToolRefusal(
                        "invalid_page",
                        "matched_lines[].line_number must be an integer.",
                        "page.matched_lines",
                    )
                if not isinstance(ts_utc, str) or not isinstance(level, str) or not isinstance(svc, str):
                    raise ToolRefusal(
                        "invalid_page",
                        "matched_lines[].ts_utc, level and svc must be strings.",
                        "page.matched_lines",
                    )
                if route is not None and not isinstance(route, str):
                    raise ToolRefusal(
                        "invalid_page",
                        "matched_lines[].route must be a string or null.",
                        "page.matched_lines",
                    )
                if pod is not None and not isinstance(pod, str):
                    raise ToolRefusal(
                        "invalid_page",
                        "matched_lines[].pod must be a string or null.",
                        "page.matched_lines",
                    )
                parsed_lines.append(
                    {
                        "line_number": number,
                        "ts_utc": ts_utc,
                        "level": level,
                        "svc": svc,
                        "route": route,
                        "pod": pod,
                    }
                )

            codes: List[str] = []
            if page_revision != query.query_revision:
                codes.append("query_revision_mismatch")
            catalog_entry = self.config.file_catalog.get(file_id)
            if catalog_entry is None or catalog_entry.file_kind != "log":
                codes.append("unknown_file")
            if run.status in ("covered", "empty_unconfirmed"):
                codes.append("run_terminal")
            if offset != run.next_offset:
                codes.append("offset_gap")
            if line_start != offset + 1:
                codes.append("line_start_mismatch")
            if line_end < line_start or line_start < 1:
                codes.append("invalid_line_range")
            if page_size != run.page_size:
                codes.append("page_size_mismatch")
            if matches_returned > page_size or matches_returned > GREP_MATCH_PAGE_CAP:
                codes.append("page_cap_exceeded")
            if matches_returned != len(matched_numbers):
                codes.append("match_count_mismatch")
            if len(parsed_lines) != matches_returned:
                codes.append("match_count_mismatch")
            elif parsed_lines and [line["line_number"] for line in parsed_lines] != sorted(
                matched_numbers
            ):
                codes.append("match_count_mismatch")
            for number in matched_numbers:
                if number < line_start or number > line_end:
                    codes.append("line_out_of_range")
                    break
            if total_lines is not None and line_end > total_lines:
                codes.append("line_out_of_range")
            seen_numbers: List[int] = []
            for number in matched_numbers:
                if number in seen_numbers or number in run.matched_line_numbers:
                    codes.append("duplicate_line")
                    break
                seen_numbers.append(number)
            window_from_dt = _parse_instant(query.window_from_utc)
            window_to_dt = _parse_instant(query.window_to_utc)
            filters = run.field_filters
            for line in parsed_lines:
                ts_dt = _parse_instant(line["ts_utc"])
                if ts_dt is None or ts_dt < window_from_dt or ts_dt > window_to_dt:
                    codes.append("timestamps_out_of_window")
                route = line["route"]
                pod = line["pod"]
                if (
                    line["level"] not in LEVELS
                    or (route is not None and route not in ROUTES)
                    or (pod is not None and pod not in PODS)
                ):
                    codes.append("filter_mismatch")
                if "svc" in filters and line["svc"] != filters["svc"]:
                    codes.append("filter_mismatch")
                if "level" in filters and line["level"] != filters["level"]:
                    codes.append("filter_mismatch")
                if "route" in filters and route != filters["route"]:
                    codes.append("filter_mismatch")
                if "pod" in filters and pod != filters["pod"]:
                    codes.append("filter_mismatch")
            if truncated:
                if next_offset is None:
                    codes.append("truncated_without_next_offset")
                elif next_offset <= offset or next_offset != line_end:
                    codes.append("next_offset_mismatch")
            elif next_offset is not None:
                codes.append("next_offset_mismatch")
            codes = _unique(codes)

            now = self._now()
            page_id, page_number = self._peek_id("P-", self.config.page_seq, self._taken_page_ids())
            record = SearchPageRecord.model_validate(
                {
                    "page_id": page_id,
                    "sequence": len(query.page_records) + 1,
                    "query_revision": page_revision,
                    "run_id": run.run_id,
                    "file_id": file_id,
                    "file_revision": file_revision,
                    "offset": offset,
                    "page_size": page_size,
                    "line_start": line_start,
                    "line_end": line_end,
                    "matches_returned": matches_returned,
                    "next_offset": next_offset,
                    "truncated": truncated,
                    "matched_line_numbers": list(matched_numbers),
                    "accepted": not codes,
                    "rejection_codes": codes,
                    "recorded_at": now,
                }
            )
            query.page_records.append(record)
            self.config.page_seq = page_number
            if not codes:
                merged = list(run.matched_line_numbers)
                for number in matched_numbers:
                    if number not in merged:
                        merged.append(number)
                run.matched_line_numbers = sorted(merged)
                if truncated:
                    run.status = "open"
                    run.next_offset = next_offset
                else:
                    run.next_offset = line_end
                    if run.matched_line_numbers:
                        run.status = "covered"
                    else:
                        run.status = "empty_unconfirmed"
                        run.warning_codes = _unique(run.warning_codes + ["empty_unconfirmed"])
            return {
                "accepted": not codes,
                "page": self._page_payload(record),
                "run": {
                    "run_id": run.run_id,
                    "status": run.status,
                    "next_offset": run.next_offset,
                    "matched_line_numbers": list(run.matched_line_numbers),
                    "warning_codes": list(run.warning_codes),
                },
                "next_execution_request": (
                    self._execution_request(query, run)
                    if run.active and run.status in ("planned", "open")
                    else None
                ),
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def record_excerpt(self, query_id: str, excerpt: Dict[str, WireValue]) -> dict:
        """Validate and reference a bounded continuous log excerpt supplied by IncidentFiles.

        Only metadata is kept: file identity and revision, the line range, matched
        line numbers and validation flags. Every submitted attempt is recorded; a
        rejected attempt never replaces the effective excerpt for the revision.

        Args:
            query_id: Query receiving the excerpt reference.
            excerpt: IncidentFiles excerpt packet with keys file_id, file_revision,
                query_revision, line_start (1-based), line_end (inclusive), truncated
                (boolean), total_lines (integer or null), matched_line_numbers
                (integers), and lines (objects with line_number, ts_utc, level, svc,
                route, pod). At most 100 lines and a single continuous range.

        Returns:
            `accepted`, the stored excerpt check with scope_ok, line_count,
            has_error_card_payment and rejection_codes, plus the identifier of the
            effective accepted excerpt for the current revision (or null).
        """
        try:
            query = self._query_or_refuse(query_id)
            if not isinstance(excerpt, dict):
                raise ToolRefusal(
                    "invalid_excerpt",
                    "excerpt must be an object as returned by IncidentFiles.",
                    "excerpt",
                )
            file_id = excerpt.get("file_id")
            file_revision = excerpt.get("file_revision")
            query_revision = excerpt.get("query_revision")
            line_start = excerpt.get("line_start")
            line_end = excerpt.get("line_end")
            truncated = excerpt.get("truncated")
            total_lines = excerpt.get("total_lines")
            matched_numbers = excerpt.get("matched_line_numbers", [])
            lines_raw = excerpt.get("lines")
            for name, value in (
                ("file_id", file_id),
                ("file_revision", file_revision),
                ("query_revision", query_revision),
            ):
                if not isinstance(value, str):
                    raise ToolRefusal(
                        "invalid_excerpt", f"excerpt.{name} must be a string.", f"excerpt.{name}"
                    )
            if not _is_int(line_start) or not _is_int(line_end):
                raise ToolRefusal(
                    "invalid_excerpt",
                    "excerpt.line_start and excerpt.line_end must be integers.",
                    "excerpt.line_start",
                )
            if not isinstance(truncated, bool):
                raise ToolRefusal(
                    "invalid_excerpt", "excerpt.truncated must be a boolean.", "excerpt.truncated"
                )
            if total_lines is not None and not _is_int(total_lines):
                raise ToolRefusal(
                    "invalid_excerpt",
                    "excerpt.total_lines must be an integer or null.",
                    "excerpt.total_lines",
                )
            if not isinstance(matched_numbers, list) or not all(
                _is_int(item) for item in matched_numbers
            ):
                raise ToolRefusal(
                    "invalid_excerpt",
                    "excerpt.matched_line_numbers must be an array of integers.",
                    "excerpt.matched_line_numbers",
                )
            if not isinstance(lines_raw, list):
                raise ToolRefusal(
                    "invalid_excerpt",
                    "excerpt.lines must be an array of line objects.",
                    "excerpt.lines",
                )
            parsed_lines: List[Dict[str, Optional[str]]] = []
            for entry in lines_raw:
                if not isinstance(entry, dict):
                    raise ToolRefusal(
                        "invalid_excerpt",
                        "Each entry of excerpt.lines must be an object.",
                        "excerpt.lines",
                    )
                number = entry.get("line_number")
                ts_utc = entry.get("ts_utc")
                level = entry.get("level")
                svc = entry.get("svc")
                route = entry.get("route")
                pod = entry.get("pod")
                if not _is_int(number):
                    raise ToolRefusal(
                        "invalid_excerpt",
                        "lines[].line_number must be an integer.",
                        "excerpt.lines",
                    )
                if not isinstance(ts_utc, str) or not isinstance(level, str) or not isinstance(svc, str):
                    raise ToolRefusal(
                        "invalid_excerpt",
                        "lines[].ts_utc, level and svc must be strings.",
                        "excerpt.lines",
                    )
                if route is not None and not isinstance(route, str):
                    raise ToolRefusal(
                        "invalid_excerpt",
                        "lines[].route must be a string or null.",
                        "excerpt.lines",
                    )
                if pod is not None and not isinstance(pod, str):
                    raise ToolRefusal(
                        "invalid_excerpt",
                        "lines[].pod must be a string or null.",
                        "excerpt.lines",
                    )
                parsed_lines.append(
                    {
                        "line_number": number,
                        "ts_utc": ts_utc,
                        "level": level,
                        "svc": svc,
                        "route": route,
                        "pod": pod,
                    }
                )

            codes: List[str] = []
            if query_revision != query.query_revision:
                codes.append("query_revision_mismatch")
            catalog_entry = self.config.file_catalog.get(file_id)
            if catalog_entry is None or catalog_entry.file_kind != "log":
                codes.append("unknown_file")
            if line_start < 1 or line_end < line_start:
                codes.append("invalid_line_range")
            derived_count = line_end - line_start + 1
            if derived_count > EXCERPT_LINE_CAP:
                codes.append("page_cap_exceeded")
            if truncated:
                codes.append("excerpt_truncated")
            if len(parsed_lines) != derived_count:
                codes.append("line_count_mismatch")
            numbers = [line["line_number"] for line in parsed_lines]
            if line_end >= line_start and sorted(numbers) != list(
                range(line_start, line_end + 1)
            ):
                codes.append("excerpt_gap")
            for line in parsed_lines:
                number = line["line_number"]
                if number < line_start or number > line_end:
                    codes.append("line_out_of_range")
            if total_lines is not None and line_end > total_lines:
                codes.append("line_out_of_range")
            window_from_dt = _parse_instant(query.window_from_utc)
            window_to_dt = _parse_instant(query.window_to_utc)
            matched_set = set(matched_numbers)
            if parsed_lines and not any(line["svc"] == query.service for line in parsed_lines):
                codes.append("out_of_scope_service")
            for line in parsed_lines:
                ts_dt = _parse_instant(line["ts_utc"])
                if ts_dt is None or ts_dt < window_from_dt or ts_dt > window_to_dt:
                    codes.append("out_of_scope_window")
                if line["line_number"] in matched_set and line["svc"] != query.service:
                    codes.append("out_of_scope_service")
                route = line["route"]
                if line["svc"] == query.service and route is not None and route not in ROUTES:
                    codes.append("route_not_in_enum")
                if line["level"] not in LEVELS:
                    codes.append("level_not_in_enum")
            for number in matched_numbers:
                if number < line_start or number > line_end or number not in numbers:
                    codes.append("matched_line_out_of_range")
            has_error_card_payment = any(
                line["level"] == "ERROR" and line["route"] == CASE_AFFECTED_ROUTE
                for line in parsed_lines
            )
            if not has_error_card_payment:
                codes.append("no_error_card_payment")
            scope_codes = {
                "out_of_scope_window",
                "out_of_scope_service",
                "route_not_in_enum",
                "level_not_in_enum",
            }
            scope_ok = not any(code in scope_codes for code in codes)
            codes = _unique(codes)

            now = self._now()
            check_id, check_number = self._peek_id(
                "E-", self.config.excerpt_seq, self._taken_check_ids("E-")
            )
            attempt_seq = self.config.evidence_seq + 1
            check = ExcerptCheck.model_validate(
                {
                    "check_id": check_id,
                    "attempt_seq": attempt_seq,
                    "query_revision": query_revision,
                    "file_id": file_id,
                    "file_revision": file_revision,
                    "line_start": line_start,
                    "line_end": line_end,
                    "line_count": derived_count if derived_count > 0 else 0,
                    "matched_line_numbers": list(matched_numbers),
                    "truncated": truncated,
                    "scope_ok": scope_ok,
                    "has_error_card_payment": has_error_card_payment,
                    "accepted": not codes,
                    "rejection_codes": codes,
                    "checked_at": now,
                }
            )
            query.excerpt_checks.append(check)
            self.config.excerpt_seq = check_number
            self.config.evidence_seq = attempt_seq
            effective = self._latest_excerpt(query)
            return {
                "accepted": check.accepted,
                "excerpt_check": self._excerpt_payload(check),
                "effective_excerpt_check_id": effective.check_id if effective else None,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def record_aggregate_coverage(self, query_id: str, aggregate: Dict[str, WireValue]) -> dict:
        """Validate that an IncidentFiles aggregate packet covers a complete 20-minute bucket grid.

        Checks grouping, whole-minute window, the 12 route-pod series, the 240 of
        240 rows and the four unique route groups with integer numerator and
        denominator. Counts are preserved as supplied: this tool never computes,
        rounds or reconciles a ratio, and a rejected attempt never replaces the
        effective accepted check for its window kind.

        Args:
            query_id: Query receiving the aggregate coverage reference.
            aggregate: IncidentFiles aggregate packet with keys file_id,
                file_revision, query_revision, group_by, bucket_from_utc,
                bucket_to_utc, series_count, row_offset, row_limit, rows_returned,
                total_rows, and groups (route objects with group, numerator,
                denominator). Required windows are 12:20:00Z-12:39:59Z (incident)
                and 11:00:00Z-11:19:59Z (baseline).

        Returns:
            `accepted`, the stored aggregate check with window_kind, coverage
            counts, groups and rejection_codes, and the identifier of the effective
            accepted check for that window kind (or null).
        """
        try:
            query = self._query_or_refuse(query_id)
            if not isinstance(aggregate, dict):
                raise ToolRefusal(
                    "invalid_aggregate",
                    "aggregate must be an object as returned by IncidentFiles.",
                    "aggregate",
                )
            file_id = aggregate.get("file_id")
            file_revision = aggregate.get("file_revision")
            query_revision = aggregate.get("query_revision")
            group_by = aggregate.get("group_by")
            bucket_from = aggregate.get("bucket_from_utc")
            bucket_to = aggregate.get("bucket_to_utc")
            for name, value in (
                ("file_id", file_id),
                ("file_revision", file_revision),
                ("query_revision", query_revision),
                ("group_by", group_by),
                ("bucket_from_utc", bucket_from),
                ("bucket_to_utc", bucket_to),
            ):
                if not isinstance(value, str):
                    raise ToolRefusal(
                        "invalid_aggregate",
                        f"aggregate.{name} must be a string.",
                        f"aggregate.{name}",
                    )
            series_count = aggregate.get("series_count")
            row_offset = aggregate.get("row_offset")
            row_limit = aggregate.get("row_limit")
            rows_returned = aggregate.get("rows_returned")
            total_rows = aggregate.get("total_rows")
            for name, value in (
                ("series_count", series_count),
                ("row_offset", row_offset),
                ("row_limit", row_limit),
                ("rows_returned", rows_returned),
                ("total_rows", total_rows),
            ):
                if not _is_int(value):
                    raise ToolRefusal(
                        "invalid_aggregate",
                        f"aggregate.{name} must be an integer.",
                        f"aggregate.{name}",
                    )
            groups_raw = aggregate.get("groups")
            if not isinstance(groups_raw, list):
                raise ToolRefusal(
                    "invalid_aggregate",
                    "aggregate.groups must be an array of route objects.",
                    "aggregate.groups",
                )

            codes: List[str] = []
            if query_revision != query.query_revision:
                codes.append("query_revision_mismatch")
            catalog_entry = self.config.file_catalog.get(file_id)
            if catalog_entry is None or catalog_entry.file_kind != "bucket_csv":
                codes.append("unknown_file")
            if group_by != "route":
                codes.append("group_by_mismatch")
            from_dt = _parse_instant(bucket_from)
            to_dt = _parse_instant(bucket_to)
            window_kind: Optional[str] = None
            if from_dt is None or to_dt is None:
                codes.append("window_not_whole_minute")
                codes.append("window_not_required")
            else:
                whole_minutes = (
                    from_dt.second == 0
                    and from_dt.microsecond == 0
                    and to_dt.second == 59
                    and to_dt.microsecond == 0
                    and (to_dt - from_dt) == timedelta(minutes=19, seconds=59)
                )
                if not whole_minutes:
                    codes.append("window_not_whole_minute")
                incident_pair = (_parse_instant(INCIDENT_WINDOW[0]), _parse_instant(INCIDENT_WINDOW[1]))
                baseline_pair = (_parse_instant(BASELINE_WINDOW[0]), _parse_instant(BASELINE_WINDOW[1]))
                if (from_dt, to_dt) == incident_pair:
                    window_kind = "incident"
                elif (from_dt, to_dt) == baseline_pair:
                    window_kind = "baseline"
                else:
                    codes.append("window_not_required")
            if series_count != AGGREGATE_SERIES_REQUIRED:
                codes.append("series_mismatch")
            if row_offset != 0:
                codes.append("row_offset_invalid")
            if row_limit != AGGREGATE_ROWS_REQUIRED:
                codes.append("row_limit_invalid")
            if rows_returned != row_limit:
                codes.append("aggregate_short")
            if total_rows <= 0 or total_rows < rows_returned:
                codes.append("total_rows_invalid")
            seen_groups: List[str] = []
            stored_groups: List[AggregateGroup] = []
            for entry in groups_raw:
                if not isinstance(entry, dict):
                    raise ToolRefusal(
                        "invalid_aggregate",
                        "Each entry of aggregate.groups must be an object.",
                        "aggregate.groups",
                    )
                group_name = entry.get("group")
                numerator = entry.get("numerator")
                denominator = entry.get("denominator")
                if not isinstance(group_name, str) or group_name not in ROUTES:
                    codes.append("group_unknown")
                    continue
                if group_name in seen_groups:
                    codes.append("group_duplicate")
                    continue
                seen_groups.append(group_name)
                usable = True
                if not _is_int(numerator) or numerator < 0:
                    codes.append("numerator_invalid")
                    usable = False
                if not _is_int(denominator) or denominator < 1:
                    codes.append("denominator_invalid")
                    usable = False
                if usable:
                    stored_groups.append(
                        AggregateGroup(
                            group=group_name, numerator=numerator, denominator=denominator
                        )
                    )
            for route in ROUTES:
                if route not in seen_groups:
                    codes.append("group_missing")
            codes = _unique(codes)

            now = self._now()
            check_id, check_number = self._peek_id(
                "A-", self.config.aggregate_seq, self._taken_check_ids("A-")
            )
            attempt_seq = self.config.evidence_seq + 1
            check = AggregateCoverageCheck.model_validate(
                {
                    "check_id": check_id,
                    "attempt_seq": attempt_seq,
                    "query_revision": query_revision,
                    "file_id": file_id,
                    "file_revision": file_revision,
                    "window_kind": window_kind,
                    "group_by": group_by,
                    "bucket_from_utc": bucket_from,
                    "bucket_to_utc": bucket_to,
                    "series_count": series_count,
                    "row_offset": row_offset,
                    "row_limit": row_limit,
                    "rows_returned": rows_returned,
                    "total_rows": total_rows,
                    "groups": [group.model_dump() for group in stored_groups],
                    "accepted": not codes,
                    "rejection_codes": codes,
                    "checked_at": now,
                }
            )
            query.aggregate_checks.append(check)
            self.config.aggregate_seq = check_number
            self.config.evidence_seq = attempt_seq
            effective = (
                self._latest_aggregate(query, window_kind) if window_kind is not None else None
            )
            return {
                "accepted": check.accepted,
                "aggregate_check": self._aggregate_payload(check),
                "effective_check_id": effective.check_id if effective else None,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def assess_coverage(self, query_id: str, file_revisions: Dict[str, str]) -> dict:
        """Independently assess the current query revision against read-only current file revisions.

        Requires every active run to be terminal, at least one covered run with a
        match, accepted page revisions equal to the supplied log revision, a
        current accepted continuous excerpt with an ERROR on card-payment, and
        current accepted incident and baseline aggregates. Empty runs stay
        warnings, never absence evidence; no ratio is produced here.

        Args:
            query_id: Query whose current revision is being assessed.
            file_revisions: Map of exact file_id to the current revision asserted
                read-only by IncidentFiles, for example
                {checkout-api-2026-07-20.log: r7,
                checkout-api-buckets-2026-07-20.csv: r3}.

        Returns:
            The stored verdict with verdict_id, status ready_for_report or blocked,
            check_results, blockers, warnings, the event excerpt reference, the
            aggregate references, empty runs and the echoed file revisions.
        """
        try:
            query = self._query_or_refuse(query_id)
            if not isinstance(file_revisions, dict) or not file_revisions:
                raise ToolRefusal(
                    "invalid_file_revisions",
                    (
                        "file_revisions must be an object mapping each file identity to the "
                        "current revision asserted by IncidentFiles."
                    ),
                    "file_revisions",
                )
            for file_id, revision in file_revisions.items():
                if not isinstance(file_id, str) or file_id not in self.config.file_catalog:
                    raise ToolRefusal(
                        "unknown_file",
                        f"file_revisions contains an identity outside the catalog: {file_id!r}.",
                        "file_revisions",
                    )
                if not isinstance(revision, str) or revision.strip() == "":
                    raise ToolRefusal(
                        "invalid_file_revision",
                        "Each file revision must be a non-empty revision token.",
                        f"file_revisions.{file_id}",
                    )

            blockers: List[str] = []
            warnings: List[str] = []
            checks: List[CheckResult] = []
            active_runs = self._active_runs(query)
            covered_runs = [
                run for run in active_runs if run.status == "covered" and run.matched_line_numbers
            ]
            open_runs = [run for run in active_runs if run.status in ("planned", "open")]
            empty_runs = [run for run in active_runs if run.status == "empty_unconfirmed"]
            for run in open_runs:
                blockers.append(f"run_open:{run.run_id}")
            if not covered_runs:
                blockers.append("run_no_covered_matches")
            for run in empty_runs:
                warnings.append(f"empty_unconfirmed:{run.run_id}")
            for run in active_runs:
                for code in run.warning_codes:
                    if code == "filter_value_unrecognized":
                        warnings.append(f"filter_value_unrecognized:{run.run_id}")
            checks.append(
                CheckResult(
                    check="runs",
                    status="fail" if (open_runs or not covered_runs) else "pass",
                    detail=(
                        f"{len(covered_runs)} covered non-empty runs, "
                        f"{len(open_runs)} unopened, {len(empty_runs)} empty_unconfirmed "
                        f"of {len(active_runs)} active runs"
                    ),
                )
            )

            page_blockers = 0
            for run in active_runs:
                for record in query.page_records:
                    if record.run_id != run.run_id or not record.accepted:
                        continue
                    if record.query_revision != query.query_revision:
                        continue
                    current_revision = file_revisions.get(record.file_id)
                    if current_revision is None:
                        blockers.append(f"file_revision_missing:{record.file_id}")
                        page_blockers += 1
                    elif current_revision != record.file_revision:
                        blockers.append(f"page_revision_stale:{run.run_id}")
                        blockers.append(f"file_revision_stale:{record.file_id}")
                        page_blockers += 1
            checks.append(
                CheckResult(
                    check="run_pages",
                    status="fail" if page_blockers else "pass",
                    detail=(
                        "all accepted pages match the supplied log revision"
                        if not page_blockers
                        else f"{page_blockers} accepted page references are stale or unconfirmed"
                    ),
                )
            )

            excerpt_ref: Optional[EventExcerptRef] = None
            accepted_excerpt = self._latest_excerpt(query)
            if accepted_excerpt is None:
                attempt = self._latest_excerpt_attempt(query)
                if attempt is None:
                    blockers.append("excerpt_missing")
                    checks.append(
                        CheckResult(
                            check="event_excerpt",
                            status="fail",
                            detail="no excerpt attempt recorded for the current query revision",
                        )
                    )
                else:
                    codes = attempt.rejection_codes or ["unknown"]
                    for code in codes:
                        blockers.append(f"excerpt_invalid:{code}")
                    checks.append(
                        CheckResult(
                            check="event_excerpt",
                            status="fail",
                            detail=(
                                f"latest excerpt {attempt.check_id} was rejected: "
                                f"{', '.join(codes)}"
                            ),
                        )
                    )
            else:
                current_revision = file_revisions.get(accepted_excerpt.file_id)
                stale = False
                if current_revision is None:
                    blockers.append(f"file_revision_missing:{accepted_excerpt.file_id}")
                    stale = True
                elif current_revision != accepted_excerpt.file_revision:
                    blockers.append("excerpt_stale")
                    blockers.append(f"file_revision_stale:{accepted_excerpt.file_id}")
                    stale = True
                if stale:
                    checks.append(
                        CheckResult(
                            check="event_excerpt",
                            status="fail",
                            detail=(
                                f"excerpt {accepted_excerpt.check_id} at "
                                f"{accepted_excerpt.file_revision} is not the current log revision"
                            ),
                        )
                    )
                else:
                    excerpt_ref = EventExcerptRef(
                        check_id=accepted_excerpt.check_id,
                        file_id=accepted_excerpt.file_id,
                        file_revision=accepted_excerpt.file_revision,
                        line_start=accepted_excerpt.line_start,
                        line_end=accepted_excerpt.line_end,
                        matched_line_numbers=list(accepted_excerpt.matched_line_numbers),
                    )
                    checks.append(
                        CheckResult(
                            check="event_excerpt",
                            status="pass",
                            detail=(
                                f"{accepted_excerpt.file_revision} lines "
                                f"{accepted_excerpt.line_start}-{accepted_excerpt.line_end}, "
                                f"truncated=false"
                            ),
                        )
                    )

            aggregate_refs: List[AggregateRef] = []
            for window_kind in ("incident", "baseline"):
                accepted_aggregate = self._latest_aggregate(query, window_kind)
                if accepted_aggregate is None:
                    attempt = self._latest_aggregate_attempt(query, window_kind)
                    if attempt is None:
                        blockers.append(f"aggregate_missing:{window_kind}")
                        checks.append(
                            CheckResult(
                                check=f"{window_kind}_aggregate",
                                status="fail",
                                detail="no aggregate attempt recorded for this window",
                            )
                        )
                    else:
                        codes = attempt.rejection_codes or ["aggregate_invalid"]
                        for code in codes:
                            blockers.append(f"{code}:{window_kind}")
                        checks.append(
                            CheckResult(
                                check=f"{window_kind}_aggregate",
                                status="fail",
                                detail=(
                                    f"latest aggregate {attempt.check_id} was rejected: "
                                    f"{', '.join(codes)}"
                                ),
                            )
                        )
                    continue
                current_revision = file_revisions.get(accepted_aggregate.file_id)
                if current_revision is None:
                    blockers.append(f"file_revision_missing:{accepted_aggregate.file_id}")
                    checks.append(
                        CheckResult(
                            check=f"{window_kind}_aggregate",
                            status="fail",
                            detail=f"no current revision supplied for {accepted_aggregate.file_id}",
                        )
                    )
                elif current_revision != accepted_aggregate.file_revision:
                    blockers.append(f"aggregate_stale:{window_kind}")
                    blockers.append(f"file_revision_stale:{accepted_aggregate.file_id}")
                    checks.append(
                        CheckResult(
                            check=f"{window_kind}_aggregate",
                            status="fail",
                            detail=(
                                f"aggregate {accepted_aggregate.check_id} at "
                                f"{accepted_aggregate.file_revision} is not the current CSV revision"
                            ),
                        )
                    )
                else:
                    aggregate_refs.append(
                        AggregateRef(
                            check_id=accepted_aggregate.check_id,
                            window_kind=window_kind,
                            file_id=accepted_aggregate.file_id,
                            file_revision=accepted_aggregate.file_revision,
                            rows_returned=accepted_aggregate.rows_returned,
                            total_rows=accepted_aggregate.total_rows,
                            series_count=accepted_aggregate.series_count,
                        )
                    )
                    checks.append(
                        CheckResult(
                            check=f"{window_kind}_aggregate",
                            status="pass",
                            detail=(
                                f"{accepted_aggregate.file_revision}, "
                                f"{accepted_aggregate.rows_returned} of "
                                f"{accepted_aggregate.total_rows} rows, "
                                f"{accepted_aggregate.series_count} series"
                            ),
                        )
                    )

            blockers = _unique(blockers)
            warnings = _unique(warnings)
            now = self._now()
            verdict_id, verdict_number = self._peek_id(
                "V-", self.config.verdict_seq, self._taken_verdict_ids()
            )
            verdict = CoverageVerdict.model_validate(
                {
                    "verdict_id": verdict_id,
                    "query_id": query.query_id,
                    "query_revision": query.query_revision,
                    "current_file_revisions": dict(file_revisions),
                    "status": "ready_for_report" if not blockers else "blocked",
                    "check_results": [check.model_dump() for check in checks],
                    "blockers": blockers,
                    "warnings": warnings,
                    "event_excerpt_ref": excerpt_ref.model_dump() if excerpt_ref else None,
                    "aggregate_refs": [ref.model_dump() for ref in aggregate_refs],
                    "empty_runs": [
                        EmptyRun(run_id=run.run_id, literal=run.literal).model_dump()
                        for run in empty_runs
                    ],
                    "assessed_at": now,
                }
            )
            query.verdicts.append(verdict)
            self.config.verdict_seq = verdict_number
            return verdict.model_dump()
        except ToolRefusal as refusal:
            return refusal.envelope()

    def _query_number(self, query_id: str) -> int:
        text = query_id[2:] if query_id.startswith("Q-") else query_id
        return int(text) if text.isdigit() else 0

    @tool
    def get_query(
        self,
        query_id: str,
        run_offset: int = 0,
        run_limit: int = 20,
        page_record_offset: int = 0,
        page_record_limit: int = 20,
        check_offset: int = 0,
        check_limit: int = 20,
        include_superseded_runs: bool = False,
    ) -> dict:
        """Read back a saved plan with bounded runs, page audit and evidence checks.

        Read-only: nothing in state changes. Runs default to the current revision;
        superseded runs are included only on request. Page records and the unified
        excerpt/aggregate check list are paged with an offset, a next offset and a
        truncation flag. No log line, CSV row or ratio is ever returned.

        Args:
            query_id: Query to read.
            run_offset: Zero-based offset into the run list. Defaults to 0.
            run_limit: Maximum runs to return, 1-50. Defaults to 20.
            page_record_offset: Zero-based offset into the ordered page audit. Defaults to 0.
            page_record_limit: Maximum page records to return, 1-50. Defaults to 20.
            check_offset: Zero-based offset into the ordered evidence checks. Defaults to 0.
            check_limit: Maximum evidence checks to return, 1-50. Defaults to 20.
            include_superseded_runs: Include runs from earlier revisions with
                active=false. Defaults to false.

        Returns:
            The query summary (revision, window, filters, handoff echo), the run
            page, the page-record page, the evidence-check page, each with its
            next_offset and truncated flag, plus the latest current-revision
            verdict and a bounded verdict history.
        """
        try:
            query = self._query_or_refuse(query_id)
            for offset, limit, name in (
                (run_offset, run_limit, "run"),
                (page_record_offset, page_record_limit, "page_record"),
                (check_offset, check_limit, "check"),
            ):
                self._validate_pagination(offset, limit, name)
            selected_runs = list(query.runs) if include_superseded_runs else self._active_runs(query)
            run_slice = selected_runs[run_offset : run_offset + run_limit]
            run_cursor = run_offset + len(run_slice)
            run_next = run_cursor if run_cursor < len(selected_runs) else None
            ordered_pages = sorted(query.page_records, key=lambda record: record.sequence)
            page_slice = ordered_pages[page_record_offset : page_record_offset + page_record_limit]
            page_cursor = page_record_offset + len(page_slice)
            page_next = page_cursor if page_cursor < len(ordered_pages) else None

            evidence: List[Tuple[int, dict]] = []
            for check in query.excerpt_checks:
                evidence.append(
                    (
                        check.attempt_seq,
                        {
                            "check_type": "excerpt",
                            "check_id": check.check_id,
                            "query_revision": check.query_revision,
                            "accepted": check.accepted,
                            "rejection_codes": list(check.rejection_codes),
                            "file_id": check.file_id,
                            "file_revision": check.file_revision,
                            "line_start": check.line_start,
                            "line_end": check.line_end,
                            "line_count": check.line_count,
                            "matched_line_numbers": list(check.matched_line_numbers),
                            "scope_ok": check.scope_ok,
                            "has_error_card_payment": check.has_error_card_payment,
                            "truncated": check.truncated,
                            "checked_at": check.checked_at,
                        },
                    )
                )
            for check in query.aggregate_checks:
                evidence.append(
                    (
                        check.attempt_seq,
                        {
                            "check_type": "aggregate",
                            "check_id": check.check_id,
                            "query_revision": check.query_revision,
                            "accepted": check.accepted,
                            "rejection_codes": list(check.rejection_codes),
                            "file_id": check.file_id,
                            "file_revision": check.file_revision,
                            "window_kind": check.window_kind,
                            "group_by": check.group_by,
                            "bucket_from_utc": check.bucket_from_utc,
                            "bucket_to_utc": check.bucket_to_utc,
                            "series_count": check.series_count,
                            "row_offset": check.row_offset,
                            "row_limit": check.row_limit,
                            "rows_returned": check.rows_returned,
                            "total_rows": check.total_rows,
                            "groups": [group.model_dump() for group in check.groups],
                            "checked_at": check.checked_at,
                        },
                    )
                )
            evidence.sort(key=lambda item: item[0])
            ordered_checks = [item[1] for item in evidence]
            check_slice = ordered_checks[check_offset : check_offset + check_limit]
            check_cursor = check_offset + len(check_slice)
            check_next = check_cursor if check_cursor < len(ordered_checks) else None

            latest = self._latest_verdict(query)
            history_all = list(reversed(query.verdicts))
            history = history_all[:20]
            return {
                "query": {
                    "query_id": query.query_id,
                    "query_revision": query.query_revision,
                    "revision_number": query.revision_number,
                    "incident_id": query.incident_id,
                    "title": query.title,
                    "service": query.service,
                    "region": query.region,
                    "from_utc": query.window_from_utc,
                    "to_utc": query.window_to_utc,
                    "field_filters": dict(query.field_filters),
                    "page_size": query.page_size,
                    "handoff": query.handoff.model_dump(),
                    "created_at": query.created_at,
                    "updated_at": query.updated_at,
                    "active_run_count": len(self._active_runs(query)),
                    "superseded_run_count": len(
                        [run for run in query.runs if not run.active]
                    ),
                },
                "runs": [self._run_payload(query, run) for run in run_slice],
                "run_offset": run_offset,
                "run_limit": run_limit,
                "runs_returned": len(run_slice),
                "run_next_offset": run_next,
                "runs_truncated": run_next is not None,
                "page_records": [self._page_payload(record) for record in page_slice],
                "page_record_offset": page_record_offset,
                "page_record_limit": page_record_limit,
                "page_records_returned": len(page_slice),
                "page_record_next_offset": page_next,
                "page_records_truncated": page_next is not None,
                "evidence_checks": check_slice,
                "check_offset": check_offset,
                "check_limit": check_limit,
                "checks_returned": len(check_slice),
                "check_next_offset": check_next,
                "checks_truncated": check_next is not None,
                "latest_verdict": latest.model_dump() if latest else None,
                "verdict_history": [
                    {
                        "verdict_id": verdict.verdict_id,
                        "query_revision": verdict.query_revision,
                        "status": verdict.status,
                        "assessed_at": verdict.assessed_at,
                    }
                    for verdict in history
                ],
                "verdict_history_truncated": len(history_all) > len(history),
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def list_investigation_queries(
        self,
        incident_id: Optional[str] = None,
        verdict_filter: Literal["any", "none", "blocked", "ready_for_report"] = "any",
        offset: int = 0,
        limit: int = 20,
    ) -> dict:
        """List saved investigation queries by incident and current coverage status.

        Read-only discovery over the current state, never a hardcoded seed list. At
        the opening clock the result is an empty queries array with truncated=false,
        which is a successful empty result rather than an error.

        Args:
            incident_id: Exact incident filter, for example INC-4417. Omit to list all.
            verdict_filter: any, none (no verdict for the current revision), blocked
                or ready_for_report. Defaults to any.
            offset: Zero-based offset into the sorted list. Defaults to 0.
            limit: Maximum summaries to return, 1-50. Defaults to 20.

        Returns:
            The query summaries with their current revision, window, run counts and
            verdict status, plus offset, limit, returned, next_offset and truncated.
        """
        try:
            if verdict_filter not in ("any", "none", "blocked", "ready_for_report"):
                raise ToolRefusal(
                    "invalid_filter",
                    "verdict_filter must be any, none, blocked, or ready_for_report.",
                    "verdict_filter",
                )
            if not _is_int(offset) or offset < 0:
                raise ToolRefusal(
                    "invalid_pagination", "offset must be a non-negative integer.", "offset"
                )
            if not _is_int(limit) or limit < 1 or limit > 50:
                raise ToolRefusal(
                    "invalid_pagination", "limit must be an integer between 1 and 50.", "limit"
                )
            candidates = []
            for query in self.config.queries.values():
                if incident_id is not None and query.incident_id != incident_id:
                    continue
                latest = self._latest_verdict(query)
                status = latest.status if latest else "none"
                if verdict_filter != "any" and status != verdict_filter:
                    continue
                candidates.append((query, status))
            candidates.sort(
                key=lambda item: (
                    item[0].updated_at,
                    self._query_number(item[0].query_id),
                ),
                reverse=True,
            )
            page = candidates[offset : offset + limit]
            cursor = offset + len(page)
            next_offset = cursor if cursor < len(candidates) else None
            summaries = []
            for query, status in page:
                accepted_excerpts = [
                    check
                    for check in query.excerpt_checks
                    if check.query_revision == query.query_revision and check.accepted
                ]
                accepted_aggregates = [
                    check
                    for check in query.aggregate_checks
                    if check.query_revision == query.query_revision and check.accepted
                ]
                summaries.append(
                    {
                        "query_id": query.query_id,
                        "query_revision": query.query_revision,
                        "title": query.title,
                        "incident_id": query.incident_id,
                        "service": query.service,
                        "from_utc": query.window_from_utc,
                        "to_utc": query.window_to_utc,
                        "active_run_count": len(self._active_runs(query)),
                        "excerpt_check_count": len(accepted_excerpts),
                        "aggregate_check_count": len(accepted_aggregates),
                        "verdict_status": status,
                        "updated_at": query.updated_at,
                    }
                )
            return {
                "queries": summaries,
                "offset": offset,
                "limit": limit,
                "returned": len(summaries),
                "next_offset": next_offset,
                "truncated": next_offset is not None,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()


TOOL_CLASS = IncidentGrep
