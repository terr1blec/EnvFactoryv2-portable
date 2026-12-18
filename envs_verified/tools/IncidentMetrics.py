"""IncidentMetrics.

Observability-analysis member of the LogSliceOps incident-diagnosis ecosystem at
Fernway Commerce's reliability desk.  It owns versioned metric definitions, a
bounded local import of checkout-api minute-bucket CSV rows, duplicate and
grid-coverage verification against a freshly supplied current file revision,
independent recomputation of the 5xx ratio against a baseline and a control, and
an immutable metrics-evidence packet that an incident report cites.
"""

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool


VALID_ROUTES = ("card-payment", "wallet-payment", "three-ds-callback", "checkout-session")
VALID_PODS = ("checkout-api-6f9c", "checkout-api-7b2d", "checkout-api-8d41")
SERIES_COUNT = len(VALID_ROUTES) * len(VALID_PODS)
SERVICE = "checkout-api"
PAGE_CAP = 500
ROW_READ_CAP = 500
MAX_SCOPE_MINUTES = 1440
SAMPLE_LIMIT = 10
REJECT_SAMPLE_LIMIT = 20
REJECT_STORE_LIMIT = 50

MINUTE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:00Z$")

GroupDimension = Literal["route", "pod"]


def _parse_minute(value) -> Optional[datetime]:
    """Parse an exact ISO whole-minute UTC stamp; anything else is None."""
    if not isinstance(value, str) or not MINUTE_RE.fullmatch(value):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None
    parsed = parsed.replace(tzinfo=timezone.utc)
    if parsed.strftime("%Y-%m-%dT%H:%M:00Z") != value:
        return None
    return parsed


def _fmt_minute(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:00Z")


def _as_int(value) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _ratio(numerator: int, denominator: int, places: int) -> Optional[float]:
    """HALF_UP display ratio from exact integer counts; None on zero denominator."""
    if denominator <= 0:
        return None
    quantum = Decimal(1).scaleb(-places)
    return float((Decimal(numerator) / Decimal(denominator)).quantize(quantum, rounding=ROUND_HALF_UP))


def _sample(items: List, limit: int = SAMPLE_LIMIT):
    return items[:limit], len(items) > limit


class NumeratorSpec(BaseModel):
    field: Literal["errors_5xx"] = "errors_5xx"
    aggregation: Literal["sum"] = "sum"


class DenominatorSpec(BaseModel):
    field: Literal["requests"] = "requests"
    aggregation: Literal["sum"] = "sum"


class ValueRange(BaseModel):
    min: int = 0
    max: int = 1


class MetricDefinition(BaseModel):
    definition_id: str
    revision: int = Field(ge=1)
    service: str
    numerator: NumeratorSpec
    denominator: DenominatorSpec
    unit: Literal["fraction"]
    value_range: ValueRange
    rounding: int = Field(ge=0, le=12)
    rounding_mode: Literal["half_up"]
    window_alignment: str
    allowed_group_by: List[GroupDimension]


class WindowSpec(BaseModel):
    from_utc: str
    to_utc: str
    minutes: int = Field(ge=1)
    expected_rows: int = Field(ge=1)


class BucketRow(BaseModel):
    bucket_start_utc: str
    service: Literal["checkout-api"]
    route: Literal["card-payment", "wallet-payment", "three-ds-callback", "checkout-session"]
    pod: Literal["checkout-api-6f9c", "checkout-api-7b2d", "checkout-api-8d41"]
    requests: int = Field(ge=0)
    errors_5xx: int = Field(ge=0)
    errors_4xx: int = Field(ge=0)
    p95_latency_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def _errors_within_requests(self):
        if self.errors_5xx > self.requests:
            raise ValueError(
                "errors_5xx must not exceed requests for "
                f"{self.bucket_start_utc}/{self.route}/{self.pod}"
            )
        return self


class RejectedRow(BaseModel):
    index: int
    reason: str
    bucket_start_utc: Optional[str] = None
    route: Optional[str] = None
    pod: Optional[str] = None


class ImportPage(BaseModel):
    offset: int
    submitted: int
    accepted: int
    rejected_count: int


class BucketImport(BaseModel):
    import_id: str
    file_id: str
    file_revision: str
    revision_current_at_create: bool
    scope_windows: List[WindowSpec]
    expected_series_count: int = SERIES_COUNT
    expected_rows: int
    status: Literal["open", "partial", "complete"]
    next_offset: int = 0
    rows_stored: int = 0
    unique_keys_present: int = 0
    pages: List[ImportPage] = Field(default_factory=list)
    declared_source_row_count: Optional[int] = None
    created_at: str
    stored_rows: List[BucketRow] = Field(default_factory=list)
    rejected_total: int = 0
    rejected_samples: List[RejectedRow] = Field(default_factory=list)
    rejected_samples_truncated: bool = False


class GroupResult(BaseModel):
    group: str
    row_count: int
    numerator: int
    denominator: int
    ratio: Optional[float] = None
    zero_denominator: bool = False


class WindowGroupResult(BaseModel):
    group: str
    row_count: int
    numerator: int
    denominator: int
    ratio: Optional[float] = None


class CoverageBlock(BaseModel):
    expected_rows: int
    rows_present: int
    missing_count: int
    duplicate_count: int
    complete: bool


class CoveragePair(BaseModel):
    incident: CoverageBlock
    baseline: CoverageBlock


class CountMismatch(BaseModel):
    group: str
    peer_numerator: Optional[int] = None
    peer_denominator: Optional[int] = None
    numerator: int
    denominator: int


class Reconciliation(BaseModel):
    peer_supplied: bool
    query_id: Optional[str] = None
    file_revision_match: bool = False
    group_by_match: bool = False
    window_match: bool = False
    series_count_match: bool = False
    rows_returned_match: bool = False
    groups_compared: int = 0
    count_mismatches: List[CountMismatch] = Field(default_factory=list)
    result: Literal["matched", "mismatch", "peer_missing"] = "peer_missing"


class Blocker(BaseModel):
    code: str
    message: str
    field: str


class EvalWindow(BaseModel):
    from_utc: str
    to_utc: str


class MetricEvaluation(BaseModel):
    evaluation_id: str
    incident_id: str
    definition_id: str
    definition_revision: int
    import_id: str
    file_id: str
    file_revision: str
    revision_current: bool
    incident_window: EvalWindow
    baseline_window: EvalWindow
    group_by: GroupDimension
    target_group: str
    control_group: Optional[str] = None
    groups: List[GroupResult] = Field(default_factory=list)
    baseline: Optional[WindowGroupResult] = None
    control: Optional[WindowGroupResult] = None
    coverage: CoveragePair
    reconciliation: Reconciliation
    status: Literal["issued", "blocked"]
    blockers: List[Blocker] = Field(default_factory=list)
    evidence_id: Optional[str] = None
    created_at: str


class MetricsEvidencePacket(BaseModel):
    evidence_id: str
    evaluation_id: str
    incident_id: str
    definition_id: str
    definition_revision: int
    file_id: str
    file_revision: str
    incident_window: EvalWindow
    baseline_window: EvalWindow
    groups: List[GroupResult] = Field(default_factory=list)
    baseline: Optional[WindowGroupResult] = None
    control: Optional[WindowGroupResult] = None
    unit: str
    rounding: int
    rounding_mode: str
    coverage: CoveragePair
    reconciliation: Reconciliation
    issued_at: str
    supersedes: Optional[str] = None


def _opening_definitions() -> Dict[str, MetricDefinition]:
    definition = MetricDefinition(
        definition_id="checkout_5xx_ratio",
        revision=1,
        service=SERVICE,
        numerator=NumeratorSpec(),
        denominator=DenominatorSpec(),
        unit="fraction",
        value_range=ValueRange(),
        rounding=4,
        rounding_mode="half_up",
        window_alignment="UTC / 60-second / whole-minute grid",
        allowed_group_by=["route", "pod"],
    )
    return {"checkout_5xx_ratio": definition}


class MetricsState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    definitions: Dict[str, MetricDefinition] = Field(default_factory=_opening_definitions)
    imports: Dict[str, BucketImport] = Field(default_factory=dict)
    evaluations: Dict[str, MetricEvaluation] = Field(default_factory=dict)
    evidences: Dict[str, MetricsEvidencePacket] = Field(default_factory=dict)
    import_seq: int = 0
    evaluation_seq: int = 0
    evidence_seq: int = 0


AUTHORING_POLICY = {
    "seed": ["/definitions"],
    "advance": [],
    "protected": [
        "/current_time",
        "/import_seq",
        "/evaluation_seq",
        "/evidence_seq",
        "/definitions/*/definition_id",
    ],
    "collections": {
        "/imports": {"key": "import_id", "counter": "/import_seq", "counter_prefix": "IMP-", "counter_base": 10, "counter_offset": 1},
        "/evaluations": {"key": "evaluation_id", "counter": "/evaluation_seq", "counter_prefix": "EV-", "counter_base": 10, "counter_offset": 1},
        "/evidences": {"key": "evidence_id", "counter": "/evidence_seq", "counter_prefix": "EVD-", "counter_base": 10, "counter_offset": 1},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits; path permissions stay with the host."""
    before_defs = before.get("definitions") or {}
    after_defs = after.get("definitions") or {}
    for definition_id, record in after_defs.items():
        if record.get("definition_id") != definition_id:
            raise ValueError(
                f"definitions[{definition_id}].definition_id is {record.get('definition_id')!r}; "
                f"accepted value: {definition_id!r}"
            )
        if record.get("service") != SERVICE:
            raise ValueError(
                f"definitions[{definition_id}].service is {record.get('service')!r}; accepted value: {SERVICE!r}"
            )
        numerator = record.get("numerator") or {}
        denominator = record.get("denominator") or {}
        if numerator.get("field") != "errors_5xx" or numerator.get("aggregation") != "sum":
            raise ValueError(
                f"definitions[{definition_id}].numerator must be {{'field': 'errors_5xx', 'aggregation': 'sum'}}"
            )
        if denominator.get("field") != "requests" or denominator.get("aggregation") != "sum":
            raise ValueError(
                f"definitions[{definition_id}].denominator must be {{'field': 'requests', 'aggregation': 'sum'}}"
            )
        if record.get("unit") != "fraction":
            raise ValueError(f"definitions[{definition_id}].unit is {record.get('unit')!r}; accepted value: 'fraction'")
        previous = before_defs.get(definition_id)
        if previous is None:
            if mode != "seed":
                raise ValueError(
                    f"definitions[{definition_id}] cannot be created by {mode}; definitions are fixed fixtures created by seed"
                )
            if record.get("revision") != 1:
                raise ValueError(
                    f"definitions[{definition_id}].revision is {record.get('revision')!r}; a new definition must start at revision 1"
                )
        elif record != previous:
            if mode != "seed":
                raise ValueError(
                    f"definitions[{definition_id}] is immutable; {mode} may not change it, create a new revision through seed"
                )
            expected = int(previous.get("revision") or 0) + 1
            if record.get("revision") != expected:
                raise ValueError(
                    f"definitions[{definition_id}].revision is {record.get('revision')!r}; "
                    f"the next revision after {previous.get('revision')!r} is {expected}"
                )
    for definition_id in before_defs:
        if definition_id not in after_defs:
            raise ValueError(
                f"definitions[{definition_id}] cannot be deleted; issued packets pin definition revisions"
            )
    for name in ("imports", "evaluations", "evidences"):
        before_rows = before.get(name) or {}
        after_rows = after.get(name) or {}
        for key, record in before_rows.items():
            if after_rows.get(key) != record:
                raise ValueError(
                    f"{name}[{key}] is immutable once written; start a new import or evaluation instead of editing it"
                )


class IncidentMetrics:
    """IncidentMetrics workspace: metric definitions, bucket imports, recomputation, evidence."""

    def __init__(self, config: dict):
        self.config = MetricsState(**config)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _err(code: str, message: str, field: str) -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    def _now(self) -> str:
        raw = self.config.current_time
        try:
            parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return str(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _expected_keys(self, windows: List[WindowSpec]) -> List[tuple]:
        keys: List[tuple] = []
        for window in windows:
            start = _parse_minute(window.from_utc)
            end = _parse_minute(window.to_utc)
            if start is None or end is None:
                continue
            minutes = int((end - start).total_seconds() // 60)
            for index in range(minutes):
                minute = _fmt_minute(start + timedelta(minutes=index))
                for route in VALID_ROUTES:
                    for pod in VALID_PODS:
                        keys.append((minute, route, pod))
        return keys

    def _analyze(self, bucket_import: BucketImport) -> dict:
        expected = self._expected_keys(bucket_import.scope_windows)
        counts: Dict[tuple, int] = {}
        for row in bucket_import.stored_rows:
            key = (row.bucket_start_utc, row.route, row.pod)
            counts[key] = counts.get(key, 0) + 1
        expected_set = set(expected)
        present = set(counts)
        missing = [key for key in expected if key not in present]
        unexpected = sorted(key for key in present if key not in expected_set)
        duplicates = sorted(key for key, count in counts.items() if count > 1)
        rows_stored = len(bucket_import.stored_rows)
        complete = not missing and not duplicates and not unexpected
        if rows_stored == 0:
            status = "open"
        elif complete:
            status = "complete"
        else:
            status = "partial"
        return {
            "expected": expected,
            "expected_set": expected_set,
            "missing": missing,
            "duplicates": duplicates,
            "unexpected": unexpected,
            "rows_stored": rows_stored,
            "unique_keys_present": len(present),
            "status": status,
        }

    def _window_coverage(self, bucket_import: BucketImport, start: datetime, end: datetime):
        minutes = int((end - start).total_seconds() // 60)
        expected = []
        for index in range(minutes):
            minute = _fmt_minute(start + timedelta(minutes=index))
            for route in VALID_ROUTES:
                for pod in VALID_PODS:
                    expected.append((minute, route, pod))
        counts: Dict[tuple, int] = {}
        for row in bucket_import.stored_rows:
            moment = _parse_minute(row.bucket_start_utc)
            if moment is None or moment < start or moment >= end:
                continue
            key = (row.bucket_start_utc, row.route, row.pod)
            counts[key] = counts.get(key, 0) + 1
        present = set(counts)
        missing = [key for key in expected if key not in present]
        duplicates = sorted(key for key, count in counts.items() if count > 1)
        rows_present = sum(counts.values())
        total = len(expected)
        block = CoverageBlock(
            expected_rows=total,
            rows_present=rows_present,
            missing_count=len(missing),
            duplicate_count=sum(count - 1 for count in counts.values() if count > 1),
            complete=(not missing and not duplicates and rows_present == total),
        )
        return block, missing, duplicates

    def _group_sums(self, bucket_import: BucketImport, start: datetime, end: datetime, group_by: str) -> Dict[str, tuple]:
        aggregated: Dict[str, List[int]] = {}
        for row in bucket_import.stored_rows:
            moment = _parse_minute(row.bucket_start_utc)
            if moment is None or moment < start or moment >= end:
                continue
            group = row.route if group_by == "route" else row.pod
            slot = aggregated.setdefault(group, [0, 0, 0])
            slot[0] += 1
            slot[1] += row.errors_5xx
            slot[2] += row.requests
        return {group: (value[0], value[1], value[2]) for group, value in aggregated.items()}

    @staticmethod
    def _group_block(group: str, row_count: int, numerator: int, denominator: int, places: int) -> GroupResult:
        return GroupResult(
            group=group,
            row_count=row_count,
            numerator=numerator,
            denominator=denominator,
            ratio=_ratio(numerator, denominator, places),
            zero_denominator=denominator <= 0,
        )

    @staticmethod
    def _window_group_block(group: str, row_count: int, numerator: int, denominator: int, places: int) -> WindowGroupResult:
        return WindowGroupResult(
            group=group,
            row_count=row_count,
            numerator=numerator,
            denominator=denominator,
            ratio=_ratio(numerator, denominator, places),
        )

    def _next_import_id(self) -> str:
        sequence = self.config.import_seq
        while True:
            sequence += 1
            candidate = f"IMP-{sequence}"
            if candidate not in self.config.imports:
                break
        self.config.import_seq = sequence
        return candidate

    def _next_evaluation_id(self) -> str:
        sequence = self.config.evaluation_seq
        while True:
            sequence += 1
            candidate = f"EV-{sequence}"
            if candidate not in self.config.evaluations:
                break
        self.config.evaluation_seq = sequence
        return candidate

    def _next_evidence_id(self) -> str:
        sequence = self.config.evidence_seq
        while True:
            sequence += 1
            candidate = f"EVD-{sequence}"
            if candidate not in self.config.evidences:
                break
        self.config.evidence_seq = sequence
        return candidate

    def _previous_packet_id(self, incident_id: str) -> Optional[str]:
        latest = None
        latest_number = -1
        for evidence_id, packet in self.config.evidences.items():
            if packet.incident_id != incident_id:
                continue
            suffix = evidence_id.rsplit("-", 1)[-1]
            try:
                number = int(suffix)
            except ValueError:
                number = 0
            if number >= latest_number:
                latest_number = number
                latest = evidence_id
        return latest

    def _scope_contains(self, windows: List[WindowSpec], start: datetime, end: datetime) -> bool:
        covered = []
        for window in windows:
            window_start = _parse_minute(window.from_utc)
            window_end = _parse_minute(window.to_utc)
            if window_start is None or window_end is None:
                continue
            if window_start <= start and end <= window_end:
                return True
            covered.append((window_start, window_end))
        cursor = start
        for window_start, window_end in sorted(covered):
            if window_start > cursor:
                return False
            if window_end > cursor:
                cursor = window_end
            if cursor >= end:
                return True
        return cursor >= end

    def _clean_row(self, raw, index: int):
        if not isinstance(raw, dict):
            return None, RejectedRow(index=index, reason="row_not_an_object")
        start = raw.get("bucket_start_utc")
        route = raw.get("route")
        pod = raw.get("pod")
        sample = RejectedRow(
            index=index,
            reason="",
            bucket_start_utc=start if isinstance(start, str) else None,
            route=route if isinstance(route, str) else None,
            pod=pod if isinstance(pod, str) else None,
        )
        if _parse_minute(start) is None:
            sample.reason = "bucket_start_utc_not_whole_minute"
            return None, sample
        if raw.get("service") != SERVICE:
            sample.reason = "service_not_supported"
            return None, sample
        if route not in VALID_ROUTES:
            sample.reason = "route_not_allowed"
            return None, sample
        if pod not in VALID_PODS:
            sample.reason = "pod_not_allowed"
            return None, sample
        requests = _as_int(raw.get("requests"))
        if requests is None or requests < 0:
            sample.reason = "requests_not_non_negative_integer"
            return None, sample
        errors_5xx = _as_int(raw.get("errors_5xx"))
        if errors_5xx is None or errors_5xx < 0:
            sample.reason = "errors_5xx_not_non_negative_integer"
            return None, sample
        errors_4xx = _as_int(raw.get("errors_4xx"))
        if errors_4xx is None or errors_4xx < 0:
            sample.reason = "errors_4xx_not_non_negative_integer"
            return None, sample
        latency = _as_int(raw.get("p95_latency_ms"))
        if latency is None or latency < 0:
            sample.reason = "p95_latency_ms_not_non_negative_integer"
            return None, sample
        if errors_5xx > requests:
            sample.reason = "errors_5xx_exceeds_requests"
            return None, sample
        stored = BucketRow(
            bucket_start_utc=start,
            service=SERVICE,
            route=route,
            pod=pod,
            requests=requests,
            errors_5xx=errors_5xx,
            errors_4xx=errors_4xx,
            p95_latency_ms=latency,
        )
        return stored, None

    # -------------------------------------------------------------------- tools
    @tool
    def get_metric_definition(self, definition_id: str, revision: int) -> dict:
        """Read one stored metric definition at an exact pinned revision.

        There is no implicit latest lookup: an unknown id or revision is refused, so a
        revision drift can never be hidden. Only checkout_5xx_ratio revision 1 exists.

        Args:
            definition_id: Metric definition id, e.g. checkout_5xx_ratio.
            revision: Exact integer definition revision to read, e.g. 1; not a range and not latest.

        Returns:
            The definition record with service, numerator, denominator, unit, value_range,
            rounding, rounding_mode, window_alignment and allowed_group_by, which
            compute_metric_evidence accepts verbatim, or an error envelope.
        """
        if not isinstance(definition_id, str) or not definition_id.strip():
            return self._err("invalid_argument", "definition_id must be a non-empty string", "definition_id")
        wanted = _as_int(revision)
        if wanted is None:
            return self._err("invalid_argument", "revision must be an integer", "revision")
        definition = self.config.definitions.get(definition_id)
        if definition is None or definition.revision != wanted:
            return self._err(
                "not_found",
                f"metric definition {definition_id} revision {wanted} does not exist",
                "revision",
            )
        return definition.model_dump()

    @tool
    def create_bucket_import(
        self,
        file_id: str,
        file_revision: str,
        current_file_revision: str,
        scope_windows: List[Dict[str, str]],
        declared_source_row_count: Optional[int] = None,
    ) -> dict:
        """Open a bounded local import of one bucket file revision before any rows arrive.

        Scope windows are whole-minute inclusive-start / exclusive-end spans, so
        12:20:00Z-12:40:00Z means the 20 buckets 12:20:00Z..12:39:00Z. Windows must be
        exact minute boundaries, from_utc must precede to_utc, windows may not overlap
        and the scope may not exceed 1440 minutes. Nothing is fetched from IncidentFiles:
        file identity and revisions are the operator's strings.

        Args:
            file_id: Bucket file name as listed by IncidentFiles, e.g. checkout-api-buckets-2026-07-20.csv.
            file_revision: Revision of the rows to be appended, e.g. r3, or the stale r2.
            current_file_revision: Revision IncidentFiles currently serves, e.g. r3; recorded as advisory only.
            scope_windows: Array of {from_utc, to_utc} whole-minute objects, disjoint and in scope order.
            declared_source_row_count: Optional row count read from the IncidentFiles listing, e.g. 1440.

        Returns:
            import_id, expected_series_count 12, expected_rows, per-window minutes, status open,
            next_offset 0, rows_stored 0, declared_source_row_count and page_cap 500; feed
            import_id and next_offset to append_bucket_rows.
        """
        for name, value in (
            ("file_id", file_id),
            ("file_revision", file_revision),
            ("current_file_revision", current_file_revision),
        ):
            if not isinstance(value, str) or not value.strip():
                return self._err("invalid_file", f"{name} must be a non-empty string", name)
        if declared_source_row_count is not None:
            declared = _as_int(declared_source_row_count)
            if declared is None or declared < 0:
                return self._err(
                    "invalid_argument",
                    "declared_source_row_count must be an integer >= 0",
                    "declared_source_row_count",
                )
        else:
            declared = None
        if not isinstance(scope_windows, list) or not scope_windows:
            return self._err(
                "window_not_aligned",
                "scope_windows must be a non-empty array of {from_utc, to_utc} objects",
                "scope_windows",
            )
        parsed: List[tuple] = []
        total_minutes = 0
        for index, item in enumerate(scope_windows):
            if not isinstance(item, dict) or "from_utc" not in item or "to_utc" not in item:
                return self._err(
                    "window_not_aligned",
                    f"scope_windows[{index}] must be an object with from_utc and to_utc",
                    "scope_windows",
                )
            start = _parse_minute(item.get("from_utc"))
            if start is None:
                return self._err(
                    "window_not_aligned",
                    f"scope_windows[{index}].from_utc {item.get('from_utc')!r} is not an exact minute boundary YYYY-MM-DDTHH:MM:00Z",
                    "scope_windows",
                )
            end = _parse_minute(item.get("to_utc"))
            if end is None:
                return self._err(
                    "window_not_aligned",
                    f"scope_windows[{index}].to_utc {item.get('to_utc')!r} is not an exact minute boundary YYYY-MM-DDTHH:MM:00Z",
                    "scope_windows",
                )
            if end <= start:
                return self._err(
                    "window_not_aligned",
                    f"scope_windows[{index}].to_utc must be later than from_utc",
                    "scope_windows",
                )
            minutes = int((end - start).total_seconds() // 60)
            total_minutes += minutes
            parsed.append((start, end, minutes, item.get("from_utc"), item.get("to_utc")))
        if total_minutes > MAX_SCOPE_MINUTES:
            return self._err(
                "scope_too_large",
                f"scope covers {total_minutes} minutes; the maximum is {MAX_SCOPE_MINUTES}",
                "scope_windows",
            )
        ordered = sorted(parsed, key=lambda entry: entry[0])
        for previous, current in zip(ordered, ordered[1:]):
            if current[0] < previous[1]:
                return self._err(
                    "window_not_aligned",
                    "scope windows overlap; supply disjoint whole-minute windows",
                    "scope_windows",
                )
        windows = [
            WindowSpec(from_utc=from_text, to_utc=to_text, minutes=minutes, expected_rows=minutes * SERIES_COUNT)
            for _start, _end, minutes, from_text, to_text in parsed
        ]
        expected_rows = sum(window.expected_rows for window in windows)
        bucket_import = BucketImport(
            import_id=self._next_import_id(),
            file_id=file_id,
            file_revision=file_revision,
            revision_current_at_create=(file_revision == current_file_revision),
            scope_windows=windows,
            expected_series_count=SERIES_COUNT,
            expected_rows=expected_rows,
            status="open",
            next_offset=0,
            rows_stored=0,
            unique_keys_present=0,
            pages=[],
            declared_source_row_count=declared,
            created_at=self._now(),
            stored_rows=[],
        )
        self.config.imports[bucket_import.import_id] = bucket_import
        return {
            "import_id": bucket_import.import_id,
            "file_id": bucket_import.file_id,
            "file_revision": bucket_import.file_revision,
            "revision_current_at_create": bucket_import.revision_current_at_create,
            "expected_series_count": bucket_import.expected_series_count,
            "expected_rows": bucket_import.expected_rows,
            "scope_windows": [window.model_dump() for window in bucket_import.scope_windows],
            "status": "open",
            "next_offset": 0,
            "rows_stored": 0,
            "unique_keys_present": 0,
            "declared_source_row_count": bucket_import.declared_source_row_count,
            "page_cap": PAGE_CAP,
            "created_at": bucket_import.created_at,
        }

    @tool
    def append_bucket_rows(self, import_id: str, offset: int, rows: List[Dict[str, Union[str, int]]]) -> dict:
        """Append one bounded page of bucket rows, in file order, to an open import.

        Offset must equal the import's current next_offset, so a retried page cannot
        create false duplicates. Valid rows are stored verbatim (duplicate keys
        included); malformed rows are reported by index with a reason and are not
        stored, so they surface later as missing grid keys. next_offset advances by the
        number of submitted entries, accepted or rejected. A complete import refuses
        further pages; an empty page is accepted and advances nothing.

        Args:
            import_id: Import id from create_bucket_import, e.g. IMP-1.
            offset: Must equal the import's next_offset (0 on the first page).
            rows: At most 500 row objects, each with bucket_start_utc (YYYY-MM-DDTHH:MM:00Z),
                service checkout-api, route and pod enum values, and integer requests,
                errors_5xx, errors_4xx, p95_latency_ms (milliseconds, all >= 0, errors_5xx <= requests).

        Returns:
            status, this page's offset/submitted/accepted/rejected_count with up to 20
            rejected samples, next_offset, rows_stored, unique_keys_present, expected_rows
            and grid_satisfied, or an error envelope that leaves the import unchanged.
        """
        if not isinstance(import_id, str) or not import_id.strip():
            return self._err("invalid_argument", "import_id must be a non-empty string", "import_id")
        bucket_import = self.config.imports.get(import_id)
        if bucket_import is None:
            return self._err("not_found", f"bucket import {import_id} does not exist", "import_id")
        position = _as_int(offset)
        if position is None or position < 0:
            return self._err("invalid_argument", "offset must be an integer >= 0", "offset")
        if not isinstance(rows, list):
            return self._err("invalid_argument", "rows must be an array of row objects", "rows")
        if len(rows) > PAGE_CAP:
            return self._err(
                "page_size_exceeded",
                f"rows holds {len(rows)} entries; the page cap is {PAGE_CAP}",
                "rows",
            )
        if self._analyze(bucket_import)["status"] == "complete":
            return self._err(
                "import_complete",
                f"import {import_id} already covers its expected grid; start a new import to change rows",
                "import_id",
            )
        if position != bucket_import.next_offset:
            return self._err(
                "offset_mismatch",
                f"expected offset {bucket_import.next_offset} but received {position}",
                "offset",
            )
        accepted: List[BucketRow] = []
        page_rejections: List[RejectedRow] = []
        for index, raw in enumerate(rows):
            stored, rejection = self._clean_row(raw, index)
            if stored is None:
                page_rejections.append(rejection)
            else:
                accepted.append(stored)
        bucket_import.stored_rows.extend(accepted)
        bucket_import.next_offset = position + len(rows)
        analysis = self._analyze(bucket_import)
        bucket_import.rows_stored = analysis["rows_stored"]
        bucket_import.unique_keys_present = analysis["unique_keys_present"]
        bucket_import.status = analysis["status"]
        bucket_import.pages.append(
            ImportPage(
                offset=position,
                submitted=len(rows),
                accepted=len(accepted),
                rejected_count=len(page_rejections),
            )
        )
        bucket_import.rejected_total += len(page_rejections)
        for rejection in page_rejections:
            if len(bucket_import.rejected_samples) < REJECT_STORE_LIMIT:
                bucket_import.rejected_samples.append(rejection)
            else:
                bucket_import.rejected_samples_truncated = True
        samples, samples_truncated = _sample(page_rejections, REJECT_SAMPLE_LIMIT)
        return {
            "import_id": import_id,
            "status": bucket_import.status,
            "page": {
                "offset": position,
                "submitted": len(rows),
                "accepted": len(accepted),
                "rejected_count": len(page_rejections),
                "rejected_samples": [sample.model_dump() for sample in samples],
                "rejected_samples_truncated": samples_truncated,
            },
            "next_offset": bucket_import.next_offset,
            "rows_stored": bucket_import.rows_stored,
            "unique_keys_present": bucket_import.unique_keys_present,
            "expected_rows": bucket_import.expected_rows,
            "grid_satisfied": bucket_import.status == "complete",
            "page_cap": PAGE_CAP,
        }

    @tool
    def get_bucket_import(self, import_id: str, row_offset: int = 0, row_limit: int = 200) -> dict:
        """Read an import's derived status, grid counters, page history and a bounded row page.

        Rows read back exactly as accepted, duplicates included, with no normalisation or
        repair. Status is re-derived from the stored rows on every call.

        Args:
            import_id: Import id, e.g. IMP-1.
            row_offset: Zero-based row position of the stored-row page to return; defaults to 0.
            row_limit: Rows to return, 1-500; defaults to 200. Values above 500 are refused.

        Returns:
            The import summary (file identity, status, grid counters, scope windows, page
            history, rejected samples) plus rows_page with rows, returned, next_row_offset
            and truncated so one call never implies the whole file was read.
        """
        if not isinstance(import_id, str) or not import_id.strip():
            return self._err("invalid_argument", "import_id must be a non-empty string", "import_id")
        bucket_import = self.config.imports.get(import_id)
        if bucket_import is None:
            return self._err("not_found", f"bucket import {import_id} does not exist", "import_id")
        position = _as_int(row_offset)
        if position is None or position < 0:
            return self._err("invalid_argument", "row_offset must be an integer >= 0", "row_offset")
        limit = _as_int(row_limit)
        if limit is None or limit < 1:
            return self._err("invalid_argument", "row_limit must be an integer >= 1", "row_limit")
        if limit > ROW_READ_CAP:
            return self._err(
                "page_size_exceeded",
                f"row_limit {limit} exceeds the read cap of {ROW_READ_CAP}; page the rows instead",
                "row_limit",
            )
        analysis = self._analyze(bucket_import)
        stored = bucket_import.stored_rows
        page = stored[position:position + limit]
        next_row_offset = position + len(page)
        return {
            "import_id": bucket_import.import_id,
            "file_id": bucket_import.file_id,
            "file_revision": bucket_import.file_revision,
            "revision_current_at_create": bucket_import.revision_current_at_create,
            "status": analysis["status"],
            "scope_windows": [window.model_dump() for window in bucket_import.scope_windows],
            "expected_rows": bucket_import.expected_rows,
            "expected_series_count": bucket_import.expected_series_count,
            "rows_stored": analysis["rows_stored"],
            "unique_keys_present": analysis["unique_keys_present"],
            "next_offset": bucket_import.next_offset,
            "declared_source_row_count": bucket_import.declared_source_row_count,
            "pages": [page_record.model_dump() for page_record in bucket_import.pages],
            "rejected_total": bucket_import.rejected_total,
            "rejected_samples": [sample.model_dump() for sample in bucket_import.rejected_samples],
            "rejected_samples_truncated": bucket_import.rejected_samples_truncated,
            "created_at": bucket_import.created_at,
            "rows_page": {
                "offset": position,
                "limit": limit,
                "returned": len(page),
                "next_row_offset": next_row_offset,
                "truncated": next_row_offset < len(stored),
                "rows": [row.model_dump() for row in page],
            },
        }

    @tool
    def check_import_completeness(self, import_id: str, current_file_revision: str) -> dict:
        """Run a read-only, re-runnable grid check over an import against a fresh revision.

        The check recomputes from the stored rows on every call and persists nothing, so
        repeated calls return the same answer regardless of any other tool's status. The
        expected grid is every whole minute of each scope window times the 12 series.

        Args:
            import_id: Import to check, e.g. IMP-1.
            current_file_revision: Revision IncidentFiles serves now, read fresh at check
                time, e.g. r3; compared with the import's own file_revision.

        Returns:
            revision_current, a scope block and one block per scope window with expected,
            present, missing and duplicate counts plus bounded samples, and a verdict of
            complete, incomplete, import_incomplete or stale_revision with blockers.
        """
        if not isinstance(import_id, str) or not import_id.strip():
            return self._err("invalid_argument", "import_id must be a non-empty string", "import_id")
        bucket_import = self.config.imports.get(import_id)
        if bucket_import is None:
            return self._err("not_found", f"bucket import {import_id} does not exist", "import_id")
        if not isinstance(current_file_revision, str) or not current_file_revision.strip():
            return self._err(
                "invalid_argument",
                "current_file_revision must be a non-empty string",
                "current_file_revision",
            )
        analysis = self._analyze(bucket_import)
        revision_current = bucket_import.file_revision == current_file_revision
        counts: Dict[tuple, int] = {}
        for row in bucket_import.stored_rows:
            key = (row.bucket_start_utc, row.route, row.pod)
            counts[key] = counts.get(key, 0) + 1
        missing_full = [
            {"bucket_start_utc": key[0], "route": key[1], "pod": key[2]} for key in analysis["missing"]
        ]
        duplicate_full = [
            {"bucket_start_utc": key[0], "route": key[1], "pod": key[2], "occurrences": counts[key]}
            for key in analysis["duplicates"]
        ]
        unexpected_full = [
            {"bucket_start_utc": key[0], "route": key[1], "pod": key[2]} for key in analysis["unexpected"]
        ]
        missing_samples, missing_truncated = _sample(missing_full)
        duplicate_samples, duplicate_truncated = _sample(duplicate_full)
        unexpected_samples, unexpected_truncated = _sample(unexpected_full)
        scope = {
            "expected_rows": len(analysis["expected"]),
            "rows_present": analysis["rows_stored"],
            "unique_keys_present": analysis["unique_keys_present"],
            "missing_count": len(analysis["missing"]),
            "missing_samples": missing_samples,
            "missing_samples_truncated": missing_truncated,
            "duplicate_count": sum(counts[key] - 1 for key in analysis["duplicates"]),
            "duplicate_samples": duplicate_samples,
            "duplicate_samples_truncated": duplicate_truncated,
            "unexpected_row_count": len(analysis["unexpected"]),
            "unexpected_samples": unexpected_samples,
            "unexpected_samples_truncated": unexpected_truncated,
        }
        windows = []
        for window in bucket_import.scope_windows:
            start = _parse_minute(window.from_utc)
            end = _parse_minute(window.to_utc)
            if start is None or end is None:
                continue
            block, _missing, _duplicates = self._window_coverage(bucket_import, start, end)
            windows.append(
                {
                    "from_utc": window.from_utc,
                    "to_utc": window.to_utc,
                    "expected_rows": block.expected_rows,
                    "rows_present": block.rows_present,
                    "missing_count": block.missing_count,
                    "duplicate_count": block.duplicate_count,
                    "complete": block.complete,
                }
            )
        blockers: List[Blocker] = []
        if not revision_current:
            blockers.append(
                Blocker(
                    code="stale_revision",
                    message=(
                        f"import holds {bucket_import.file_revision} but the current file revision is "
                        f"{current_file_revision}"
                    ),
                    field="current_file_revision",
                )
            )
        if analysis["missing"]:
            blockers.append(
                Blocker(
                    code="missing_rows",
                    message=f"{len(analysis['missing'])} of {len(analysis['expected'])} expected grid rows absent",
                    field="scope",
                )
            )
        if analysis["duplicates"]:
            blockers.append(
                Blocker(
                    code="duplicate_rows",
                    message=(
                        f"{len(analysis['duplicates'])} duplicated grid keys retained; duplicate keys are "
                        "reported and never deduplicated"
                    ),
                    field="scope",
                )
            )
        if analysis["unexpected"]:
            blockers.append(
                Blocker(
                    code="unexpected_rows",
                    message=f"{len(analysis['unexpected'])} stored rows fall outside every scope window",
                    field="scope",
                )
            )
        if not revision_current:
            verdict = "stale_revision"
        elif analysis["missing"]:
            verdict = "import_incomplete"
        elif analysis["duplicates"] or analysis["unexpected"]:
            verdict = "incomplete"
        else:
            verdict = "complete"
        return {
            "import_id": bucket_import.import_id,
            "file_id": bucket_import.file_id,
            "file_revision": bucket_import.file_revision,
            "current_file_revision": current_file_revision,
            "revision_current": revision_current,
            "status": analysis["status"],
            "scope": scope,
            "windows": windows,
            "verdict": verdict,
            "blockers": [blocker.model_dump() for blocker in blockers],
        }

    @staticmethod
    def _peer_invalid(peer) -> bool:
        if not isinstance(peer, dict):
            return True
        if not isinstance(peer.get("file_revision"), str) or not peer["file_revision"].strip():
            return True
        if not isinstance(peer.get("group_by"), str) or not peer["group_by"].strip():
            return True
        coverage = peer.get("coverage")
        if not isinstance(coverage, dict) or _as_int(coverage.get("rows_returned")) is None:
            return True
        if not isinstance(peer.get("groups"), list):
            return True
        return False

    @tool
    def compute_metric_evidence(
        self,
        incident_id: str,
        import_id: str,
        definition_id: str,
        definition_revision: int,
        current_file_revision: str,
        incident_window: Dict[str, str],
        baseline_window: Dict[str, str],
        group_by: Literal["route", "pod"],
        target_group: str,
        control_group: Optional[str] = None,
        peer_aggregate: Optional[
            Dict[str, Union[str, int, Dict[str, Union[str, int]], List[Dict[str, Union[str, int]]]]]
        ] = None,
    ) -> dict:
        """Recompute the ratio from imported rows and issue the metrics evidence packet.

        Every count is re-summed from the import's stored rows for the evaluated window and
        group; the peer aggregate is compared only and never supplies a numerator or
        denominator. The call always stores one evaluation: issued with an evidence id when
        the grid, revision, definition, reconciliation and target-group gates all pass, or
        blocked with explicit blockers and evidence_id null, which only a new import and a
        new evaluation can recover from.

        Args:
            incident_id: Incident the evidence is scoped to, e.g. INC-4417.
            import_id: Import holding the rows to sum, e.g. IMP-1.
            definition_id: Metric definition to apply, e.g. checkout_5xx_ratio.
            definition_revision: Exact definition revision to pin, e.g. 1.
            current_file_revision: Revision IncidentFiles serves now, e.g. r3; the import must match it.
            incident_window: {from_utc, to_utc} whole-minute inclusive-start / exclusive-end,
                e.g. 2026-07-20T12:20:00Z to 2026-07-20T12:40:00Z (240 expected rows).
            baseline_window: {from_utc, to_utc} for the target group's comparison period,
                e.g. 2026-07-20T11:00:00Z to 2026-07-20T11:20:00Z.
            group_by: Dimension to group by, route or pod; must be allowed by the definition.
            target_group: Group value whose incident ratio is the causal metric, e.g. card-payment.
            control_group: Optional unaffected group read over the incident window, e.g. wallet-payment.
            peer_aggregate: IncidentFiles packet {file_revision, group_by,
                coverage{bucket_from_utc,bucket_to_utc,series_count,rows_returned}, groups[{group,
                numerator, denominator}]}, compared only.

        Returns:
            evaluation (id, groups with exact numerator/denominator and 4 dp ratio, baseline,
            control, coverage, reconciliation, status, blockers) and evidence (the immutable
            packet with evidence_id, or null when blocked); cite evidence_id downstream.
        """
        if not isinstance(incident_id, str) or not incident_id.strip():
            return self._err("invalid_incident", "incident_id must be a non-empty string", "incident_id")
        if not isinstance(import_id, str) or not import_id.strip():
            return self._err("invalid_argument", "import_id must be a non-empty string", "import_id")
        bucket_import = self.config.imports.get(import_id)
        if bucket_import is None:
            return self._err("not_found", f"bucket import {import_id} does not exist", "import_id")
        if not isinstance(current_file_revision, str) or not current_file_revision.strip():
            return self._err(
                "invalid_argument",
                "current_file_revision must be a non-empty string read from the IncidentFiles listing",
                "current_file_revision",
            )
        wanted_revision = _as_int(definition_revision)
        if wanted_revision is None:
            return self._err("invalid_argument", "definition_revision must be an integer", "definition_revision")
        definition = self.config.definitions.get(definition_id) if isinstance(definition_id, str) else None
        if definition is None or definition.revision != wanted_revision:
            return self._err(
                "not_found",
                f"metric definition {definition_id} revision {wanted_revision} does not exist",
                "definition_revision",
            )
        if not isinstance(group_by, str) or group_by not in definition.allowed_group_by:
            return self._err(
                "group_not_allowed",
                f"group_by {group_by!r} is not allowed by {definition.definition_id} revision "
                f"{definition.revision}; allowed values: {list(definition.allowed_group_by)}",
                "group_by",
            )
        bounds = []
        for name, window in (("incident_window", incident_window), ("baseline_window", baseline_window)):
            if not isinstance(window, dict):
                return self._err("window_not_aligned", f"{name} must be an object with from_utc and to_utc", name)
            start = _parse_minute(window.get("from_utc"))
            if start is None:
                return self._err(
                    "window_not_aligned",
                    f"{name}.from_utc {window.get('from_utc')!r} is not an exact minute boundary YYYY-MM-DDTHH:MM:00Z",
                    name,
                )
            end = _parse_minute(window.get("to_utc"))
            if end is None:
                return self._err(
                    "window_not_aligned",
                    f"{name}.to_utc {window.get('to_utc')!r} is not an exact minute boundary YYYY-MM-DDTHH:MM:00Z",
                    name,
                )
            if end <= start:
                return self._err("window_not_aligned", f"{name}.to_utc must be later than from_utc", name)
            bounds.append((start, end))
        (incident_from, incident_to), (baseline_from, baseline_to) = bounds
        if not self._scope_contains(bucket_import.scope_windows, incident_from, incident_to):
            return self._err(
                "window_outside_scope",
                f"incident_window {incident_window.get('from_utc')}-{incident_window.get('to_utc')} is not covered "
                f"by the import's scope windows",
                "incident_window",
            )
        if not self._scope_contains(bucket_import.scope_windows, baseline_from, baseline_to):
            return self._err(
                "window_outside_scope",
                f"baseline_window {baseline_window.get('from_utc')}-{baseline_window.get('to_utc')} is not "
                f"covered by the import's scope windows",
                "baseline_window",
            )
        if not isinstance(target_group, str) or not target_group.strip():
            return self._err("invalid_argument", "target_group must be a non-empty string", "target_group")
        if control_group is not None and (not isinstance(control_group, str) or not control_group.strip()):
            return self._err("invalid_argument", "control_group must be a non-empty string when supplied", "control_group")
        if peer_aggregate is not None and self._peer_invalid(peer_aggregate):
            return self._err(
                "invalid_peer_aggregate",
                "peer_aggregate must carry file_revision, group_by, coverage.rows_returned and a groups array",
                "peer_aggregate",
            )

        places = definition.rounding
        incident_block, _incident_missing, _incident_duplicates = self._window_coverage(
            bucket_import, incident_from, incident_to
        )
        baseline_block, _baseline_missing, _baseline_duplicates = self._window_coverage(
            bucket_import, baseline_from, baseline_to
        )
        incident_sums = self._group_sums(bucket_import, incident_from, incident_to, group_by)
        baseline_sums = self._group_sums(bucket_import, baseline_from, baseline_to, group_by)
        groups = [
            self._group_block(group, incident_sums[group][0], incident_sums[group][1], incident_sums[group][2], places)
            for group in sorted(incident_sums)
        ]
        target_incident = incident_sums.get(target_group)
        baseline_block_result = None
        if target_group in baseline_sums:
            target_baseline = baseline_sums[target_group]
            baseline_block_result = self._window_group_block(
                target_group, target_baseline[0], target_baseline[1], target_baseline[2], places
            )
        control_block_result = None
        if control_group is not None and control_group in incident_sums:
            control_values = incident_sums[control_group]
            control_block_result = self._window_group_block(
                control_group, control_values[0], control_values[1], control_values[2], places
            )

        if peer_aggregate is None:
            reconciliation = Reconciliation(peer_supplied=False, result="peer_missing")
        else:
            coverage = peer_aggregate.get("coverage") if isinstance(peer_aggregate.get("coverage"), dict) else {}
            peer_map: Dict[str, dict] = {}
            for entry in peer_aggregate.get("groups") or []:
                if isinstance(entry, dict) and isinstance(entry.get("group"), str):
                    peer_map.setdefault(entry["group"], entry)
            mismatches: List[CountMismatch] = []
            compared = 0
            counts_match = True
            for group in sorted(incident_sums):
                compared += 1
                _row_count, numerator, denominator = incident_sums[group]
                entry = peer_map.get(group)
                if entry is None:
                    counts_match = False
                    mismatches.append(CountMismatch(group=group, numerator=numerator, denominator=denominator))
                    continue
                peer_numerator = _as_int(entry.get("numerator"))
                peer_denominator = _as_int(entry.get("denominator"))
                if peer_numerator != numerator or peer_denominator != denominator:
                    counts_match = False
                    mismatches.append(
                        CountMismatch(
                            group=group,
                            peer_numerator=peer_numerator,
                            peer_denominator=peer_denominator,
                            numerator=numerator,
                            denominator=denominator,
                        )
                    )
            revision_match = peer_aggregate.get("file_revision") == bucket_import.file_revision
            group_match = peer_aggregate.get("group_by") == group_by
            window_match = (
                _parse_minute(coverage.get("bucket_from_utc")) == incident_from
                and _parse_minute(coverage.get("bucket_to_utc")) == incident_to
            )
            series_match = _as_int(coverage.get("series_count")) == SERIES_COUNT
            rows_match = _as_int(coverage.get("rows_returned")) == incident_block.rows_present
            matched = (
                revision_match and group_match and window_match and series_match and rows_match and counts_match
            )
            reconciliation = Reconciliation(
                peer_supplied=True,
                query_id=peer_aggregate.get("query_id") if isinstance(peer_aggregate.get("query_id"), str) else None,
                file_revision_match=revision_match,
                group_by_match=group_match,
                window_match=window_match,
                series_count_match=series_match,
                rows_returned_match=rows_match,
                groups_compared=compared,
                count_mismatches=mismatches,
                result="matched" if matched else "mismatch",
            )

        coverage_pair = CoveragePair(incident=incident_block, baseline=baseline_block)
        blockers: List[Blocker] = []

        def add_blocker(code: str, message: str, field: str) -> None:
            if any(existing.code == code and existing.field == field for existing in blockers):
                return
            blockers.append(Blocker(code=code, message=message, field=field))

        revision_current = bucket_import.file_revision == current_file_revision
        if not revision_current:
            add_blocker(
                "stale_revision",
                f"import holds {bucket_import.file_revision} but the current file revision is {current_file_revision}",
                "current_file_revision",
            )
        analysis = self._analyze(bucket_import)
        if analysis["status"] != "complete":
            if analysis["missing"]:
                add_blocker(
                    "grid_incomplete",
                    f"{len(analysis['missing'])} of {len(analysis['expected'])} expected scope rows are absent from "
                    f"import {import_id}",
                    "scope",
                )
            if analysis["duplicates"]:
                add_blocker(
                    "duplicate_rows",
                    f"{len(analysis['duplicates'])} duplicated grid keys are retained in import {import_id}",
                    "scope",
                )
            if analysis["unexpected"]:
                add_blocker(
                    "unexpected_rows",
                    f"{len(analysis['unexpected'])} stored rows fall outside every scope window",
                    "scope",
                )
            if not analysis["missing"] and not analysis["duplicates"] and not analysis["unexpected"]:
                add_blocker("grid_incomplete", f"import {import_id} stores no rows", "scope")
        if not incident_block.complete:
            if incident_block.missing_count:
                add_blocker(
                    "insufficient_incident_rows",
                    f"{incident_block.missing_count} of {incident_block.expected_rows} incident-window grid rows are "
                    "missing",
                    "incident_window",
                )
            if incident_block.duplicate_count:
                add_blocker(
                    "duplicate_rows",
                    f"{incident_block.duplicate_count} duplicated incident-window rows are retained",
                    "incident_window",
                )
        if not baseline_block.complete:
            if baseline_block.missing_count:
                add_blocker(
                    "insufficient_baseline_rows",
                    f"{baseline_block.missing_count} of {baseline_block.expected_rows} baseline-window grid rows are "
                    "missing",
                    "baseline_window",
                )
            if baseline_block.duplicate_count:
                add_blocker(
                    "duplicate_rows",
                    f"{baseline_block.duplicate_count} duplicated baseline-window rows are retained",
                    "baseline_window",
                )
        if reconciliation.result == "peer_missing":
            add_blocker(
                "peer_aggregate_missing",
                "no IncidentFiles aggregate packet was supplied, so the recomputed counts cannot be reconciled",
                "peer_aggregate",
            )
        elif reconciliation.result != "matched":
            add_blocker(
                "reconciliation_mismatch",
                "the peer aggregate disagrees with the imported rows or their revision, group_by, window, series "
                "count or rows_returned",
                "peer_aggregate",
            )
        if target_incident is None:
            add_blocker(
                "target_group_absent",
                f"target group {target_group!r} has no rows in the incident window under group_by {group_by}",
                "target_group",
            )
        elif target_incident[2] <= 0:
            add_blocker(
                "zero_denominator",
                f"target group {target_group!r} sums requests to 0 over the incident window; the ratio is null",
                "target_group",
            )

        evaluation_id = self._next_evaluation_id()
        status = "issued" if not blockers else "blocked"
        evidence_id = self._next_evidence_id() if status == "issued" else None
        incident_eval_window = EvalWindow(from_utc=incident_window.get("from_utc"), to_utc=incident_window.get("to_utc"))
        baseline_eval_window = EvalWindow(from_utc=baseline_window.get("from_utc"), to_utc=baseline_window.get("to_utc"))
        evaluation = MetricEvaluation(
            evaluation_id=evaluation_id,
            incident_id=incident_id,
            definition_id=definition.definition_id,
            definition_revision=definition.revision,
            import_id=bucket_import.import_id,
            file_id=bucket_import.file_id,
            file_revision=bucket_import.file_revision,
            revision_current=revision_current,
            incident_window=incident_eval_window,
            baseline_window=baseline_eval_window,
            group_by=group_by,
            target_group=target_group,
            control_group=control_group,
            groups=groups,
            baseline=baseline_block_result,
            control=control_block_result,
            coverage=coverage_pair,
            reconciliation=reconciliation,
            status=status,
            blockers=blockers,
            evidence_id=evidence_id,
            created_at=self._now(),
        )
        self.config.evaluations[evaluation_id] = evaluation
        evidence_payload = None
        if status == "issued":
            packet = MetricsEvidencePacket(
                evidence_id=evidence_id,
                evaluation_id=evaluation_id,
                incident_id=incident_id,
                definition_id=definition.definition_id,
                definition_revision=definition.revision,
                file_id=bucket_import.file_id,
                file_revision=bucket_import.file_revision,
                incident_window=incident_eval_window,
                baseline_window=baseline_eval_window,
                groups=groups,
                baseline=baseline_block_result,
                control=control_block_result,
                unit=definition.unit,
                rounding=definition.rounding,
                rounding_mode=definition.rounding_mode,
                coverage=coverage_pair,
                reconciliation=reconciliation,
                issued_at=self._now(),
                supersedes=self._previous_packet_id(incident_id),
            )
            self.config.evidences[evidence_id] = packet
            evidence_payload = packet.model_dump()
        return {"evaluation": evaluation.model_dump(), "evidence": evidence_payload}

    @tool
    def get_metric_evaluation(self, evaluation_id: str) -> dict:
        """Read a stored evaluation by id, whether it was issued or blocked.

        Read-only: it never changes a status or an evidence id, so a blocked attempt that
        produced no evidence still has a readable record of its recomputed groups, coverage
        and exact blockers.

        Args:
            evaluation_id: Evaluation id from compute_metric_evidence, e.g. EV-1 or a blocked EV-2.

        Returns:
            The stored evaluation with groups, baseline, control, coverage, reconciliation,
            status, blockers and evidence_id (null when blocked), or a not_found error envelope.
        """
        if not isinstance(evaluation_id, str) or not evaluation_id.strip():
            return self._err("invalid_argument", "evaluation_id must be a non-empty string", "evaluation_id")
        evaluation = self.config.evaluations.get(evaluation_id)
        if evaluation is None:
            return self._err("not_found", f"metric evaluation {evaluation_id} does not exist", "evaluation_id")
        return evaluation.model_dump()

    @tool
    def get_metrics_evidence(self, evidence_id: str) -> dict:
        """Read an issued metrics evidence packet by id so a report can cite it.

        Read-only and independent of any other member's status: it neither re-verifies nor
        mutates, so counts and pinned revisions read back exactly as issued even after the
        packet has aged out. Blocked evaluations have no evidence id, so only issued packets
        are readable here.

        Args:
            evidence_id: Evidence packet id from compute_metric_evidence, e.g. EVD-1.

        Returns:
            The immutable packet with pinned definition and file revisions, groups carrying
            exact numerator/denominator and the 4 dp ratio, baseline, control, coverage,
            reconciliation, issued_at and supersedes, or a not_found error envelope.
        """
        if not isinstance(evidence_id, str) or not evidence_id.strip():
            return self._err("invalid_argument", "evidence_id must be a non-empty string", "evidence_id")
        packet = self.config.evidences.get(evidence_id)
        if packet is None:
            return self._err("not_found", f"metrics evidence {evidence_id} does not exist", "evidence_id")
        return packet.model_dump()

    @staticmethod
    def _infer_group_by(packet: MetricsEvidencePacket) -> str:
        names = [group.group for group in packet.groups]
        if names and all(name in VALID_ROUTES for name in names):
            return "route"
        if names and all(name in VALID_PODS for name in names):
            return "pod"
        return "route"

    @tool
    def recheck_metrics_evidence(self, evidence_id: str, current_file_revision: str) -> dict:
        """Independently verify an issued packet against its stored rows and a fresh revision.

        The required post-success coverage check: it recomputes every packet group plus the
        baseline and control from the rows stored in the packet's import, compares exact
        counts and 4 dp ratios, and checks revision currency, definition currency, grid
        completeness and duplicate freedom. It persists nothing, so the packet, import and
        definition stay unchanged and the packet keeps its original counts and issued_at.

        Args:
            evidence_id: Issued packet to verify, e.g. EVD-1.
            current_file_revision: Revision IncidentFiles serves now, read fresh at recheck
                time, e.g. r3; a later r4 makes the packet fail as stale.

        Returns:
            revision_current, definition_current, grid_complete, duplicate_free,
            recomputed_groups, packet_matches_recomputation, valid and blockers
            (stale_revision, definition_superseded, grid_incomplete, duplicate_rows,
            recomputation_mismatch).
        """
        if not isinstance(evidence_id, str) or not evidence_id.strip():
            return self._err("invalid_argument", "evidence_id must be a non-empty string", "evidence_id")
        packet = self.config.evidences.get(evidence_id)
        if packet is None:
            return self._err("not_found", f"metrics evidence {evidence_id} does not exist", "evidence_id")
        if not isinstance(current_file_revision, str) or not current_file_revision.strip():
            return self._err(
                "invalid_argument",
                "current_file_revision must be a non-empty string",
                "current_file_revision",
            )
        evaluation = self.config.evaluations.get(packet.evaluation_id)
        bucket_import = self.config.imports.get(evaluation.import_id) if evaluation is not None else None
        definition = self.config.definitions.get(packet.definition_id)
        current_definition_revision = definition.revision if definition is not None else None
        definition_current = definition is not None and definition.revision == packet.definition_revision
        revision_current = packet.file_revision == current_file_revision
        blockers: List[Blocker] = []

        def add_blocker(code: str, message: str, field: str) -> None:
            if any(existing.code == code and existing.field == field for existing in blockers):
                return
            blockers.append(Blocker(code=code, message=message, field=field))

        incident_from = _parse_minute(packet.incident_window.from_utc)
        incident_to = _parse_minute(packet.incident_window.to_utc)
        baseline_from = _parse_minute(packet.baseline_window.from_utc)
        baseline_to = _parse_minute(packet.baseline_window.to_utc)
        recomputed_groups: List[dict] = []
        packet_matches = True
        grid_complete = False
        duplicate_free = False
        places = packet.rounding
        if bucket_import is None or None in (incident_from, incident_to, baseline_from, baseline_to):
            packet_matches = False
            add_blocker(
                "grid_incomplete",
                "the rows behind this packet are no longer stored, so its coverage cannot be recomputed",
                "evidence_id",
            )
        else:
            incident_block, _missing, _duplicates = self._window_coverage(bucket_import, incident_from, incident_to)
            baseline_block, _b_missing, _b_duplicates = self._window_coverage(
                bucket_import, baseline_from, baseline_to
            )
            grid_complete = incident_block.complete and baseline_block.complete
            duplicate_free = incident_block.duplicate_count == 0 and baseline_block.duplicate_count == 0
            group_by = evaluation.group_by if evaluation is not None else self._infer_group_by(packet)
            incident_sums = self._group_sums(bucket_import, incident_from, incident_to, group_by)
            baseline_sums = self._group_sums(bucket_import, baseline_from, baseline_to, group_by)
            for entry in packet.groups:
                values = incident_sums.get(entry.group)
                if values is None:
                    recomputed_groups.append(
                        {"group": entry.group, "numerator": 0, "denominator": 0, "ratio": None}
                    )
                    packet_matches = False
                    continue
                ratio = _ratio(values[1], values[2], places)
                recomputed_groups.append(
                    {"group": entry.group, "numerator": values[1], "denominator": values[2], "ratio": ratio}
                )
                if values[1] != entry.numerator or values[2] != entry.denominator or ratio != entry.ratio:
                    packet_matches = False
            if packet.baseline is not None:
                values = baseline_sums.get(packet.baseline.group)
                if values is None:
                    packet_matches = False
                else:
                    ratio = _ratio(values[1], values[2], places)
                    if (
                        values[1] != packet.baseline.numerator
                        or values[2] != packet.baseline.denominator
                        or ratio != packet.baseline.ratio
                    ):
                        packet_matches = False
            if packet.control is not None:
                values = incident_sums.get(packet.control.group)
                if values is None:
                    packet_matches = False
                else:
                    ratio = _ratio(values[1], values[2], places)
                    if (
                        values[1] != packet.control.numerator
                        or values[2] != packet.control.denominator
                        or ratio != packet.control.ratio
                    ):
                        packet_matches = False
            if not grid_complete:
                add_blocker(
                    "grid_incomplete",
                    f"the packet's incident or baseline window no longer covers its whole-minute 12-series grid "
                    f"({incident_block.missing_count} incident and {baseline_block.missing_count} baseline keys missing)",
                    "evidence_id",
                )
            if not duplicate_free:
                add_blocker(
                    "duplicate_rows",
                    "the packet's incident or baseline window retains duplicated grid keys",
                    "evidence_id",
                )
        if not revision_current:
            add_blocker(
                "stale_revision",
                f"packet is pinned to {packet.file_revision} but the current file revision is {current_file_revision}",
                "current_file_revision",
            )
        if not definition_current:
            add_blocker(
                "definition_superseded",
                f"packet pins {packet.definition_id} revision {packet.definition_revision} but the stored definition is "
                f"revision {current_definition_revision}",
                "definition_revision",
            )
        if not packet_matches:
            add_blocker(
                "recomputation_mismatch",
                "the stored rows no longer reproduce the packet's integer counts and ratios",
                "evidence_id",
            )
        valid = revision_current and definition_current and grid_complete and duplicate_free and packet_matches
        return {
            "evidence_id": packet.evidence_id,
            "evaluation_id": packet.evaluation_id,
            "incident_id": packet.incident_id,
            "checked_at": self._now(),
            "file_revision": packet.file_revision,
            "current_file_revision": current_file_revision,
            "revision_current": revision_current,
            "definition_revision": packet.definition_revision,
            "current_definition_revision": current_definition_revision,
            "definition_current": definition_current,
            "grid_complete": grid_complete,
            "duplicate_free": duplicate_free,
            "recomputed_groups": recomputed_groups,
            "packet_matches_recomputation": packet_matches,
            "valid": valid,
            "blockers": [blocker.model_dump() for blocker in blockers],
        }


DATABASE_SCHEMA = [
    NumeratorSpec,
    DenominatorSpec,
    ValueRange,
    MetricDefinition,
    WindowSpec,
    BucketRow,
    RejectedRow,
    ImportPage,
    BucketImport,
    GroupResult,
    WindowGroupResult,
    CoverageBlock,
    CoveragePair,
    CountMismatch,
    Reconciliation,
    Blocker,
    EvalWindow,
    MetricEvaluation,
    MetricsEvidencePacket,
    MetricsState,
]

TOOL_CLASS = IncidentMetrics
