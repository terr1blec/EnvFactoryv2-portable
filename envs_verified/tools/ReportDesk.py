"""ReportDesk — the delivery lead's numbered-deliverable desk at Bellwether Data Workshop."""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is present on supported runtimes
    from zoneinfo import ZoneInfo

    _WORKSHOP_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _WORKSHOP_TZ = timezone(timedelta(hours=-5), "CDT")

TIME_ZONE_NAME = "America/Chicago"
UTC = timezone.utc

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_MEDIA_TYPE = "application/pdf"

DELIVERABLE_FORMATS = {"xlsx": XLSX_MEDIA_TYPE, "pdf": PDF_MEDIA_TYPE}
TERMINAL_CODES = ("DUL", "SUP", "CLQ")
REASON_CODES = ("WX", "DRV", "DOCK", "MECH", "CUST", "")
DELIVERY_METHODS = ("email", "secure_link", "portal_upload")
VERSION_STATUSES = ("assembled", "delivered", "superseded", "voided")
SUPERSESSION_REASONS = ("corrected_input", "revised_brief", "revised_figures", "client_revision_request")
VOID_REASONS = ("wrong_case", "wrong_run", "duplicate_assembly", "assembled_in_error")
DELIVERY_VOID_REASONS = ("wrong_recipient", "wrong_method", "wrong_instant", "duplicate_delivery")
RESPONSE_TYPES = ("accepted", "revision_requested")
RESPONSE_CATEGORIES = ("corrected_input", "figures", "presentation", "scope", "other")
UNIT_CODES = ("minute", "hour", "pound", "kilogram", "mile", "kilometre", "count")
RUN_STATUSES = ("succeeded", "failed")
DATASET_STANDINGS = ("published", "superseded", "withdrawn", "stale_input")
QUERY_STANDINGS = ("active", "superseded", "void")


class _Refusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    @property
    def payload(self) -> Dict[str, object]:
        body: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        return {"error": body}


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be an RFC 3339 date-time string", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_argument", f"{field} must be an RFC 3339 date-time with offset", field)
    if parsed.tzinfo is None:
        raise _Refusal("invalid_argument", f"{field} must carry a UTC offset", field)
    return parsed.astimezone(UTC)


def _fmt_utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_local(moment: datetime) -> str:
    return moment.astimezone(_WORKSHOP_TZ).isoformat(timespec="seconds")


def _parse_day(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a YYYY-MM-DD date string", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal("invalid_argument", f"{field} must be a YYYY-MM-DD calendar date", field)
    if parsed.isoformat() != value:
        raise _Refusal("invalid_argument", f"{field} must be a YYYY-MM-DD calendar date", field)
    return parsed


def _text(value: object, field: str, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string", field)
    if not allow_blank and value.strip() == "":
        raise _Refusal("invalid_argument", f"{field} must not be blank", field)
    return value


def _integer(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be at least {minimum}", field)
    return value


def _number(value: object, field: str) -> Union[int, float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_argument", f"{field} must be a number", field)
    probe = float(value)
    if probe != probe or probe in (float("inf"), float("-inf")):
        raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
    return value


def _items(value: object, field: str) -> List[object]:
    if not isinstance(value, list):
        raise _Refusal("invalid_argument", f"{field} must be an array", field)
    return value


def _choice(value: object, field: str, allowed: tuple) -> str:
    if not isinstance(value, str) or value not in allowed:
        listed = ", ".join(repr(entry) for entry in allowed)
        raise _Refusal("invalid_argument", f"{field} must be one of {listed}", field)
    return value


def _basename(relative_path: str) -> str:
    return relative_path.rsplit("/", 1)[-1]


# --------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------


class ClientContact(BaseModel):
    contact_reference: str
    role_code: str
    name: str
    email: str
    status: Literal["active", "superseded"] = "active"
    superseded_by: Optional[str] = None


class CaseMirror(BaseModel):
    case_reference: str
    client_reference: str
    client_name: str
    engagement_title: str
    case_status: str
    analysis_window_start: str
    analysis_window_end: str
    terminal_scope: List[Literal["DUL", "SUP", "CLQ"]]
    reason_code_scope: List[Literal["WX", "DRV", "DOCK", "MECH", "CUST", ""]]
    dwell_capture_unit: Literal["minute"] = "minute"
    dwell_reporting_unit: Literal["hour"] = "hour"
    weight_unit: Literal["pound"] = "pound"
    distance_unit: Literal["mile"] = "mile"
    deliverable_formats: List[Literal["xlsx", "pdf"]]
    deliverable_due_at: str
    deliverable_due_at_local: str
    contacts: List[ClientContact]
    recorded_at: str
    refreshed_at: str


class TableRowCount(BaseModel):
    table_name: str
    row_count: int = Field(ge=0)


class DatasetVersionMirror(BaseModel):
    dataset_version_reference: str
    case_reference: str
    version_number: int = Field(ge=1)
    status: Literal["published", "superseded", "withdrawn", "stale_input"]
    supersedes_version_reference: Optional[str] = None
    superseded_by_version_reference: Optional[str] = None
    supersession_reason_code: Optional[str] = None
    published_at: str
    manifest_digest: str
    table_count: int = Field(ge=0)
    total_row_count: int = Field(ge=0)
    table_row_counts: List[TableRowCount]
    recorded_at: str
    refreshed_at: str


class QueryColumn(BaseModel):
    name: str
    type: str
    unit_code: Optional[str] = None


class QueryResultMirror(BaseModel):
    query_version_key: str
    query_reference: str
    version_number: int = Field(ge=1)
    case_reference: str
    query_kind: Literal["filtered_rows", "grouped_aggregation"]
    standing: Literal["active", "superseded", "void"]
    dataset_version_reference: str
    columns: List[QueryColumn]
    row_count: int = Field(ge=0)
    group_count: int = Field(ge=0)
    grouping_labels: List[str]
    checksum_algorithm: str
    checksum_value: str
    completed_at: str
    recorded_at: str
    refreshed_at: str


class CalcResult(BaseModel):
    result_label: str
    value: Union[int, float]
    unit_code: Literal["minute", "hour", "pound", "kilogram", "mile", "kilometre", "count"]
    unit_symbol: str
    percentile: Optional[float] = None
    method_code: Optional[str] = None


class CalculationMirror(BaseModel):
    calculation_reference: str
    case_reference: str
    calculation_kind: str
    title: str
    group_label: str
    group_label_blank: bool
    status: Literal["active", "superseded", "void"]
    source_unit_code: str
    target_unit_code: str
    results: List[CalcResult]
    created_at: str
    recorded_at: str
    refreshed_at: str


class RunGeneratedFile(BaseModel):
    relative_path: str
    size_bytes: int = Field(ge=0)
    sha256: str
    media_type: str
    change_kind: Literal["created", "changed"]


class RunReferenceMirror(BaseModel):
    run_reference: str
    case_reference: str
    command: str
    working_directory: str
    status: Literal["succeeded", "failed"]
    exit_status: int
    started_at: str
    completed_at: str
    stdout: str
    stderr: str
    generated_files: List[RunGeneratedFile]
    recorded_at: str
    refreshed_at: str


class QueryCitation(BaseModel):
    query_reference: str
    version_number: int = Field(ge=1)
    query_kind: Literal["filtered_rows", "grouped_aggregation"]
    checksum_algorithm: str
    checksum_value: str
    row_count: int = Field(ge=0)
    group_count: int = Field(ge=0)


class CalcCitationResult(BaseModel):
    result_label: str
    value: Union[int, float]
    unit_code: str
    unit_symbol: str
    percentile: Optional[float] = None


class CalculationCitation(BaseModel):
    calculation_reference: str
    title: str
    group_label: str
    group_label_blank: bool
    source_unit_code: str
    target_unit_code: str
    results: List[CalcCitationResult]


class DeliverableFile(BaseModel):
    format_code: Literal["xlsx", "pdf"]
    media_type: str
    file_name: str
    size_bytes: int = Field(ge=0)
    sha256: str
    source_run_path: str
    byte_identical_to_run_output: bool


class ReadinessFinding(BaseModel):
    check_code: str
    status: Literal["passed", "failed"]
    message: str


class DeliverableVersion(BaseModel):
    deliverable_version_reference: str
    case_reference: str
    version_number: int = Field(ge=1)
    status: Literal["assembled", "delivered", "superseded", "voided"]
    dataset_version_reference: str
    dataset_version_number: int = Field(ge=1)
    dataset_manifest_digest: str
    query_result_citations: List[QueryCitation]
    calculation_citations: List[CalculationCitation]
    run_reference: str
    run_command: str
    run_exit_status: int
    files: List[DeliverableFile]
    deliverable_due_at: str
    assembled_at: str
    assembled_at_local: str
    assembled_by: str
    readiness_findings: List[ReadinessFinding]
    supersedes_version_number: Optional[int] = None
    superseded_by_version_number: Optional[int] = None
    supersession_reason_code: Optional[str] = None
    supersession_note: Optional[str] = None
    superseded_at: Optional[str] = None
    client_response_reference: Optional[str] = None
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    voided_at: Optional[str] = None


class DeliveryRecord(BaseModel):
    delivery_reference: str
    case_reference: str
    deliverable_version_reference: str
    deliverable_version_number: int = Field(ge=1)
    recipient_contact_reference: str
    recipient_name: str
    recipient_email: str
    method_code: Literal["email", "secure_link", "portal_upload"]
    delivered_at: str
    delivered_at_local: str
    delivered_late: bool
    recorded_at: str
    note: Optional[str] = None
    status: Literal["recorded", "voided"]
    voided_at: Optional[str] = None
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None


class ClientResponseMirror(BaseModel):
    response_reference: str
    case_reference: str
    response_type: Literal["accepted", "revision_requested"]
    deliverable_version_reference: str
    deliverable_version_number: int = Field(ge=1)
    stated_by_contact_reference: str
    stated_by_name: str
    stated_at: str
    received_at: str
    request_category: Optional[str] = None
    reason_text: Optional[str] = None
    affected_area: Optional[str] = None
    addressed_by_deliverable_version_reference: Optional[str] = None
    recorded_at: str
    refreshed_at: str


class DeliverableEvent(BaseModel):
    case_reference: str
    event_type: Literal[
        "assembled",
        "superseded",
        "voided",
        "delivered",
        "delivery_voided",
        "client_response_mirrored",
    ]
    at: str
    deliverable_version_reference: Optional[str] = None
    delivery_reference: Optional[str] = None
    reason_code: Optional[str] = None
    peer_reference: Optional[str] = None


class ReportDeskState(BaseModel):
    """Complete ReportDesk state: peer mirrors plus local deliverable history."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Desk clock, an RFC 3339 UTC instant (09:00 America/Chicago on 20 July 2026).",
    )
    case_mirrors: Dict[str, CaseMirror] = Field(default_factory=dict)
    dataset_versions: Dict[str, DatasetVersionMirror] = Field(default_factory=dict)
    query_results: Dict[str, QueryResultMirror] = Field(default_factory=dict)
    calculations: Dict[str, CalculationMirror] = Field(default_factory=dict)
    runs: Dict[str, RunReferenceMirror] = Field(default_factory=dict)
    deliverable_versions: Dict[str, DeliverableVersion] = Field(default_factory=dict)
    deliveries: Dict[str, DeliveryRecord] = Field(default_factory=dict)
    client_responses: Dict[str, ClientResponseMirror] = Field(default_factory=dict)
    deliverable_events: List[DeliverableEvent] = Field(default_factory=list)


AUTHORING_POLICY = {
    "seed": [
        "/case_mirrors",
        "/dataset_versions",
        "/query_results",
        "/calculations",
        "/runs",
        "/deliverable_versions",
        "/deliveries",
        "/client_responses",
        "/deliverable_events",
    ],
    "advance": [
        "/case_mirrors",
        "/dataset_versions",
        "/query_results",
        "/calculations",
        "/runs",
        "/client_responses",
    ],
    "protected": [
        "/deliverable_versions/*/deliverable_version_reference",
        "/deliverable_versions/*/case_reference",
        "/deliverable_versions/*/version_number",
        "/deliverable_versions/*/dataset_version_reference",
        "/deliverable_versions/*/dataset_version_number",
        "/deliverable_versions/*/dataset_manifest_digest",
        "/deliverable_versions/*/query_result_citations",
        "/deliverable_versions/*/calculation_citations",
        "/deliverable_versions/*/run_reference",
        "/deliverable_versions/*/run_command",
        "/deliverable_versions/*/run_exit_status",
        "/deliverable_versions/*/files",
        "/deliverable_versions/*/deliverable_due_at",
        "/deliverable_versions/*/assembled_at",
        "/deliverable_versions/*/assembled_at_local",
        "/deliverable_versions/*/assembled_by",
        "/deliverable_versions/*/readiness_findings",
        "/deliveries/*/delivery_reference",
        "/deliveries/*/case_reference",
        "/deliveries/*/deliverable_version_reference",
        "/deliveries/*/recipient_contact_reference",
        "/deliveries/*/recipient_name",
        "/deliveries/*/recipient_email",
        "/deliveries/*/method_code",
        "/deliveries/*/delivered_at",
        "/deliveries/*/delivered_at_local",
        "/deliveries/*/delivered_late",
        "/deliveries/*/recorded_at",
    ],
    "collections": {
        "/case_mirrors": {"key": "case_reference"},
        "/dataset_versions": {"key": "dataset_version_reference"},
        "/query_results": {"key": "query_version_key"},
        "/calculations": {"key": "calculation_reference"},
        "/runs": {"key": "run_reference"},
        "/deliverable_versions": {"key": "deliverable_version_reference"},
        "/deliveries": {"key": "delivery_reference"},
        "/client_responses": {"key": "response_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants a Seed or Advance write must not break."""

    if not isinstance(after, dict):
        raise ValueError("state must be a JSON object")
    cases = after.get("case_mirrors") or {}
    datasets = after.get("dataset_versions") or {}
    queries = after.get("query_results") or {}
    runs = after.get("runs") or {}
    versions = after.get("deliverable_versions") or {}
    deliveries = after.get("deliveries") or {}
    responses = after.get("client_responses") or {}

    for ref, dataset in datasets.items():
        previous = dataset.get("supersedes_version_reference")
        if previous:
            if previous not in datasets:
                raise ValueError(
                    f"dataset version {ref} field supersedes_version_reference names {previous}, which is not mirrored"
                )
            if datasets[previous].get("version_number", 0) >= dataset.get("version_number", 0):
                raise ValueError(
                    f"dataset version {ref} field version_number must exceed its predecessor {previous}"
                )

    for key, query in queries.items():
        pinned = query.get("dataset_version_reference")
        if pinned not in datasets:
            raise ValueError(
                f"query version {key} field dataset_version_reference names {pinned}, which is not mirrored"
            )

    for ref, run in runs.items():
        succeeded = run.get("status") == "succeeded"
        zero = run.get("exit_status") == 0
        if succeeded and not zero:
            raise ValueError(f"run {ref} field exit_status must be 0 when status is succeeded")
        if run.get("status") == "failed" and zero:
            raise ValueError(f"run {ref} field exit_status must be non-zero when status is failed")

    for ref, version in versions.items():
        if version.get("case_reference") not in cases:
            raise ValueError(
                f"deliverable version {ref} field case_reference names {version.get('case_reference')}, which is not mirrored"
            )
        formats = sorted(entry.get("format_code") for entry in version.get("files") or [])
        if formats != ["pdf", "xlsx"]:
            raise ValueError(f"deliverable version {ref} field files must hold exactly one xlsx and one pdf")
        if version.get("status") == "superseded":
            if not version.get("superseded_by_version_number") or not version.get("supersession_reason_code"):
                raise ValueError(
                    f"deliverable version {ref} status superseded requires superseded_by_version_number and supersession_reason_code"
                )
        if version.get("status") == "voided" and not version.get("void_reason_code"):
            raise ValueError(f"deliverable version {ref} status voided requires void_reason_code")

    for ref, delivery in deliveries.items():
        version = versions.get(delivery.get("deliverable_version_reference"))
        if version is None:
            raise ValueError(
                f"delivery {ref} field deliverable_version_reference names an unmirrored version"
            )
        if version.get("case_reference") != delivery.get("case_reference"):
            raise ValueError(f"delivery {ref} field case_reference disagrees with its deliverable version")
        case = cases.get(delivery.get("case_reference")) or {}
        contacts = [entry.get("contact_reference") for entry in case.get("contacts") or []]
        if delivery.get("recipient_contact_reference") not in contacts:
            raise ValueError(
                f"delivery {ref} field recipient_contact_reference names a contact absent from case {delivery.get('case_reference')}"
            )

    for ref, response in responses.items():
        version = versions.get(response.get("deliverable_version_reference"))
        if version is None:
            raise ValueError(f"client response {ref} field deliverable_version_reference names an unmirrored version")
        if version.get("case_reference") != response.get("case_reference"):
            raise ValueError(f"client response {ref} field case_reference disagrees with its deliverable version")

    frozen_version_fields = (
        "deliverable_version_reference",
        "case_reference",
        "version_number",
        "dataset_version_reference",
        "query_result_citations",
        "calculation_citations",
        "run_reference",
        "files",
        "assembled_at",
    )
    for ref, old in (before.get("deliverable_versions") or {}).items():
        new = versions.get(ref)
        if new is None:
            raise ValueError(f"deliverable version {ref} was removed; versions are never deleted")
        for field in frozen_version_fields:
            if old.get(field) != new.get(field):
                raise ValueError(f"deliverable version {ref} field {field} is immutable once assembled")

    for ref, old in (before.get("deliveries") or {}).items():
        new = deliveries.get(ref)
        if new is None:
            raise ValueError(f"delivery {ref} was removed; delivery records are never deleted")
        for field in (
            "delivery_reference",
            "case_reference",
            "deliverable_version_reference",
            "recipient_contact_reference",
            "delivered_at",
            "method_code",
        ):
            if old.get(field) != new.get(field):
                raise ValueError(f"delivery {ref} field {field} is immutable once recorded")


class ReportDesk:
    """The delivery lead's desk: mirrors peer facts and freezes numbered deliverables."""

    def __init__(self, config: dict):
        self.config = ReportDeskState(**config)

    # -- clock ------------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _now_text(self) -> str:
        return _fmt_utc(self._now())

    # -- lookups ----------------------------------------------------------
    def _case(self, case_reference: object) -> CaseMirror:
        reference = _text(case_reference, "case_reference")
        case = self.config.case_mirrors.get(reference)
        if case is None:
            raise _Refusal(
                "case_not_mirrored",
                f"case {reference} has not been mirrored; call record_engagement_case first",
            )
        return case

    def _dataset(self, dataset_version_reference: object) -> DatasetVersionMirror:
        reference = _text(dataset_version_reference, "dataset_version_reference")
        dataset = self.config.dataset_versions.get(reference)
        if dataset is None:
            raise _Refusal(
                "dataset_version_not_mirrored",
                f"dataset version {reference} has not been mirrored; call record_dataset_version first",
            )
        return dataset

    def _version(self, case_reference: str, deliverable_version_reference: object) -> DeliverableVersion:
        reference = _text(deliverable_version_reference, "deliverable_version_reference")
        version = self.config.deliverable_versions.get(reference)
        if version is None or version.case_reference != case_reference:
            raise _Refusal(
                "version_not_found",
                f"deliverable version {reference} does not exist for case {case_reference}",
            )
        return version

    def _version_for_number(self, case_reference: str, number: int) -> Optional[DeliverableVersion]:
        for version in self.config.deliverable_versions.values():
            if version.case_reference == case_reference and version.version_number == number:
                return version
        return None

    def _contact(self, case: CaseMirror, contact_reference: str) -> Optional[ClientContact]:
        for contact in case.contacts:
            if contact.contact_reference == contact_reference:
                return contact
        return None

    def _live_deliveries(self, version_reference: str) -> List[DeliveryRecord]:
        return [
            delivery
            for delivery in self.config.deliveries.values()
            if delivery.deliverable_version_reference == version_reference and delivery.status == "recorded"
        ]

    def _version_deliveries(self, version_reference: str) -> List[DeliveryRecord]:
        rows = [
            delivery
            for delivery in self.config.deliveries.values()
            if delivery.deliverable_version_reference == version_reference
        ]
        return sorted(rows, key=lambda entry: entry.delivery_reference)

    def _version_responses(self, version_reference: str) -> List[ClientResponseMirror]:
        rows = [
            response
            for response in self.config.client_responses.values()
            if response.deliverable_version_reference == version_reference
        ]
        return sorted(rows, key=lambda entry: (entry.stated_at, entry.response_reference))

    # -- bookkeeping ------------------------------------------------------
    def _event(
        self,
        case_reference: str,
        event_type: str,
        version_reference: Optional[str] = None,
        delivery_reference: Optional[str] = None,
        reason_code: Optional[str] = None,
        peer_reference: Optional[str] = None,
    ) -> None:
        self.config.deliverable_events.append(
            DeliverableEvent(
                case_reference=case_reference,
                event_type=event_type,
                at=self._now_text(),
                deliverable_version_reference=version_reference,
                delivery_reference=delivery_reference,
                reason_code=reason_code,
                peer_reference=peer_reference,
            )
        )

    def _next_version_number(self, case_reference: str) -> int:
        numbers = [
            version.version_number
            for version in self.config.deliverable_versions.values()
            if version.case_reference == case_reference
        ]
        return max(numbers) + 1 if numbers else 1

    def _next_delivery_sequence(self, case_reference: str) -> int:
        prefix = f"DEL-{case_reference}-"
        highest = 0
        for reference in self.config.deliveries:
            if reference.startswith(prefix):
                tail = reference[len(prefix):]
                if tail.isdigit():
                    highest = max(highest, int(tail))
        return highest + 1

    def _current_version(self, case_reference: str) -> Optional[DeliverableVersion]:
        live = [
            version
            for version in self.config.deliverable_versions.values()
            if version.case_reference == case_reference and version.status in ("assembled", "delivered")
        ]
        if not live:
            return None
        return max(live, key=lambda entry: entry.version_number)

    def _page(self, rows: list, page: object, page_size: object):
        page_number = _integer(page, "page", 1)
        size = _integer(page_size, "page_size", 1)
        if size > 100:
            raise _Refusal("invalid_argument", "page_size must be between 1 and 100", "page_size")
        total = len(rows)
        start = (page_number - 1) * size
        return rows[start:start + size], total, page_number, size

    @staticmethod
    def _query_out(query: QueryResultMirror) -> Dict[str, object]:
        data = query.model_dump()
        data.pop("query_version_key", None)
        return data

    # -- readiness --------------------------------------------------------
    def _evaluate_readiness(
        self,
        case: CaseMirror,
        dataset_version_reference: object,
        query_citations: object,
        calculation_citations: object,
        run_reference: object,
        supersedes_version_number: object,
        supersession_reason_code: object,
        supersession_note: object,
        client_response_reference: object,
    ):
        findings: List[ReadinessFinding] = []

        def add(code: str, ok: bool, message: str) -> None:
            findings.append(
                ReadinessFinding(check_code=code, status="passed" if ok else "failed", message=message)
            )

        dataset = self._dataset(dataset_version_reference)

        queries: List[QueryResultMirror] = []
        for entry in _items(query_citations, "query_citations"):
            if not isinstance(entry, dict):
                raise _Refusal("invalid_argument", "query_citations items must be objects", "query_citations")
            reference = _text(entry.get("query_reference"), "query_citations.query_reference")
            number = _integer(entry.get("version_number"), "query_citations.version_number", 1)
            key = f"{reference}@{number}"
            query = self.config.query_results.get(key)
            if query is None:
                raise _Refusal(
                    "query_not_mirrored",
                    f"query {reference} version {number} has not been mirrored; call record_query_result first",
                )
            queries.append(query)
        if len({query.query_version_key for query in queries}) != len(queries):
            raise _Refusal(
                "invalid_argument", "query_citations must not repeat a query version", "query_citations"
            )

        calculations: List[CalculationMirror] = []
        for entry in _items(calculation_citations, "calculation_citations"):
            if not isinstance(entry, dict):
                raise _Refusal(
                    "invalid_argument", "calculation_citations items must be objects", "calculation_citations"
                )
            reference = _text(
                entry.get("calculation_reference"), "calculation_citations.calculation_reference"
            )
            calculation = self.config.calculations.get(reference)
            if calculation is None:
                raise _Refusal(
                    "calculation_not_mirrored",
                    f"calculation {reference} has not been mirrored; call record_calculation first",
                )
            calculations.append(calculation)
        if len({entry.calculation_reference for entry in calculations}) != len(calculations):
            raise _Refusal(
                "invalid_argument",
                "calculation_citations must not repeat a calculation",
                "calculation_citations",
            )

        run_key = _text(run_reference, "run_reference")
        run = self.config.runs.get(run_key)
        if run is None:
            raise _Refusal(
                "run_not_mirrored",
                f"run {run_key} has not been mirrored; call record_run first",
            )

        dataset_problems: List[str] = []
        if dataset.case_reference != case.case_reference:
            dataset_problems.append(f"{dataset.dataset_version_reference} belongs to case {dataset.case_reference}")
        if dataset.status != "published":
            dataset_problems.append(f"{dataset.dataset_version_reference} status is {dataset.status}")
        if dataset.superseded_by_version_reference:
            dataset_problems.append(
                f"{dataset.dataset_version_reference} is superseded by {dataset.superseded_by_version_reference}"
            )
        add(
            "dataset_published",
            not dataset_problems,
            "; ".join(dataset_problems)
            if dataset_problems
            else f"{dataset.dataset_version_reference} is the current published version",
        )

        query_problems: List[str] = []
        for query in queries:
            if query.case_reference != case.case_reference:
                query_problems.append(
                    f"{query.query_reference} v{query.version_number} belongs to case {query.case_reference}"
                )
            if query.standing != "active":
                query_problems.append(
                    f"{query.query_reference} v{query.version_number} standing is {query.standing}"
                )
            if query.dataset_version_reference != dataset.dataset_version_reference:
                query_problems.append(
                    f"{query.query_reference} v{query.version_number} is pinned to {query.dataset_version_reference}"
                )
        add(
            "query_citations_valid",
            not query_problems,
            "; ".join(query_problems)
            if query_problems
            else f"{len(queries)} query version(s) active and pinned to {dataset.dataset_version_reference}",
        )

        kinds = {query.query_kind for query in queries}
        covered = "filtered_rows" in kinds and "grouped_aggregation" in kinds
        add(
            "query_kind_coverage",
            covered,
            "one filtered_rows and one grouped_aggregation query cited"
            if covered
            else "cite at least one filtered_rows and one grouped_aggregation query version",
        )

        calc_problems: List[str] = []
        for calculation in calculations:
            if calculation.case_reference != case.case_reference:
                calc_problems.append(
                    f"{calculation.calculation_reference} belongs to case {calculation.case_reference}"
                )
            if calculation.status != "active":
                calc_problems.append(
                    f"{calculation.calculation_reference} status is {calculation.status}"
                )
            if calculation.source_unit_code != case.dwell_capture_unit:
                calc_problems.append(
                    f"{calculation.calculation_reference} source_unit_code is {calculation.source_unit_code}"
                )
            if calculation.target_unit_code != case.dwell_reporting_unit:
                calc_problems.append(
                    f"{calculation.calculation_reference} target_unit_code is {calculation.target_unit_code}"
                )
        add(
            "calculations_active",
            not calc_problems,
            "; ".join(calc_problems)
            if calc_problems
            else f"{len(calculations)} calculation(s) active with {case.dwell_capture_unit} to {case.dwell_reporting_unit} units",
        )

        run_problems: List[str] = []
        if run.case_reference != case.case_reference:
            run_problems.append(f"{run.run_reference} belongs to case {run.case_reference}")
        if run.status != "succeeded":
            run_problems.append(f"{run.run_reference} failed with exit_status {run.exit_status}")
        elif run.exit_status != 0:
            run_problems.append(f"{run.run_reference} has exit_status {run.exit_status}")
        add(
            "run_succeeded",
            not run_problems,
            "; ".join(run_problems)
            if run_problems
            else f"{run.run_reference} succeeded with exit_status 0",
        )

        workbooks = [entry for entry in run.generated_files if entry.media_type == XLSX_MEDIA_TYPE]
        documents = [entry for entry in run.generated_files if entry.media_type == PDF_MEDIA_TYPE]
        file_problems: List[str] = []
        if len(workbooks) != 1:
            file_problems.append(f"{len(workbooks)} xlsx file(s) in the run manifest, exactly one required")
        if len(documents) != 1:
            file_problems.append(f"{len(documents)} pdf file(s) in the run manifest, exactly one required")
        add(
            "deliverable_files",
            not file_problems,
            "; ".join(file_problems)
            if file_problems
            else "run manifest holds exactly one xlsx and one pdf",
        )

        predecessor: Optional[DeliverableVersion] = None
        if supersedes_version_number is not None:
            number = _integer(supersedes_version_number, "supersedes_version_number", 1)
            predecessor = self._version_for_number(case.case_reference, number)
            problems: List[str] = []
            if predecessor is None:
                problems.append(f"version {number} does not exist for case {case.case_reference}")
            elif predecessor.status not in ("assembled", "delivered"):
                problems.append(
                    f"version {number} status is {predecessor.status}; only an assembled or delivered version can be superseded"
                )
            if supersession_reason_code not in SUPERSESSION_REASONS:
                problems.append(
                    "supersession_reason_code must be one of corrected_input, revised_brief, revised_figures, client_revision_request"
                )
            if not isinstance(supersession_note, str) or supersession_note.strip() == "":
                problems.append("supersession_note is required when a predecessor is named")
            if supersession_reason_code == "client_revision_request":
                response = None
                if isinstance(client_response_reference, str):
                    response = self.config.client_responses.get(client_response_reference)
                if response is None:
                    problems.append("client_response_reference must name a mirrored client response")
                elif response.response_type != "revision_requested":
                    problems.append(
                        f"client response {response.response_reference} is {response.response_type}, not revision_requested"
                    )
                elif predecessor is not None and response.deliverable_version_reference != predecessor.deliverable_version_reference:
                    problems.append("the client response does not name the version being superseded")
            add(
                "supersession_valid",
                not problems,
                "; ".join(problems)
                if problems
                else f"version {number} may be superseded by reason {supersession_reason_code}",
            )
        elif (
            supersession_reason_code is not None
            or supersession_note is not None
            or client_response_reference is not None
        ):
            add(
                "supersession_valid",
                False,
                "supersession_reason_code, supersession_note and client_response_reference require supersedes_version_number",
            )

        current_version = self._current_version(case.case_reference)
        current_with_client = current_version is not None and (
            current_version.status == "delivered"
            or bool(self._live_deliveries(current_version.deliverable_version_reference))
        )
        if not current_with_client:
            add(
                "predecessor_supersession_required",
                True,
                "no delivered version of this case needs superseding",
            )
        elif predecessor is None:
            add(
                "predecessor_supersession_required",
                False,
                f"version {current_version.version_number} is already with the client; name it in supersedes_version_number with a supersession_reason_code and supersession_note so it is retired",
            )
        elif predecessor.deliverable_version_reference != current_version.deliverable_version_reference:
            add(
                "predecessor_supersession_required",
                False,
                f"version {current_version.version_number} is already with the client; supersedes_version_number must name that version, not version {predecessor.version_number}",
            )
        else:
            add(
                "predecessor_supersession_required",
                True,
                f"version {current_version.version_number} is retired by this successor",
            )

        resolved = {
            "dataset": dataset,
            "queries": queries,
            "calculations": calculations,
            "run": run,
            "workbook": workbooks[0] if len(workbooks) == 1 else None,
            "document": documents[0] if len(documents) == 1 else None,
            "predecessor": predecessor,
        }
        return findings, resolved

    # -- mirror tools -----------------------------------------------------
    @tool
    def record_engagement_case(
        self,
        case_reference: str,
        client_reference: str,
        client_name: str,
        engagement_title: str,
        case_status: str,
        analysis_window_start: str,
        analysis_window_end: str,
        terminal_scope: List[str],
        reason_code_scope: List[str],
        dwell_capture_unit: str,
        dwell_reporting_unit: str,
        weight_unit: str,
        distance_unit: str,
        deliverable_formats: List[str],
        deliverable_due_at: str,
        contacts: List[Dict[str, Optional[str]]],
    ) -> Dict[str, object]:
        """Mirror a BriefDesk engagement case and its client contacts into this desk.

        Args:
            case_reference: BriefDesk case key, mirrored verbatim and cited by every later call.
            client_reference: BriefDesk client identifier.
            client_name: Client display name, e.g. Halverson Freight.
            engagement_title: Engagement title from the brief.
            case_status: BriefDesk case status, e.g. open, in_analysis, delivered, accepted.
            analysis_window_start: Inclusive start date, YYYY-MM-DD.
            analysis_window_end: Inclusive end date, YYYY-MM-DD; not before the start.
            terminal_scope: Terminal codes, each DUL, SUP or CLQ.
            reason_code_scope: Reason codes, each WX, DRV, DOCK, MECH, CUST or "" for blank rows.
            dwell_capture_unit: Source dwell unit; must be minute.
            dwell_reporting_unit: Client-facing dwell unit; must be hour.
            weight_unit: Source weight unit; must be pound.
            distance_unit: Source distance unit; must be mile.
            deliverable_formats: Exactly one xlsx and one pdf, in any order.
            deliverable_due_at: Due instant as RFC 3339 with offset.
            contacts: Objects with contact_reference, role_code, name, email, status (active
                or superseded) and superseded_by; at least one active contact is required.

        Returns:
            The mirrored case with contacts and the America/Chicago due instant, or an error
            envelope naming the offending field.
        """
        try:
            reference = _text(case_reference, "case_reference")
            start = _parse_day(analysis_window_start, "analysis_window_start")
            end = _parse_day(analysis_window_end, "analysis_window_end")
            if start > end:
                raise _Refusal(
                    "invalid_argument",
                    "analysis_window_start must not be after analysis_window_end",
                    "analysis_window_start",
                )
            terminals = _items(terminal_scope, "terminal_scope")
            if not terminals:
                raise _Refusal("invalid_argument", "terminal_scope must list at least one terminal", "terminal_scope")
            for entry in terminals:
                _choice(entry, "terminal_scope", TERMINAL_CODES)
            if len(set(terminals)) != len(terminals):
                raise _Refusal("invalid_argument", "terminal_scope must not repeat a code", "terminal_scope")
            reasons = _items(reason_code_scope, "reason_code_scope")
            if not reasons:
                raise _Refusal("invalid_argument", "reason_code_scope must list at least one code", "reason_code_scope")
            for entry in reasons:
                _choice(entry, "reason_code_scope", REASON_CODES)
            if len(set(reasons)) != len(reasons):
                raise _Refusal("invalid_argument", "reason_code_scope must not repeat a code", "reason_code_scope")
            if dwell_capture_unit != "minute":
                raise _Refusal("invalid_argument", "dwell_capture_unit must be minute", "dwell_capture_unit")
            if dwell_reporting_unit != "hour":
                raise _Refusal("invalid_argument", "dwell_reporting_unit must be hour", "dwell_reporting_unit")
            if weight_unit != "pound":
                raise _Refusal("invalid_argument", "weight_unit must be pound", "weight_unit")
            if distance_unit != "mile":
                raise _Refusal("invalid_argument", "distance_unit must be mile", "distance_unit")
            formats = _items(deliverable_formats, "deliverable_formats")
            for entry in formats:
                _choice(entry, "deliverable_formats", ("xlsx", "pdf"))
            if sorted(formats) != ["pdf", "xlsx"]:
                raise _Refusal(
                    "invalid_argument",
                    "deliverable_formats must contain exactly one xlsx and one pdf",
                    "deliverable_formats",
                )
            due = _parse_instant(deliverable_due_at, "deliverable_due_at")
            incoming = _items(contacts, "contacts")
            if not incoming:
                raise _Refusal("invalid_argument", "contacts must list at least one contact", "contacts")
            parsed_contacts: Dict[str, ClientContact] = {}
            for entry in incoming:
                if not isinstance(entry, dict):
                    raise _Refusal("invalid_argument", "contacts items must be objects", "contacts")
                contact_reference = _text(entry.get("contact_reference"), "contacts.contact_reference")
                status = _choice(entry.get("status"), "contacts.status", ("active", "superseded"))
                superseded_by = entry.get("superseded_by")
                if superseded_by is not None:
                    superseded_by = _text(superseded_by, "contacts.superseded_by")
                parsed_contacts[contact_reference] = ClientContact(
                    contact_reference=contact_reference,
                    role_code=_text(entry.get("role_code"), "contacts.role_code"),
                    name=_text(entry.get("name"), "contacts.name"),
                    email=_text(entry.get("email"), "contacts.email"),
                    status=status,
                    superseded_by=superseded_by,
                )
            existing = self.config.case_mirrors.get(reference)
            merged: List[ClientContact] = list(parsed_contacts.values())
            if existing is not None:
                for contact in existing.contacts:
                    if contact.contact_reference not in parsed_contacts:
                        merged.append(contact)
            if not any(contact.status == "active" for contact in merged):
                raise _Refusal(
                    "invalid_argument",
                    "contacts must include at least one contact with status active",
                    "contacts",
                )
            now_text = self._now_text()
            mirror = CaseMirror(
                case_reference=reference,
                client_reference=_text(client_reference, "client_reference"),
                client_name=_text(client_name, "client_name"),
                engagement_title=_text(engagement_title, "engagement_title"),
                case_status=_text(case_status, "case_status"),
                analysis_window_start=start.isoformat(),
                analysis_window_end=end.isoformat(),
                terminal_scope=list(terminals),
                reason_code_scope=list(reasons),
                dwell_capture_unit="minute",
                dwell_reporting_unit="hour",
                weight_unit="pound",
                distance_unit="mile",
                deliverable_formats=list(formats),
                deliverable_due_at=_fmt_local(due),
                deliverable_due_at_local=_fmt_local(due),
                contacts=merged,
                recorded_at=existing.recorded_at if existing is not None else now_text,
                refreshed_at=now_text,
            )
            self.config.case_mirrors[reference] = mirror
            return mirror.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_engagement_case(self, case_reference: str) -> Dict[str, object]:
        """Read back the mirrored engagement case, its scope, formats, due instant and contacts.

        Args:
            case_reference: BriefDesk case reference previously passed to
                record_engagement_case.

        Returns:
            The full mirrored case with contact statuses and the America/Chicago due instant;
            case_not_mirrored when nothing has been recorded for that reference.
        """
        try:
            return self._case(case_reference).model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_dataset_version(
        self,
        dataset_version_reference: str,
        case_reference: str,
        version_number: int,
        status: str,
        published_at: str,
        manifest_digest: str,
        table_count: int,
        total_row_count: int,
        table_row_counts: List[Dict[str, Union[str, int]]],
        supersedes_version_reference: Optional[str] = None,
        superseded_by_version_reference: Optional[str] = None,
        supersession_reason_code: Optional[str] = None,
    ) -> Dict[str, object]:
        """Mirror one DataShelf dataset version with its standing and supersession links.

        Args:
            dataset_version_reference: DataShelf dataset version key, mirrored verbatim.
            case_reference: BriefDesk case the dataset version belongs to.
            version_number: DataShelf version number, at least 1.
            status: published, superseded, withdrawn or stale_input.
            published_at: RFC 3339 instant DataShelf published the version; not after now.
            manifest_digest: DataShelf manifest digest string.
            table_count: Number of tables in the version, at least 0.
            total_row_count: Total rows across all tables, at least 0.
            table_row_counts: Objects with table_name and row_count.
            supersedes_version_reference: Dataset version this one replaces, or null.
            superseded_by_version_reference: Dataset version replacing this one, or null.
            supersession_reason_code: DataShelf reason code, e.g. corrected_input, or null.

        Returns:
            The mirrored dataset version record; an error envelope names the offending field
            when the case, predecessor link or instant is invalid.
        """
        try:
            case = self._case(case_reference)
            reference = _text(dataset_version_reference, "dataset_version_reference")
            number = _integer(version_number, "version_number", 1)
            _choice(status, "status", DATASET_STANDINGS)
            published = _parse_instant(published_at, "published_at")
            if published > self._now():
                raise _Refusal(
                    "invalid_argument", "published_at must not be after the desk clock", "published_at"
                )
            rows: List[TableRowCount] = []
            for entry in _items(table_row_counts, "table_row_counts"):
                if not isinstance(entry, dict):
                    raise _Refusal("invalid_argument", "table_row_counts items must be objects", "table_row_counts")
                rows.append(
                    TableRowCount(
                        table_name=_text(entry.get("table_name"), "table_row_counts.table_name"),
                        row_count=_integer(entry.get("row_count"), "table_row_counts.row_count", 0),
                    )
                )
            previous_reference = None
            if supersedes_version_reference is not None:
                previous_reference = _text(supersedes_version_reference, "supersedes_version_reference")
                previous = self.config.dataset_versions.get(previous_reference)
                if previous is None:
                    raise _Refusal(
                        "invalid_argument",
                        f"supersedes_version_reference {previous_reference} is not mirrored yet",
                        "supersedes_version_reference",
                    )
                if previous.case_reference != case.case_reference:
                    raise _Refusal(
                        "invalid_argument",
                        "supersedes_version_reference belongs to a different case",
                        "supersedes_version_reference",
                    )
                if previous.version_number >= number:
                    raise _Refusal(
                        "invalid_argument",
                        "version_number must be greater than the version it supersedes",
                        "version_number",
                    )
                if previous.superseded_by_version_reference not in (None, reference):
                    raise _Refusal(
                        "invalid_argument",
                        f"{previous_reference} is already superseded by {previous.superseded_by_version_reference}",
                        "supersedes_version_reference",
                    )
            successor = None
            if superseded_by_version_reference is not None:
                successor = _text(superseded_by_version_reference, "superseded_by_version_reference")
                if successor == reference:
                    raise _Refusal(
                        "invalid_argument", "superseded_by_version_reference cannot name this version", "superseded_by_version_reference"
                    )
                known = self.config.dataset_versions.get(successor)
                if known is not None and known.version_number <= number:
                    raise _Refusal(
                        "invalid_argument",
                        "superseded_by_version_reference must be a later version",
                        "superseded_by_version_reference",
                    )
            if supersession_reason_code is not None:
                supersession_reason_code = _text(supersession_reason_code, "supersession_reason_code")
            existing = self.config.dataset_versions.get(reference)
            now_text = self._now_text()
            mirror = DatasetVersionMirror(
                dataset_version_reference=reference,
                case_reference=case.case_reference,
                version_number=number,
                status=status,
                supersedes_version_reference=previous_reference,
                superseded_by_version_reference=successor,
                supersession_reason_code=supersession_reason_code,
                published_at=_fmt_utc(published),
                manifest_digest=_text(manifest_digest, "manifest_digest"),
                table_count=_integer(table_count, "table_count", 0),
                total_row_count=_integer(total_row_count, "total_row_count", 0),
                table_row_counts=rows,
                recorded_at=existing.recorded_at if existing is not None else now_text,
                refreshed_at=now_text,
            )
            self.config.dataset_versions[reference] = mirror
            if previous_reference is not None:
                previous = self.config.dataset_versions[previous_reference]
                if previous.superseded_by_version_reference is None:
                    previous.superseded_by_version_reference = reference
                    self.config.dataset_versions[previous_reference] = previous
            return mirror.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_query_result(
        self,
        query_reference: str,
        version_number: int,
        case_reference: str,
        query_kind: str,
        standing: str,
        dataset_version_reference: str,
        columns: List[Dict[str, Optional[str]]],
        row_count: int,
        group_count: int,
        grouping_labels: List[str],
        checksum_algorithm: str,
        checksum_value: str,
        completed_at: str,
    ) -> Dict[str, object]:
        """Mirror one QueryBench query version with its dataset pin, counts and checksum.

        Args:
            query_reference: QueryBench query key, mirrored verbatim.
            version_number: QueryBench version number, at least 1.
            case_reference: BriefDesk case the query was run for.
            query_kind: filtered_rows or grouped_aggregation.
            standing: active, superseded or void.
            dataset_version_reference: DataShelf dataset version the query is pinned to.
            columns: Objects with name, type and optional unit_code.
            row_count: Number of result rows, at least 0.
            group_count: Number of groups for a grouped aggregation, 0 for row queries.
            grouping_labels: Grouping labels in result order; "" marks the blank reason slice.
            checksum_algorithm: Algorithm label QueryBench reports, e.g. sha256.
            checksum_value: Checksum value QueryBench reports.
            completed_at: RFC 3339 instant the query completed; not after now.

        Returns:
            The mirrored query version record with its pin, counts, labels and checksum; an error
            envelope names the offending field.
        """
        try:
            case = self._case(case_reference)
            reference = _text(query_reference, "query_reference")
            number = _integer(version_number, "version_number", 1)
            _choice(query_kind, "query_kind", ("filtered_rows", "grouped_aggregation"))
            _choice(standing, "standing", QUERY_STANDINGS)
            dataset = self._dataset(dataset_version_reference)
            if dataset.case_reference != case.case_reference:
                raise _Refusal(
                    "invalid_argument",
                    "dataset_version_reference belongs to a different case",
                    "dataset_version_reference",
                )
            parsed_columns: List[QueryColumn] = []
            for entry in _items(columns, "columns"):
                if not isinstance(entry, dict):
                    raise _Refusal("invalid_argument", "columns items must be objects", "columns")
                unit = entry.get("unit_code")
                if unit is not None:
                    _choice(unit, "columns.unit_code", UNIT_CODES)
                parsed_columns.append(
                    QueryColumn(
                        name=_text(entry.get("name"), "columns.name"),
                        type=_text(entry.get("type"), "columns.type"),
                        unit_code=unit,
                    )
                )
            labels = _items(grouping_labels, "grouping_labels")
            for entry in labels:
                if not isinstance(entry, str):
                    raise _Refusal("invalid_argument", "grouping_labels items must be strings", "grouping_labels")
            completed = _parse_instant(completed_at, "completed_at")
            if completed > self._now():
                raise _Refusal("invalid_argument", "completed_at must not be after the desk clock", "completed_at")
            algorithm = _text(checksum_algorithm, "checksum_algorithm")
            value = _text(checksum_value, "checksum_value")
            key = f"{reference}@{number}"
            existing = self.config.query_results.get(key)
            now_text = self._now_text()
            mirror = QueryResultMirror(
                query_version_key=key,
                query_reference=reference,
                version_number=number,
                case_reference=case.case_reference,
                query_kind=query_kind,
                standing=standing,
                dataset_version_reference=dataset.dataset_version_reference,
                columns=parsed_columns,
                row_count=_integer(row_count, "row_count", 0),
                group_count=_integer(group_count, "group_count", 0),
                grouping_labels=list(labels),
                checksum_algorithm=algorithm,
                checksum_value=value,
                completed_at=_fmt_utc(completed),
                recorded_at=existing.recorded_at if existing is not None else now_text,
                refreshed_at=now_text,
            )
            self.config.query_results[key] = mirror
            return self._query_out(mirror)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_calculation(
        self,
        calculation_reference: str,
        case_reference: str,
        calculation_kind: str,
        title: str,
        group_label: str,
        group_label_blank: bool,
        status: str,
        source_unit_code: str,
        target_unit_code: str,
        results: List[Dict[str, Optional[Union[str, int, float, bool]]]],
        created_at: str,
    ) -> Dict[str, object]:
        """Mirror one CalcDesk calculation with its unit pair and labeled results.

        Args:
            calculation_reference: CalcDesk calculation key, mirrored verbatim.
            case_reference: BriefDesk case the calculation belongs to.
            calculation_kind: CalcDesk kind, e.g. unit_conversion_with_statistics.
            title: Human-readable title for the workbook citation.
            group_label: Grouping label, e.g. DUL or DUL|WX; "" marks the blank reason group.
            group_label_blank: True exactly when group_label is the empty string.
            status: active, superseded or void.
            source_unit_code: Source unit, e.g. minute.
            target_unit_code: Target unit, e.g. hour.
            results: Objects with result_label, value, unit_code, unit_symbol and optional
                percentile (0-100) and method_code.
            created_at: RFC 3339 instant CalcDesk created the calculation; not after now.

        Returns:
            The mirrored calculation record with its unit pair and labeled results; an error
            envelope names the offending field.
        """
        try:
            case = self._case(case_reference)
            reference = _text(calculation_reference, "calculation_reference")
            _choice(status, "status", QUERY_STANDINGS)
            if not isinstance(group_label_blank, bool):
                raise _Refusal("invalid_argument", "group_label_blank must be a boolean", "group_label_blank")
            label = _text(group_label, "group_label", allow_blank=True)
            if group_label_blank != (label == ""):
                raise _Refusal(
                    "invalid_argument",
                    "group_label_blank must be true exactly when group_label is the empty string",
                    "group_label_blank",
                )
            parsed_results: List[CalcResult] = []
            for entry in _items(results, "results"):
                if not isinstance(entry, dict):
                    raise _Refusal("invalid_argument", "results items must be objects", "results")
                unit = _choice(entry.get("unit_code"), "results.unit_code", UNIT_CODES)
                percentile = entry.get("percentile")
                if percentile is not None:
                    percentile = _number(percentile, "results.percentile")
                    if not 0 <= float(percentile) <= 100:
                        raise _Refusal(
                            "invalid_argument", "results.percentile must be between 0 and 100", "results.percentile"
                        )
                method = entry.get("method_code")
                if method is not None:
                    method = _text(method, "results.method_code")
                parsed_results.append(
                    CalcResult(
                        result_label=_text(entry.get("result_label"), "results.result_label"),
                        value=_number(entry.get("value"), "results.value"),
                        unit_code=unit,
                        unit_symbol=_text(entry.get("unit_symbol"), "results.unit_symbol"),
                        percentile=percentile,
                        method_code=method,
                    )
                )
            if not parsed_results:
                raise _Refusal("invalid_argument", "results must list at least one result", "results")
            created = _parse_instant(created_at, "created_at")
            if created > self._now():
                raise _Refusal("invalid_argument", "created_at must not be after the desk clock", "created_at")
            existing = self.config.calculations.get(reference)
            now_text = self._now_text()
            mirror = CalculationMirror(
                calculation_reference=reference,
                case_reference=case.case_reference,
                calculation_kind=_text(calculation_kind, "calculation_kind"),
                title=_text(title, "title"),
                group_label=label,
                group_label_blank=group_label_blank,
                status=status,
                source_unit_code=_choice(source_unit_code, "source_unit_code", UNIT_CODES),
                target_unit_code=_choice(target_unit_code, "target_unit_code", UNIT_CODES),
                results=parsed_results,
                created_at=_fmt_utc(created),
                recorded_at=existing.recorded_at if existing is not None else now_text,
                refreshed_at=now_text,
            )
            self.config.calculations[reference] = mirror
            return mirror.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_run(
        self,
        run_reference: str,
        case_reference: str,
        command: str,
        working_directory: str,
        status: str,
        exit_status: int,
        started_at: str,
        completed_at: str,
        stdout: str,
        stderr: str,
        generated_files: List[Dict[str, Optional[Union[str, int, float, bool]]]],
    ) -> Dict[str, object]:
        """Mirror one Workbench run, failed runs included, with its exit status and generated files.

        Args:
            run_reference: Workbench run key, mirrored verbatim.
            case_reference: BriefDesk case the run was executed for.
            command: Exact command line executed in the working directory.
            working_directory: Case working directory the command ran in.
            status: succeeded or failed; succeeded requires exit_status 0.
            exit_status: Integer process exit status; 0 means success.
            started_at: RFC 3339 instant the command started.
            completed_at: RFC 3339 instant the command finished; not before started_at.
            stdout: Captured standard output verbatim, "" when nothing was printed.
            stderr: Captured standard error verbatim, including multi-line tracebacks.
            generated_files: Objects with relative_path, size_bytes, sha256 (64 lowercase hex),
                media_type and change_kind (created or changed).

        Returns:
            The mirrored run record with its command, exit status, captured output and file
            manifest; a failed run is stored as evidence but can never back a deliverable.
        """
        try:
            case = self._case(case_reference)
            reference = _text(run_reference, "run_reference")
            _choice(status, "status", RUN_STATUSES)
            code = _integer(exit_status, "exit_status")
            if status == "succeeded" and code != 0:
                raise _Refusal(
                    "invalid_argument", "exit_status must be 0 when status is succeeded", "exit_status"
                )
            if status == "failed" and code == 0:
                raise _Refusal(
                    "invalid_argument", "exit_status must be non-zero when status is failed", "exit_status"
                )
            started = _parse_instant(started_at, "started_at")
            completed = _parse_instant(completed_at, "completed_at")
            if completed < started:
                raise _Refusal(
                    "invalid_argument", "completed_at must not be before started_at", "completed_at"
                )
            if completed > self._now():
                raise _Refusal("invalid_argument", "completed_at must not be after the desk clock", "completed_at")
            files: List[RunGeneratedFile] = []
            seen: List[str] = []
            for entry in _items(generated_files, "generated_files"):
                if not isinstance(entry, dict):
                    raise _Refusal("invalid_argument", "generated_files items must be objects", "generated_files")
                relative = _text(entry.get("relative_path"), "generated_files.relative_path")
                if relative in seen:
                    raise _Refusal(
                        "invalid_argument",
                        f"generated_files repeats relative_path {relative}",
                        "generated_files.relative_path",
                    )
                seen.append(relative)
                digest = _text(entry.get("sha256"), "generated_files.sha256")
                if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
                    raise _Refusal(
                        "invalid_argument",
                        "generated_files.sha256 must be 64 lowercase hex characters",
                        "generated_files.sha256",
                    )
                files.append(
                    RunGeneratedFile(
                        relative_path=relative,
                        size_bytes=_integer(entry.get("size_bytes"), "generated_files.size_bytes", 0),
                        sha256=digest,
                        media_type=_text(entry.get("media_type"), "generated_files.media_type"),
                        change_kind=_choice(
                            entry.get("change_kind"), "generated_files.change_kind", ("created", "changed")
                        ),
                    )
                )
            existing = self.config.runs.get(reference)
            now_text = self._now_text()
            mirror = RunReferenceMirror(
                run_reference=reference,
                case_reference=case.case_reference,
                command=_text(command, "command"),
                working_directory=_text(working_directory, "working_directory"),
                status=status,
                exit_status=code,
                started_at=_fmt_utc(started),
                completed_at=_fmt_utc(completed),
                stdout=_text(stdout, "stdout", allow_blank=True),
                stderr=_text(stderr, "stderr", allow_blank=True),
                generated_files=files,
                recorded_at=existing.recorded_at if existing is not None else now_text,
                refreshed_at=now_text,
            )
            self.config.runs[reference] = mirror
            return mirror.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def check_deliverable_readiness(
        self,
        case_reference: str,
        dataset_version_reference: str,
        query_citations: List[Dict[str, Optional[Union[str, int, float, bool]]]],
        calculation_citations: List[Dict[str, Optional[Union[str, int, float, bool]]]],
        run_reference: str,
        supersedes_version_number: Optional[int] = None,
        supersession_reason_code: Optional[str] = None,
        supersession_note: Optional[str] = None,
        client_response_reference: Optional[str] = None,
    ) -> Dict[str, object]:
        """Dry-run the assembly gates for proposed citations without freezing anything.

        Args:
            case_reference: BriefDesk case reference already mirrored.
            dataset_version_reference: Dataset version proposed to be named.
            query_citations: Objects with query_reference and version_number.
            calculation_citations: Objects with calculation_reference.
            run_reference: Workbench run proposed as the source of the workbook and PDF.
            supersedes_version_number: Version number to replace; required when the case's
                current version is delivered or has a live delivery. Omit for a first version.
            supersession_reason_code: Required with a predecessor: corrected_input, revised_brief,
                revised_figures or client_revision_request.
            supersession_note: Free-text reason; required with a predecessor.
            client_response_reference: Mirrored revision_requested response; required when the
                reason is client_revision_request.

        Returns:
            ready (boolean) and findings, each with check_code, status (passed or failed) and
            message; a failed finding is a normal result, not an error.
        """
        try:
            case = self._case(case_reference)
            findings, _ = self._evaluate_readiness(
                case,
                dataset_version_reference,
                query_citations,
                calculation_citations,
                run_reference,
                supersedes_version_number,
                supersession_reason_code,
                supersession_note,
                client_response_reference,
            )
            return {
                "case_reference": case.case_reference,
                "ready": all(finding.status == "passed" for finding in findings),
                "findings": [finding.model_dump() for finding in findings],
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def assemble_deliverable_version(
        self,
        case_reference: str,
        dataset_version_reference: str,
        query_citations: List[Dict[str, Optional[Union[str, int, float, bool]]]],
        calculation_citations: List[Dict[str, Optional[Union[str, int, float, bool]]]],
        run_reference: str,
        assembled_by: Optional[str] = None,
        supersedes_version_number: Optional[int] = None,
        supersession_reason_code: Optional[str] = None,
        supersession_note: Optional[str] = None,
        client_response_reference: Optional[str] = None,
    ) -> Dict[str, object]:
        """Freeze the next numbered, immutable deliverable version from one passing run.

        Args:
            case_reference: BriefDesk case reference already mirrored.
            dataset_version_reference: Published dataset version the deliverable names.
            query_citations: Objects with query_reference and version_number; must include one
                filtered_rows and one grouped_aggregation version pinned to that dataset version.
            calculation_citations: Objects with calculation_reference for active minute-to-hour
                calculations.
            run_reference: Succeeded run with exit_status 0 whose generated files hold the
                workbook and the PDF.
            assembled_by: Optional operator label of the delivery lead; defaults to delivery_lead.
            supersedes_version_number: Version being replaced; required whenever the case's
                current version is delivered or has a live delivery, so a delivered version is
                retired only by a named successor. Omit for a first version.
            supersession_reason_code: corrected_input, revised_brief, revised_figures or
                client_revision_request; required with a predecessor.
            supersession_note: Free-text statement of why the earlier version stops being current.
            client_response_reference: BriefDesk revision-request reference being answered.

        Returns:
            The frozen version with its citations, both files with lowercase-hex SHA-256, the due
            and assembly instants and readiness findings; readiness_failed returns the failed
            findings and freezes nothing.
        """
        try:
            case = self._case(case_reference)
            operator = "delivery_lead" if assembled_by is None else _text(assembled_by, "assembled_by")
            findings, resolved = self._evaluate_readiness(
                case,
                dataset_version_reference,
                query_citations,
                calculation_citations,
                run_reference,
                supersedes_version_number,
                supersession_reason_code,
                supersession_note,
                client_response_reference,
            )
            failed = [finding for finding in findings if finding.status == "failed"]
            if failed:
                payload = _Refusal(
                    "readiness_failed",
                    "one or more assembly gates failed; nothing was frozen",
                    failed[0].check_code,
                ).payload
                payload["findings"] = [finding.model_dump() for finding in failed]
                return payload

            dataset = resolved["dataset"]
            queries = resolved["queries"]
            calculations = resolved["calculations"]
            run = resolved["run"]
            workbook = resolved["workbook"]
            document = resolved["document"]
            predecessor = resolved["predecessor"]

            query_citation_records = [
                QueryCitation(
                    query_reference=query.query_reference,
                    version_number=query.version_number,
                    query_kind=query.query_kind,
                    checksum_algorithm=query.checksum_algorithm,
                    checksum_value=query.checksum_value,
                    row_count=query.row_count,
                    group_count=query.group_count,
                )
                for query in queries
            ]
            calculation_citation_records = [
                CalculationCitation(
                    calculation_reference=calculation.calculation_reference,
                    title=calculation.title,
                    group_label=calculation.group_label,
                    group_label_blank=calculation.group_label_blank,
                    source_unit_code=calculation.source_unit_code,
                    target_unit_code=calculation.target_unit_code,
                    results=[
                        CalcCitationResult(
                            result_label=result.result_label,
                            value=result.value,
                            unit_code=result.unit_code,
                            unit_symbol=result.unit_symbol,
                            percentile=result.percentile,
                        )
                        for result in calculation.results
                    ],
                )
                for calculation in calculations
            ]
            files = [
                DeliverableFile(
                    format_code="xlsx",
                    media_type=workbook.media_type,
                    file_name=_basename(workbook.relative_path),
                    size_bytes=workbook.size_bytes,
                    sha256=workbook.sha256,
                    source_run_path=workbook.relative_path,
                    byte_identical_to_run_output=True,
                ),
                DeliverableFile(
                    format_code="pdf",
                    media_type=document.media_type,
                    file_name=_basename(document.relative_path),
                    size_bytes=document.size_bytes,
                    sha256=document.sha256,
                    source_run_path=document.relative_path,
                    byte_identical_to_run_output=True,
                ),
            ]
            number = self._next_version_number(case.case_reference)
            reference = f"DLV-{case.case_reference}-{number:04d}"
            if reference in self.config.deliverable_versions:
                raise _Refusal(
                    "duplicate_deliverable",
                    f"{reference} already exists; version numbers are never reused",
                    "deliverable_version_reference",
                )
            current = self._current_version(case.case_reference)
            if current is not None:
                same_dataset = current.dataset_version_reference == dataset.dataset_version_reference
                same_run = current.run_reference == run.run_reference
                same_queries = sorted(
                    (entry.query_reference, entry.version_number) for entry in current.query_result_citations
                ) == sorted((entry.query_reference, entry.version_number) for entry in query_citation_records)
                same_calculations = sorted(
                    entry.calculation_reference for entry in current.calculation_citations
                ) == sorted(entry.calculation_reference for entry in calculation_citation_records)
                if same_dataset and same_run and same_queries and same_calculations:
                    raise _Refusal(
                        "duplicate_deliverable",
                        f"current version {current.version_number} already cites this dataset version, run and citations",
                        "dataset_version_reference",
                    )
            now = self._now()
            version = DeliverableVersion(
                deliverable_version_reference=reference,
                case_reference=case.case_reference,
                version_number=number,
                status="assembled",
                dataset_version_reference=dataset.dataset_version_reference,
                dataset_version_number=dataset.version_number,
                dataset_manifest_digest=dataset.manifest_digest,
                query_result_citations=query_citation_records,
                calculation_citations=calculation_citation_records,
                run_reference=run.run_reference,
                run_command=run.command,
                run_exit_status=run.exit_status,
                files=files,
                deliverable_due_at=case.deliverable_due_at,
                assembled_at=_fmt_utc(now),
                assembled_at_local=_fmt_local(now),
                assembled_by=operator,
                readiness_findings=findings,
                supersedes_version_number=predecessor.version_number if predecessor is not None else None,
                supersession_reason_code=supersession_reason_code if predecessor is not None else None,
                supersession_note=supersession_note if predecessor is not None else None,
                client_response_reference=client_response_reference if predecessor is not None else None,
            )
            self.config.deliverable_versions[reference] = version
            if predecessor is not None:
                predecessor.status = "superseded"
                predecessor.superseded_by_version_number = number
                predecessor.supersession_reason_code = supersession_reason_code
                predecessor.supersession_note = supersession_note
                predecessor.superseded_at = _fmt_utc(now)
                self.config.deliverable_versions[predecessor.deliverable_version_reference] = predecessor
                self._event(
                    case.case_reference,
                    "superseded",
                    version_reference=predecessor.deliverable_version_reference,
                    reason_code=supersession_reason_code,
                    peer_reference=dataset.dataset_version_reference,
                )
                if supersession_reason_code == "client_revision_request" and isinstance(
                    client_response_reference, str
                ):
                    response = self.config.client_responses.get(client_response_reference)
                    if response is not None:
                        response.addressed_by_deliverable_version_reference = reference
                        self.config.client_responses[client_response_reference] = response
            self._event(
                case.case_reference,
                "assembled",
                version_reference=reference,
                reason_code=supersession_reason_code,
                peer_reference=dataset.dataset_version_reference,
            )
            return version.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def void_deliverable_version(
        self,
        case_reference: str,
        deliverable_version_reference: str,
        void_reason_code: str,
        void_note: str,
    ) -> Dict[str, object]:
        """Void an assembled version that never reached the client, keeping its history readable.

        Args:
            case_reference: BriefDesk case reference the version belongs to.
            deliverable_version_reference: Reference returned by assemble_deliverable_version.
            void_reason_code: wrong_case, wrong_run, duplicate_assembly or assembled_in_error.
            void_note: Free-text explanation stored with the void.

        Returns:
            The voided version with its status, void fields and its delivery records; a delivered,
            superseded or already voided version is refused with invalid_state and the version
            number is never reused.
        """
        try:
            case = self._case(case_reference)
            version = self._version(case.case_reference, deliverable_version_reference)
            _choice(void_reason_code, "void_reason_code", VOID_REASONS)
            note = _text(void_note, "void_note")
            if version.status == "voided":
                raise _Refusal(
                    "invalid_state",
                    f"{version.deliverable_version_reference} is already voided",
                    "deliverable_version_reference",
                )
            if version.status == "superseded":
                raise _Refusal(
                    "invalid_state",
                    f"{version.deliverable_version_reference} is superseded and terminal",
                    "deliverable_version_reference",
                )
            if version.status != "assembled":
                raise _Refusal(
                    "invalid_state",
                    f"{version.deliverable_version_reference} status is {version.status}; void its live deliveries first",
                    "deliverable_version_reference",
                )
            if self._live_deliveries(version.deliverable_version_reference):
                raise _Refusal(
                    "invalid_state",
                    f"{version.deliverable_version_reference} has a live delivery; call void_delivery first",
                    "deliverable_version_reference",
                )
            version.status = "voided"
            version.void_reason_code = void_reason_code
            version.void_note = note
            version.voided_at = self._now_text()
            self.config.deliverable_versions[version.deliverable_version_reference] = version
            self._event(
                case.case_reference,
                "voided",
                version_reference=version.deliverable_version_reference,
                reason_code=void_reason_code,
            )
            payload = version.model_dump()
            payload["deliveries"] = [
                delivery.model_dump() for delivery in self._version_deliveries(version.deliverable_version_reference)
            ]
            return payload
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_delivery(
        self,
        case_reference: str,
        deliverable_version_reference: str,
        recipient_contact_reference: str,
        method_code: str,
        delivered_at: str,
        note: Optional[str] = None,
    ) -> Dict[str, object]:
        """Record the handover of one exact deliverable version to one active client contact.

        Args:
            case_reference: BriefDesk case reference the version belongs to.
            deliverable_version_reference: Version reference returned by
                assemble_deliverable_version.
            recipient_contact_reference: contact_reference of an active contact in the mirrored case.
            method_code: email, secure_link or portal_upload.
            delivered_at: RFC 3339 instant of the handover with offset; not before the version's
                assembled_at and not after the desk clock.
            note: Short handover note, or null.

        Returns:
            The delivery record with its reference, frozen recipient, method, America/Chicago
            instant, derived delivered_late flag and the version's resulting status; a superseded
            contact is refused with contact_superseded and an identical repeat with
            duplicate_delivery.
        """
        try:
            case = self._case(case_reference)
            version = self._version(case.case_reference, deliverable_version_reference)
            _choice(method_code, "method_code", DELIVERY_METHODS)
            if version.status not in ("assembled", "delivered"):
                raise _Refusal(
                    "invalid_state",
                    f"{version.deliverable_version_reference} status is {version.status}; a {version.status} version can never be delivered",
                    "deliverable_version_reference",
                )
            contact_reference = _text(recipient_contact_reference, "recipient_contact_reference")
            contact = self._contact(case, contact_reference)
            if contact is None:
                raise _Refusal(
                    "contact_not_found",
                    f"contact {contact_reference} is not in the mirrored case {case.case_reference}",
                    "recipient_contact_reference",
                )
            if contact.status != "active":
                raise _Refusal(
                    "contact_superseded",
                    f"contact {contact_reference} is superseded; refresh the case mirror from BriefDesk before recording",
                    "recipient_contact_reference",
                )
            moment = _parse_instant(delivered_at, "delivered_at")
            assembled = _parse_instant(version.assembled_at, "assembled_at")
            if moment < assembled:
                raise _Refusal(
                    "invalid_argument",
                    f"delivered_at must not be earlier than assembled_at {version.assembled_at}",
                    "delivered_at",
                )
            if moment > self._now():
                raise _Refusal(
                    "invalid_argument", "delivered_at must not be after the desk clock", "delivered_at"
                )
            canonical = _fmt_utc(moment)
            for existing in self._live_deliveries(version.deliverable_version_reference):
                if (
                    existing.recipient_contact_reference == contact_reference
                    and existing.method_code == method_code
                    and existing.delivered_at == canonical
                ):
                    raise _Refusal(
                        "duplicate_delivery",
                        f"{existing.delivery_reference} already records this handover",
                        "delivered_at",
                    )
            if note is not None:
                note = _text(note, "note", allow_blank=True)
            due = _parse_instant(version.deliverable_due_at, "deliverable_due_at")
            sequence = self._next_delivery_sequence(case.case_reference)
            reference = f"DEL-{case.case_reference}-{sequence:04d}"
            record = DeliveryRecord(
                delivery_reference=reference,
                case_reference=case.case_reference,
                deliverable_version_reference=version.deliverable_version_reference,
                deliverable_version_number=version.version_number,
                recipient_contact_reference=contact.contact_reference,
                recipient_name=contact.name,
                recipient_email=contact.email,
                method_code=method_code,
                delivered_at=canonical,
                delivered_at_local=_fmt_local(moment),
                delivered_late=moment > due,
                recorded_at=self._now_text(),
                note=note,
                status="recorded",
            )
            self.config.deliveries[reference] = record
            version.status = "delivered"
            self.config.deliverable_versions[version.deliverable_version_reference] = version
            self._event(
                case.case_reference,
                "delivered",
                version_reference=version.deliverable_version_reference,
                delivery_reference=reference,
                peer_reference=contact.contact_reference,
            )
            payload = record.model_dump()
            payload["deliverable_version_status"] = version.status
            return payload
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def void_delivery(
        self,
        case_reference: str,
        delivery_reference: str,
        void_reason_code: str,
        void_note: str,
    ) -> Dict[str, object]:
        """Void a delivery recorded against the wrong recipient, method or instant.

        Args:
            case_reference: BriefDesk case reference.
            delivery_reference: Reference returned by record_delivery.
            void_reason_code: wrong_recipient, wrong_method, wrong_instant or duplicate_delivery.
            void_note: Free-text explanation stored with the void.

        Returns:
            The voided delivery record with its frozen recipient and the resulting version status;
            voiding the last live delivery returns a delivered version to assembled so it can be
            re-delivered, and the original record stays readable.
        """
        try:
            case = self._case(case_reference)
            reference = _text(delivery_reference, "delivery_reference")
            record = self.config.deliveries.get(reference)
            if record is None or record.case_reference != case.case_reference:
                raise _Refusal(
                    "delivery_not_found",
                    f"delivery {reference} does not exist for case {case.case_reference}",
                    "delivery_reference",
                )
            _choice(void_reason_code, "void_reason_code", DELIVERY_VOID_REASONS)
            note = _text(void_note, "void_note")
            if record.status != "recorded":
                raise _Refusal(
                    "invalid_state", f"delivery {reference} is already voided", "delivery_reference"
                )
            record.status = "voided"
            record.voided_at = self._now_text()
            record.void_reason_code = void_reason_code
            record.void_note = note
            self.config.deliveries[reference] = record
            version = self.config.deliverable_versions.get(record.deliverable_version_reference)
            if version is not None and version.status == "delivered":
                if not self._live_deliveries(version.deliverable_version_reference):
                    version.status = "assembled"
                    self.config.deliverable_versions[version.deliverable_version_reference] = version
            self._event(
                case.case_reference,
                "delivery_voided",
                version_reference=record.deliverable_version_reference,
                delivery_reference=reference,
                reason_code=void_reason_code,
            )
            payload = record.model_dump()
            payload["deliverable_version_status"] = version.status if version is not None else None
            return payload
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_client_response(
        self,
        response_reference: str,
        case_reference: str,
        response_type: str,
        deliverable_version_reference: str,
        stated_by_contact_reference: str,
        stated_at: str,
        request_category: Optional[str] = None,
        reason_text: Optional[str] = None,
        affected_area: Optional[str] = None,
    ) -> Dict[str, object]:
        """Mirror BriefDesk's client acceptance or revision request against a delivered version.

        Args:
            response_reference: BriefDesk response reference, mirrored verbatim.
            case_reference: BriefDesk case reference.
            response_type: accepted or revision_requested.
            deliverable_version_reference: Delivered version the client responded to; it must have
                a live delivery record.
            stated_by_contact_reference: contact_reference of the client contact who stated it.
            stated_at: RFC 3339 instant the client stated the response; not after the desk clock
                and not before the version's assembled_at.
            request_category: For revision_requested: corrected_input, figures, presentation,
                scope or other; null for accepted.
            reason_text: The client's stated reason, or null.
            affected_area: Area the client flagged, e.g. SUP terminal coding, or null.

        Returns:
            The mirrored response with received_at, the contact name and the version it addresses;
            refused with delivery_not_live when the version was never received and with
            invalid_argument when a revision request omits its category.
        """
        try:
            case = self._case(case_reference)
            reference = _text(response_reference, "response_reference")
            _choice(response_type, "response_type", RESPONSE_TYPES)
            version = self._version(case.case_reference, deliverable_version_reference)
            if not self._live_deliveries(version.deliverable_version_reference):
                raise _Refusal(
                    "delivery_not_live",
                    f"{version.deliverable_version_reference} has no live delivery; a response can only mirror a handover the client received",
                    "deliverable_version_reference",
                )
            contact_reference = _text(stated_by_contact_reference, "stated_by_contact_reference")
            contact = self._contact(case, contact_reference)
            if contact is None:
                raise _Refusal(
                    "contact_not_found",
                    f"contact {contact_reference} is not in the mirrored case {case.case_reference}",
                    "stated_by_contact_reference",
                )
            stated = _parse_instant(stated_at, "stated_at")
            if stated > self._now():
                raise _Refusal("invalid_argument", "stated_at must not be after the desk clock", "stated_at")
            if stated < _parse_instant(version.assembled_at, "assembled_at"):
                raise _Refusal(
                    "invalid_argument",
                    f"stated_at must not precede assembled_at {version.assembled_at}",
                    "stated_at",
                )
            if response_type == "revision_requested":
                category = _choice(request_category, "request_category", RESPONSE_CATEGORIES)
            else:
                if request_category is not None:
                    raise _Refusal(
                        "invalid_argument",
                        "request_category must be null for an accepted response",
                        "request_category",
                    )
                category = None
            for field_name, value in (
                ("reason_text", reason_text),
                ("affected_area", affected_area),
            ):
                if value is not None:
                    _text(value, field_name, allow_blank=True)
            existing = self.config.client_responses.get(reference)
            if existing is not None and existing.deliverable_version_reference != version.deliverable_version_reference:
                raise _Refusal(
                    "invalid_argument",
                    f"response {reference} already mirrors a response about {existing.deliverable_version_reference}",
                    "deliverable_version_reference",
                )
            now_text = self._now_text()
            mirror = ClientResponseMirror(
                response_reference=reference,
                case_reference=case.case_reference,
                response_type=response_type,
                deliverable_version_reference=version.deliverable_version_reference,
                deliverable_version_number=version.version_number,
                stated_by_contact_reference=contact.contact_reference,
                stated_by_name=contact.name,
                stated_at=_fmt_utc(stated),
                received_at=now_text,
                request_category=category,
                reason_text=reason_text,
                affected_area=affected_area,
                addressed_by_deliverable_version_reference=(
                    existing.addressed_by_deliverable_version_reference if existing is not None else None
                ),
                recorded_at=existing.recorded_at if existing is not None else now_text,
                refreshed_at=now_text,
            )
            self.config.client_responses[reference] = mirror
            if existing is None:
                self._event(
                    case.case_reference,
                    "client_response_mirrored",
                    version_reference=version.deliverable_version_reference,
                    reason_code=response_type,
                    peer_reference=reference,
                )
            return mirror.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    # -- read tools -------------------------------------------------------
    @tool
    def get_deliverable_version(
        self, case_reference: str, deliverable_version_reference: str
    ) -> Dict[str, object]:
        """Read one deliverable version in full, with its files, links, deliveries and responses.

        Args:
            case_reference: BriefDesk case reference.
            deliverable_version_reference: Version reference, e.g.
                DLV-HALV-Q2-2026-DWELL-0001.

        Returns:
            The stored version with its status, named dataset version, query and calculation
            citations, run and exit status, both files with lowercase-hex SHA-256, supersession
            and void links, every delivery record and its mirrored client responses.
        """
        try:
            case = self._case(case_reference)
            version = self._version(case.case_reference, deliverable_version_reference)
            payload = version.model_dump()
            payload["deliveries"] = [
                delivery.model_dump()
                for delivery in self._version_deliveries(version.deliverable_version_reference)
            ]
            payload["client_responses"] = [
                response.model_dump()
                for response in self._version_responses(version.deliverable_version_reference)
            ]
            return payload
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_deliverable_versions(
        self, case_reference: str, page: int = 1, page_size: int = 25
    ) -> Dict[str, object]:
        """List a case's numbered deliverable versions, oldest first, flagging the current one.

        Args:
            case_reference: BriefDesk case reference.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 25.

        Returns:
            total_count, page, page_size, has_more and versions, each with its reference, number,
            status, is_current, dataset version number, assembly instant, live delivery count and
            supersession or void reason code.
        """
        try:
            case = self._case(case_reference)
            current = self._current_version(case.case_reference)
            rows = sorted(
                (
                    version
                    for version in self.config.deliverable_versions.values()
                    if version.case_reference == case.case_reference
                ),
                key=lambda entry: entry.version_number,
            )
            selected, total, page_number, size = self._page(rows, page, page_size)
            return {
                "case_reference": case.case_reference,
                "total_count": total,
                "page": page_number,
                "page_size": size,
                "has_more": page_number * size < total,
                "versions": [
                    {
                        "deliverable_version_reference": version.deliverable_version_reference,
                        "version_number": version.version_number,
                        "status": version.status,
                        "is_current": current is not None
                        and current.deliverable_version_reference == version.deliverable_version_reference,
                        "dataset_version_number": version.dataset_version_number,
                        "assembled_at": version.assembled_at,
                        "live_delivery_count": len(
                            self._live_deliveries(version.deliverable_version_reference)
                        ),
                        "supersession_reason_code": version.supersession_reason_code,
                        "void_reason_code": version.void_reason_code,
                    }
                    for version in selected
                ],
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_deliveries(
        self,
        case_reference: str,
        deliverable_version_reference: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> Dict[str, object]:
        """List a case's delivery records, live and voided, in recorded sequence.

        Args:
            case_reference: BriefDesk case reference.
            deliverable_version_reference: Optional filter to one deliverable version.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 25.

        Returns:
            total_count, page, page_size, has_more and deliveries, each with its reference,
            version number, frozen recipient, method, America/Chicago instant, delivered_late,
            status and void reason code.
        """
        try:
            case = self._case(case_reference)
            rows = [
                delivery
                for delivery in self.config.deliveries.values()
                if delivery.case_reference == case.case_reference
            ]
            if deliverable_version_reference is not None:
                wanted = _text(deliverable_version_reference, "deliverable_version_reference")
                rows = [row for row in rows if row.deliverable_version_reference == wanted]
            rows.sort(key=lambda entry: entry.delivery_reference)
            selected, total, page_number, size = self._page(rows, page, page_size)
            return {
                "case_reference": case.case_reference,
                "total_count": total,
                "page": page_number,
                "page_size": size,
                "has_more": page_number * size < total,
                "deliveries": [
                    {
                        "delivery_reference": row.delivery_reference,
                        "deliverable_version_reference": row.deliverable_version_reference,
                        "deliverable_version_number": row.deliverable_version_number,
                        "recipient_contact_reference": row.recipient_contact_reference,
                        "recipient_name": row.recipient_name,
                        "method_code": row.method_code,
                        "delivered_at": row.delivered_at_local,
                        "delivered_late": row.delivered_late,
                        "status": row.status,
                        "void_reason_code": row.void_reason_code,
                    }
                    for row in selected
                ],
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_client_responses(
        self,
        case_reference: str,
        deliverable_version_reference: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> Dict[str, object]:
        """List a case's mirrored client responses in stated order.

        Args:
            case_reference: BriefDesk case reference.
            deliverable_version_reference: Optional filter to responses about one version.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 25.

        Returns:
            total_count, page, page_size, has_more and responses, each with its BriefDesk
            reference, type, the version it answers, stating contact, instants, request category,
            reason text, affected area and the version that addressed it.
        """
        try:
            case = self._case(case_reference)
            rows = [
                response
                for response in self.config.client_responses.values()
                if response.case_reference == case.case_reference
            ]
            if deliverable_version_reference is not None:
                wanted = _text(deliverable_version_reference, "deliverable_version_reference")
                rows = [row for row in rows if row.deliverable_version_reference == wanted]
            rows.sort(key=lambda entry: (entry.stated_at, entry.response_reference))
            selected, total, page_number, size = self._page(rows, page, page_size)
            return {
                "case_reference": case.case_reference,
                "total_count": total,
                "page": page_number,
                "page_size": size,
                "has_more": page_number * size < total,
                "responses": [
                    {
                        "response_reference": row.response_reference,
                        "response_type": row.response_type,
                        "deliverable_version_reference": row.deliverable_version_reference,
                        "deliverable_version_number": row.deliverable_version_number,
                        "stated_by_contact_reference": row.stated_by_contact_reference,
                        "stated_by_name": row.stated_by_name,
                        "stated_at": row.stated_at,
                        "request_category": row.request_category,
                        "reason_text": row.reason_text,
                        "affected_area": row.affected_area,
                        "addressed_by_deliverable_version_reference": row.addressed_by_deliverable_version_reference,
                    }
                    for row in selected
                ],
            }
        except _Refusal as refusal:
            return refusal.payload

    def _evidence_findings(self, version: DeliverableVersion) -> List[Dict[str, str]]:
        findings: List[Dict[str, str]] = []

        dataset = self.config.dataset_versions.get(version.dataset_version_reference)
        if dataset is None:
            findings.append(
                {
                    "check_code": "dataset_still_published",
                    "status": "unknown",
                    "message": f"{version.dataset_version_reference} is no longer mirrored",
                }
            )
        elif dataset.status != "published" or dataset.superseded_by_version_reference:
            successor = dataset.superseded_by_version_reference or "a later version"
            findings.append(
                {
                    "check_code": "dataset_still_published",
                    "status": "stale",
                    "message": f"{dataset.dataset_version_reference} status is {dataset.status} and superseded by {successor}",
                }
            )
        else:
            findings.append(
                {
                    "check_code": "dataset_still_published",
                    "status": "passed",
                    "message": f"{dataset.dataset_version_reference} is still the current published dataset version",
                }
            )

        query_messages: List[str] = []
        query_stale = False
        query_unknown = False
        for citation in version.query_result_citations:
            query = self.config.query_results.get(
                f"{citation.query_reference}@{citation.version_number}"
            )
            if query is None:
                query_unknown = True
                query_messages.append(
                    f"{citation.query_reference} v{citation.version_number} is no longer mirrored"
                )
            elif query.standing != "active":
                query_stale = True
                query_messages.append(
                    f"{citation.query_reference} v{citation.version_number} standing is {query.standing}"
                )
        findings.append(
            {
                "check_code": "query_still_active",
                "status": "stale" if query_stale else ("unknown" if query_unknown else "passed"),
                "message": "; ".join(query_messages) if query_messages else "every cited query version is still active",
            }
        )

        calc_messages: List[str] = []
        calc_stale = False
        calc_unknown = False
        for citation in version.calculation_citations:
            calculation = self.config.calculations.get(citation.calculation_reference)
            if calculation is None:
                calc_unknown = True
                calc_messages.append(f"{citation.calculation_reference} is no longer mirrored")
            elif calculation.status != "active":
                calc_stale = True
                calc_messages.append(
                    f"{citation.calculation_reference} status is {calculation.status}"
                )
        findings.append(
            {
                "check_code": "calculation_still_active",
                "status": "stale" if calc_stale else ("unknown" if calc_unknown else "passed"),
                "message": "; ".join(calc_messages) if calc_messages else "every cited calculation is still active",
            }
        )

        run = self.config.runs.get(version.run_reference)
        if run is None:
            findings.append(
                {
                    "check_code": "run_still_succeeded",
                    "status": "unknown",
                    "message": f"{version.run_reference} is no longer mirrored",
                }
            )
            findings.append(
                {
                    "check_code": "files_match_run",
                    "status": "unknown",
                    "message": f"{version.run_reference} is no longer mirrored, so the manifest cannot be compared",
                }
            )
            return findings
        if run.status == "succeeded" and run.exit_status == 0:
            findings.append(
                {
                    "check_code": "run_still_succeeded",
                    "status": "passed",
                    "message": f"{run.run_reference} exit_status 0",
                }
            )
        else:
            findings.append(
                {
                    "check_code": "run_still_succeeded",
                    "status": "stale",
                    "message": f"{run.run_reference} is now mirrored as {run.status} with exit_status {run.exit_status}",
                }
            )

        manifest = {entry.relative_path: entry for entry in run.generated_files}
        mismatches: List[str] = []
        for frozen in version.files:
            entry = manifest.get(frozen.source_run_path)
            if entry is None:
                mismatches.append(f"{frozen.source_run_path} is missing from the run manifest")
            elif entry.size_bytes != frozen.size_bytes or entry.sha256 != frozen.sha256:
                mismatches.append(f"{frozen.source_run_path} no longer matches its frozen digest")
        findings.append(
            {
                "check_code": "files_match_run",
                "status": "stale" if mismatches else "passed",
                "message": "; ".join(mismatches) if mismatches else "both frozen digests match the run manifest",
            }
        )
        return findings

    @tool
    def get_case_delivery_standing(self, case_reference: str) -> Dict[str, object]:
        """The completion check for a case: current version, delivery, response and evidence drift.

        Args:
            case_reference: BriefDesk case reference already mirrored.

        Returns:
            completion_status (not_started, assembled, delivered, accepted or revision_requested),
            current_version with its run, files and due instant, the cited query versions and
            calculations with their present standing, live deliveries, the latest client response
            and evidence_findings flagging any citation that has since gone stale.
        """
        try:
            case = self._case(case_reference)
            version = self._current_version(case.case_reference)
            read_at = self._now_text()
            if version is None:
                return {
                    "case_reference": case.case_reference,
                    "completion_status": "not_started",
                    "current_version": None,
                    "cited_query_versions": [],
                    "cited_calculations": [],
                    "live_deliveries": [],
                    "client_response": None,
                    "evidence_stale": False,
                    "evidence_findings": [],
                    "read_at": read_at,
                }
            live = sorted(
                self._live_deliveries(version.deliverable_version_reference),
                key=lambda entry: entry.delivery_reference,
            )
            responses = self._version_responses(version.deliverable_version_reference)
            latest = responses[-1] if responses else None
            if live and latest is not None and latest.response_type == "accepted":
                completion = "accepted"
            elif live and latest is not None and latest.response_type == "revision_requested":
                completion = "revision_requested"
            elif live:
                completion = "delivered"
            else:
                completion = "assembled"
            findings = self._evidence_findings(version)
            run = self.config.runs.get(version.run_reference)
            return {
                "case_reference": case.case_reference,
                "completion_status": completion,
                "current_version": {
                    "deliverable_version_reference": version.deliverable_version_reference,
                    "version_number": version.version_number,
                    "status": version.status,
                    "is_delivered": bool(live),
                    "dataset_version_reference": version.dataset_version_reference,
                    "dataset_version_number": version.dataset_version_number,
                    "run_reference": version.run_reference,
                    "run_status": run.status if run is not None else None,
                    "run_exit_status": version.run_exit_status,
                    "files": [
                        {
                            "format_code": entry.format_code,
                            "file_name": entry.file_name,
                            "size_bytes": entry.size_bytes,
                            "sha256": entry.sha256,
                        }
                        for entry in version.files
                    ],
                    "assembled_at": version.assembled_at,
                    "deliverable_due_at": version.deliverable_due_at,
                },
                "cited_query_versions": [
                    {
                        "query_reference": citation.query_reference,
                        "version_number": citation.version_number,
                        "query_kind": citation.query_kind,
                        "standing_now": (
                            self.config.query_results[
                                f"{citation.query_reference}@{citation.version_number}"
                            ].standing
                            if f"{citation.query_reference}@{citation.version_number}"
                            in self.config.query_results
                            else None
                        ),
                        "checksum_value": citation.checksum_value,
                    }
                    for citation in version.query_result_citations
                ],
                "cited_calculations": [
                    {
                        "calculation_reference": citation.calculation_reference,
                        "status_now": (
                            self.config.calculations[citation.calculation_reference].status
                            if citation.calculation_reference in self.config.calculations
                            else None
                        ),
                        "group_label": citation.group_label,
                    }
                    for citation in version.calculation_citations
                ],
                "live_deliveries": [
                    {
                        "delivery_reference": row.delivery_reference,
                        "recipient_name": row.recipient_name,
                        "method_code": row.method_code,
                        "delivered_at": row.delivered_at_local,
                        "delivered_late": row.delivered_late,
                    }
                    for row in live
                ],
                "client_response": (
                    None
                    if latest is None
                    else {
                        "response_reference": latest.response_reference,
                        "response_type": latest.response_type,
                        "request_category": latest.request_category,
                        "stated_at": latest.stated_at,
                        "addressed_by_deliverable_version_reference": latest.addressed_by_deliverable_version_reference,
                    }
                ),
                "evidence_stale": any(finding["status"] == "stale" for finding in findings),
                "evidence_findings": findings,
                "read_at": read_at,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def verify_deliverable_files(
        self, case_reference: str, deliverable_version_reference: str
    ) -> Dict[str, object]:
        """Compare a version's frozen workbook and PDF digests with the cited run's manifest.

        Args:
            case_reference: BriefDesk case reference.
            deliverable_version_reference: Version reference whose files are verified.

        Returns:
            run_reference, all_matched and per-file results with the frozen and current size and
            SHA-256; a mismatch is a normal result and never edits the frozen version.
        """
        try:
            case = self._case(case_reference)
            version = self._version(case.case_reference, deliverable_version_reference)
            run = self.config.runs.get(version.run_reference)
            if run is None:
                raise _Refusal(
                    "run_not_mirrored",
                    f"{version.run_reference} is no longer mirrored, so its files cannot be verified",
                    "run_reference",
                )
            manifest = {entry.relative_path: entry for entry in run.generated_files}
            rows: List[Dict[str, object]] = []
            for frozen in version.files:
                entry = manifest.get(frozen.source_run_path)
                rows.append(
                    {
                        "format_code": frozen.format_code,
                        "source_run_path": frozen.source_run_path,
                        "frozen_size_bytes": frozen.size_bytes,
                        "run_size_bytes": entry.size_bytes if entry is not None else None,
                        "frozen_sha256": frozen.sha256,
                        "run_sha256": entry.sha256 if entry is not None else None,
                        "media_type": entry.media_type if entry is not None else frozen.media_type,
                        "matched": entry is not None
                        and entry.size_bytes == frozen.size_bytes
                        and entry.sha256 == frozen.sha256
                        and entry.media_type == frozen.media_type,
                    }
                )
            return {
                "case_reference": case.case_reference,
                "deliverable_version_reference": version.deliverable_version_reference,
                "run_reference": run.run_reference,
                "all_matched": bool(rows) and all(row["matched"] for row in rows),
                "files": rows,
                "verified_at": self._now_text(),
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_reference_data(self) -> Dict[str, object]:
        """Return the closed vocabularies this desk accepts, with media types where relevant.

        Returns:
            deliverable_formats with their media types, delivery_methods, version statuses,
            supersession, void and delivery-void reason codes, client response types and request
            categories, run statuses and the peer standing values consumed from other members.
        """
        return {
            "deliverable_formats": [
                {"format_code": "xlsx", "media_type": XLSX_MEDIA_TYPE},
                {"format_code": "pdf", "media_type": PDF_MEDIA_TYPE},
            ],
            "delivery_methods": list(DELIVERY_METHODS),
            "deliverable_version_statuses": list(VERSION_STATUSES),
            "supersession_reason_codes": list(SUPERSESSION_REASONS),
            "void_reason_codes": list(VOID_REASONS),
            "delivery_void_reason_codes": list(DELIVERY_VOID_REASONS),
            "client_response_types": list(RESPONSE_TYPES),
            "client_response_request_categories": list(RESPONSE_CATEGORIES),
            "run_statuses": list(RUN_STATUSES),
            "peer_standing_values": {
                "dataset_version": list(DATASET_STANDINGS),
                "query_version": list(QUERY_STANDINGS),
                "calculation": list(QUERY_STANDINGS),
            },
        }


DATABASE_SCHEMA = [
    ClientContact,
    CaseMirror,
    TableRowCount,
    DatasetVersionMirror,
    QueryColumn,
    QueryResultMirror,
    CalcResult,
    CalculationMirror,
    RunGeneratedFile,
    RunReferenceMirror,
    QueryCitation,
    CalcCitationResult,
    CalculationCitation,
    DeliverableFile,
    ReadinessFinding,
    DeliverableVersion,
    DeliveryRecord,
    ClientResponseMirror,
    DeliverableEvent,
    ReportDeskState,
]

TOOL_CLASS = ReportDesk
