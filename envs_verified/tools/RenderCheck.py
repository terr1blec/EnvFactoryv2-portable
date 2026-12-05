"""RenderCheck: Blue Heron Web Studio's rendered-page inspection desk."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Union
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from src.utils.decorator import tool

EvidenceKind = Literal[
    "domain-delegation",
    "hosting-documentation",
    "rendered-page",
    "public-record",
    "form-return",
]
CaptureState = Literal["current", "voided"]
CaptureVoidReasonCode = Literal[
    "RETAKEN",
    "WRONG_CASE",
    "WRONG_PAGE_PATH",
    "WRONG_DOMAIN_CHECK_INSTANT",
    "WRONG_CAPTURE_INSTANT",
    "BAD_SNAPSHOT_CHECKSUM",
]
ExtractionVoidReasonCode = Literal[
    "MISKEYED_RECORD_FIELD",
    "RECORD_NOT_ON_CAPTURE",
    "RETAKEN",
]
RecordTypeCode = Literal["STORE_VISIT"]
DeskEventType = Literal[
    "HANDOVER_MIRRORED",
    "STANDING_MIRRORED",
    "CAPTURE_RECORDED",
    "CAPTURE_RETAKEN",
    "CAPTURE_VOIDED",
    "EXTRACTION_RECORDED",
    "EXTRACTION_VOIDED",
]
ReasonCode = Literal[
    "RETAKEN",
    "WRONG_CASE",
    "WRONG_PAGE_PATH",
    "WRONG_DOMAIN_CHECK_INSTANT",
    "WRONG_CAPTURE_INSTANT",
    "BAD_SNAPSHOT_CHECKSUM",
    "MISKEYED_RECORD_FIELD",
    "RECORD_NOT_ON_CAPTURE",
]

EVIDENCE_KINDS = [
    "domain-delegation",
    "hosting-documentation",
    "rendered-page",
    "public-record",
    "form-return",
]
CAPTURE_STATES = ["current", "voided"]
CAPTURE_VOID_REASON_CODES = [
    "RETAKEN",
    "WRONG_CASE",
    "WRONG_PAGE_PATH",
    "WRONG_DOMAIN_CHECK_INSTANT",
    "WRONG_CAPTURE_INSTANT",
    "BAD_SNAPSHOT_CHECKSUM",
]
EXTRACTION_VOID_REASON_CODES = ["MISKEYED_RECORD_FIELD", "RECORD_NOT_ON_CAPTURE", "RETAKEN"]
RECORD_TYPES = {
    "STORE_VISIT": {
        "record_label": "Hillside store visit",
        "required_field_keys": [
            "name",
            "street_address",
            "address_locality",
            "address_region",
            "postal_code",
            "address_country",
            "hours",
        ],
    },
}
HOURS_ROW_KEYS = ["day_of_week", "opens", "closes"]
FORMAT_RULES = {
    "instant": "UTC ISO 8601",
    "snapshot_checksum": "lowercase hex SHA-256, 64 chars",
    "page_path": "leading /, no scheme, host or fragment",
    "hostname": "lowercase FQDN",
    "heading_levels": "1-6",
}

HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
)
CHECKSUM_RE = re.compile(r"^[0-9a-f]{64}$")


class Heading(BaseModel):
    level: int = Field(..., ge=1, le=6, description="Heading level 1-6 in document order.")
    text: str = Field(..., description="Heading text exactly as rendered.")


class HoursRow(BaseModel):
    day_of_week: str = Field(..., description="Day name exactly as rendered.")
    opens: str = Field(..., description="Opening time exactly as rendered.")
    closes: str = Field(..., description="Closing time exactly as rendered.")


class StoreVisitFields(BaseModel):
    name: str = Field(..., description="Rendered business name.")
    street_address: str = Field(..., description="Rendered street address.")
    address_locality: str = Field(..., description="Rendered locality.")
    address_region: str = Field(..., description="Rendered region.")
    postal_code: str = Field(..., description="Rendered postal code.")
    address_country: str = Field(..., description="Rendered country.")
    hours: Union[str, List[HoursRow]] = Field(
        ..., description="Per-day rendered rows in rendered order, or one verbatim hours string."
    )


class CaseHandover(BaseModel):
    case_reference: str = Field(..., description="CutoverDesk case identifier.")
    hostname: str = Field(..., description="Lowercase FQDN of the client's public site.")
    client_name: str = Field(..., description="Client business name as handed over.")
    source_host: str = Field(..., description="Host the site is being moved off.")
    target_host: str = Field(..., description="Managed host the site is moving onto.")
    required_evidence_kinds: List[EvidenceKind] = Field(
        ..., description="Acceptance evidence kinds the case requires."
    )
    mirrored_at: str = Field(..., description="UTC instant the handover was filed into this desk.")


class DomainCheckStanding(BaseModel):
    check_reference: str = Field(..., description="DomainDesk check identifier.")
    case_reference: str = Field(..., description="Case the standing belongs to.")
    hostname: str = Field(..., description="Hostname the check was made for.")
    post_change_checked_as_of: str = Field(..., description="UTC instant of the post-change delegation read.")
    completeness: bool = Field(..., description="True only when both delegation reads are held.")
    citable: bool = Field(..., description="False when DomainDesk has voided the check.")
    is_current: bool = Field(..., description="True for the case's most recently mirrored standing.")
    mirrored_at: str = Field(..., description="UTC instant the standing was filed into this desk.")


class RenderCapture(BaseModel):
    capture_reference: str = Field(..., description="Local capture identifier.")
    case_reference: str = Field(..., description="Case the capture belongs to.")
    hostname: str = Field(..., description="Case hostname copied at capture time.")
    page_path: str = Field(..., description="Path observed, leading slash.")
    captured_at: str = Field(..., description="UTC instant of the capture.")
    follows_check_reference: str = Field(..., description="Domain check the capture was gated on.")
    follows_checked_as_of: str = Field(..., description="Post-change instant copied from that standing.")
    http_status: int = Field(..., ge=100, le=599, description="Final response status after redirects.")
    final_url: str = Field(..., description="Absolute URL actually served after redirects.")
    redirect_count: int = Field(default=0, ge=0, description="Redirect hops followed.")
    content_type: Optional[str] = Field(default=None, description="Final Content-Type header value.")
    title: str = Field(..., description="Document title exactly as rendered; may be empty.")
    headings: List[Heading] = Field(..., description="Ordered h1-h6 headings; may be empty.")
    asset_count: int = Field(..., ge=0, description="Subresource fetches completed, excluding the document.")
    snapshot_checksum: str = Field(..., description="Lowercase hex SHA-256 of this single capture.")
    state: CaptureState = Field(..., description="current or voided.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant the capture was voided.")
    void_reason_code: Optional[CaptureVoidReasonCode] = Field(
        default=None, description="Capture void reason code."
    )
    supersedes_capture_reference: Optional[str] = Field(
        default=None, description="Capture this one retook, if any."
    )
    retaken_by_capture_reference: Optional[str] = Field(
        default=None, description="Capture that replaced this RETAKEN capture."
    )
    recorded_at: str = Field(..., description="UTC instant the capture record was written.")


class PublicRecordExtraction(BaseModel):
    extraction_reference: str = Field(..., description="Local extraction identifier.")
    case_reference: str = Field(..., description="Case the record was extracted for.")
    capture_reference: str = Field(..., description="Capture the record was read from.")
    capture_checksum: str = Field(..., description="Snapshot checksum of that capture.")
    record_type: RecordTypeCode = Field(..., description="Record type code.")
    record_label: str = Field(..., description="Human label of the record type.")
    fields: StoreVisitFields = Field(..., description="Verbatim rendered field values.")
    extracted_at: str = Field(..., description="UTC instant of extraction.")
    state: CaptureState = Field(..., description="current or voided.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant voided.")
    void_reason_code: Optional[ExtractionVoidReasonCode] = Field(
        default=None, description="Extraction void reason code."
    )
    superseded_by_extraction_reference: Optional[str] = Field(
        default=None, description="Later extraction that replaced this one."
    )


class DeskEvent(BaseModel):
    event_reference: str = Field(..., description="Local event identifier.")
    event_type: DeskEventType = Field(..., description="What happened at the desk.")
    occurred_at: str = Field(..., description="UTC instant of the event.")
    case_reference: str = Field(..., description="Case the event belongs to.")
    subject_reference: str = Field(..., description="Reference the event concerns.")
    reason_code: Optional[ReasonCode] = Field(default=None, description="Void or retake reason code.")


class RenderCheckState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T16:00:00+00:00",
        description="Desk clock, advanced by the runtime; never read from the wall clock.",
    )
    cases: Dict[str, CaseHandover] = Field(default_factory=dict, description="Filed case handovers.")
    standings: Dict[str, DomainCheckStanding] = Field(
        default_factory=dict, description="Mirrored domain-check standings keyed by check reference."
    )
    captures: Dict[str, RenderCapture] = Field(default_factory=dict, description="Render captures.")
    extractions: Dict[str, PublicRecordExtraction] = Field(
        default_factory=dict, description="Public record extractions."
    )
    events: Dict[str, DeskEvent] = Field(default_factory=dict, description="Append-only desk audit trail.")
    capture_seq: int = Field(default=0, description="Last issued capture sequence number.")
    extraction_seq: int = Field(default=0, description="Last issued extraction sequence number.")
    event_seq: int = Field(default=0, description="Last issued event sequence number.")


DATABASE_SCHEMA = [
    Heading,
    HoursRow,
    StoreVisitFields,
    CaseHandover,
    DomainCheckStanding,
    RenderCapture,
    PublicRecordExtraction,
    DeskEvent,
    RenderCheckState,
]

AUTHORING_POLICY = {
    "seed": ["/cases", "/standings"],
    "advance": [],
    "protected": [
        "/current_time",
        "/captures",
        "/extractions",
        "/events",
        "/capture_seq",
        "/extraction_seq",
        "/event_seq",
    ],
    "collections": {
        "/cases": {"key": "case_reference"},
        "/standings": {"key": "check_reference"},
        "/captures": {
            "key": "capture_reference",
            "counter": "/capture_seq",
            "counter_prefix": "RC-",
            "counter_offset": 0,
        },
        "/extractions": {
            "key": "extraction_reference",
            "counter": "/extraction_seq",
            "counter_prefix": "PR-",
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_prefix": "EV-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain links Seed and Advance must not break."""
    before_cases = before.get("cases") or {}
    after_cases = after.get("cases") or {}
    for reference, row in before_cases.items():
        current = after_cases.get(reference)
        if current is None:
            raise ValueError(f"case {reference}: a filed handover cannot be removed by {mode}.")
        for field in (
            "hostname",
            "client_name",
            "source_host",
            "target_host",
            "required_evidence_kinds",
            "mirrored_at",
        ):
            if current.get(field) != row.get(field):
                raise ValueError(
                    f"case {reference}.{field}: the filed handover header is immutable; "
                    f"keep {row.get(field)!r} (a different value must be corrected in CutoverDesk)."
                )
    for reference, row in after_cases.items():
        if row.get("case_reference") != reference:
            raise ValueError(
                f"case {reference}.case_reference: the key must equal the record's own "
                f"case_reference {reference!r}; got {row.get('case_reference')!r}."
            )
        kinds = row.get("required_evidence_kinds") or []
        for needed in ("rendered-page", "public-record"):
            if needed not in kinds:
                raise ValueError(
                    f"case {reference}.required_evidence_kinds: must include {needed!r}; got {kinds!r}."
                )
    current_by_case = {}
    for reference, row in (after.get("standings") or {}).items():
        if row.get("check_reference") != reference:
            raise ValueError(
                f"standing {reference}.check_reference: the key must equal the record's own "
                f"check_reference {reference!r}; got {row.get('check_reference')!r}."
            )
        case_reference = row.get("case_reference")
        case = after_cases.get(case_reference)
        if case is None:
            raise ValueError(
                f"standing {reference}.case_reference: {case_reference!r} has no filed handover; "
                f"file the case first with a reference present in /cases."
            )
        if row.get("hostname") != case.get("hostname"):
            raise ValueError(
                f"standing {reference}.hostname: must equal the case hostname "
                f"{case.get('hostname')!r}; got {row.get('hostname')!r}."
            )
        if row.get("is_current"):
            if case_reference in current_by_case:
                raise ValueError(
                    f"standing {reference}.is_current: case {case_reference} already has current "
                    f"standing {current_by_case[case_reference]}; only one may be current."
                )
            current_by_case[case_reference] = reference
    for collection in ("captures", "extractions", "events"):
        before_rows = set((before.get(collection) or {}).keys())
        after_rows = set((after.get(collection) or {}).keys())
        if before_rows != after_rows:
            raise ValueError(
                f"/{collection}: this history is written only by the desk tools; {mode} cannot "
                f"add or remove rows."
            )


class RenderCheck:
    def __init__(self, config: dict):
        self.config = RenderCheckState(**config)

    # ------------------------------------------------------------------ helpers
    def _parse_instant(self, raw) -> datetime:
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("an instant must be a non-empty ISO 8601 string")
        text = raw.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        if "T" not in text.upper() and " " not in text:
            raise ValueError("an instant must carry a date and a time")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            raise ValueError("an instant must be an ISO 8601 date and time")
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _format_instant(self, moment: datetime) -> str:
        moment = moment.astimezone(timezone.utc)
        text = moment.strftime("%Y-%m-%dT%H:%M:%S")
        if moment.microsecond:
            text += ".%06d" % moment.microsecond
        return text + "Z"

    def _now(self) -> datetime:
        return self._parse_instant(self.config.current_time)

    def _now_iso(self) -> str:
        return self._format_instant(self._now())

    def _err(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _str_arg(self, value, field: str, allow_blank: bool = False) -> Optional[dict]:
        if not isinstance(value, str):
            return self._err("INVALID_ARGUMENT", f"{field} must be a string.", field)
        if not allow_blank and not value.strip():
            return self._err("INVALID_ARGUMENT", f"{field} must not be blank.", field)
        return None

    def _bool_arg(self, value, field: str) -> Optional[dict]:
        if not isinstance(value, bool):
            return self._err("INVALID_ARGUMENT", f"{field} must be a boolean.", field)
        return None

    def _int_arg(
        self, value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None
    ) -> Optional[dict]:
        if not isinstance(value, int) or isinstance(value, bool):
            return self._err("INVALID_ARGUMENT", f"{field} must be an integer.", field)
        if minimum is not None and value < minimum:
            return self._err("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
        if maximum is not None and value > maximum:
            return self._err("INVALID_ARGUMENT", f"{field} must be at most {maximum}.", field)
        return None

    def _peek_id(self, state: RenderCheckState, prefix: str, field: str, width: int, taken) -> tuple:
        sequence = getattr(state, field)
        while True:
            sequence += 1
            reference = "%s%0*d" % (prefix, width, sequence)
            if reference not in taken:
                return sequence, reference

    def _add_event(
        self,
        state: RenderCheckState,
        event_type: str,
        occurred_at: str,
        case_reference: str,
        subject_reference: str,
        reason_code: Optional[str] = None,
    ) -> str:
        sequence, reference = self._peek_id(state, "EV-", "event_seq", 4, state.events)
        state.event_seq = sequence
        state.events[reference] = DeskEvent(
            event_reference=reference,
            event_type=event_type,
            occurred_at=occurred_at,
            case_reference=case_reference,
            subject_reference=subject_reference,
            reason_code=reason_code,
        )
        return reference

    def _current_standing(self, case_reference: str) -> Optional[DomainCheckStanding]:
        for standing in self.config.standings.values():
            if standing.case_reference == case_reference and standing.is_current:
                return standing
        return None

    def _current_capture(
        self, case_reference: str, hostname: str, page_path: str
    ) -> Optional[RenderCapture]:
        for capture in self.config.captures.values():
            if (
                capture.case_reference == case_reference
                and capture.hostname == hostname
                and capture.page_path == page_path
                and capture.state == "current"
            ):
                return capture
        return None

    def _extractions_citing(self, capture_reference: str, state: Optional[str] = None) -> List[PublicRecordExtraction]:
        rows = [
            row
            for row in self.config.extractions.values()
            if row.capture_reference == capture_reference
            and (state is None or row.state == state)
        ]
        return sorted(rows, key=lambda row: row.extraction_reference)

    def _case_dict(self, case: CaseHandover) -> dict:
        return {
            "case_reference": case.case_reference,
            "hostname": case.hostname,
            "client_name": case.client_name,
            "source_host": case.source_host,
            "target_host": case.target_host,
            "required_evidence_kinds": list(case.required_evidence_kinds),
            "mirrored_at": case.mirrored_at,
        }

    def _standing_dict(self, standing: DomainCheckStanding) -> dict:
        return {
            "check_reference": standing.check_reference,
            "case_reference": standing.case_reference,
            "hostname": standing.hostname,
            "post_change_checked_as_of": standing.post_change_checked_as_of,
            "completeness": standing.completeness,
            "citable": standing.citable,
            "is_current": standing.is_current,
            "mirrored_at": standing.mirrored_at,
        }

    def _capture_dict(self, capture: RenderCapture) -> dict:
        return {
            "capture_reference": capture.capture_reference,
            "case_reference": capture.case_reference,
            "hostname": capture.hostname,
            "page_path": capture.page_path,
            "captured_at": capture.captured_at,
            "follows_check_reference": capture.follows_check_reference,
            "follows_checked_as_of": capture.follows_checked_as_of,
            "http_status": capture.http_status,
            "final_url": capture.final_url,
            "redirect_count": capture.redirect_count,
            "content_type": capture.content_type,
            "title": capture.title,
            "headings": [{"level": row.level, "text": row.text} for row in capture.headings],
            "asset_count": capture.asset_count,
            "snapshot_checksum": capture.snapshot_checksum,
            "state": capture.state,
            "voided_at": capture.voided_at,
            "void_reason_code": capture.void_reason_code,
            "supersedes_capture_reference": capture.supersedes_capture_reference,
            "retaken_by_capture_reference": capture.retaken_by_capture_reference,
            "recorded_at": capture.recorded_at,
        }

    def _extraction_dict(self, extraction: PublicRecordExtraction) -> dict:
        return {
            "extraction_reference": extraction.extraction_reference,
            "case_reference": extraction.case_reference,
            "capture_reference": extraction.capture_reference,
            "capture_checksum": extraction.capture_checksum,
            "record_type": extraction.record_type,
            "record_label": extraction.record_label,
            "fields": extraction.fields.model_dump(),
            "extracted_at": extraction.extracted_at,
            "state": extraction.state,
            "voided_at": extraction.voided_at,
            "void_reason_code": extraction.void_reason_code,
            "superseded_by_extraction_reference": extraction.superseded_by_extraction_reference,
        }

    # ------------------------------------------------------------------- tools
    @tool
    def get_reference_data(self) -> dict:
        """Return the desk's closed vocabularies and format rules before any write.

        Returns:
            The record types with their required rendered field keys, capture states, capture
            and extraction void reason codes, the shared evidence kinds and the format rules
            for instants, checksums, page paths, hostnames and heading levels.
        """
        return {
            "record_types": [
                {
                    "record_type": record_type,
                    "record_label": spec["record_label"],
                    "required_field_keys": list(spec["required_field_keys"]),
                }
                for record_type, spec in RECORD_TYPES.items()
            ],
            "capture_states": list(CAPTURE_STATES),
            "capture_void_reason_codes": list(CAPTURE_VOID_REASON_CODES),
            "extraction_void_reason_codes": list(EXTRACTION_VOID_REASON_CODES),
            "evidence_kinds": list(EVIDENCE_KINDS),
            "format_rules": dict(FORMAT_RULES),
        }

    @tool
    def mirror_case_handover(
        self,
        case_reference: str,
        hostname: str,
        client_name: str,
        source_host: str,
        target_host: str,
        required_evidence_kinds: List[str],
    ) -> dict:
        """File the CutoverDesk case handover so captures bind to the coordinator's case.

        The hostname becomes the only host a capture may resolve to. Required evidence kinds
        must be drawn from the shared five and must include rendered-page and public-record.
        A filed header is immutable: repeating it identically returns it unchanged and writes
        no event, while any different value is refused for correction in CutoverDesk.

        Args:
            case_reference: CutoverDesk case identifier, e.g. CK-2026-001.
            hostname: Lowercase FQDN of the client's public site.
            client_name: Client business name from the handover.
            source_host: Host the site is being moved off.
            target_host: Managed host the site is moving onto.
            required_evidence_kinds: Evidence kinds the acceptance requires, from
                ['domain-delegation','hosting-documentation','rendered-page','public-record',
                'form-return']; must include rendered-page and public-record.

        Returns:
            The filed case header under `case`, including its hostname and evidence kinds;
            reuse `case.case_reference` with mirror_domain_check_standing and the capture tools.
        """
        for value, field in (
            (case_reference, "case_reference"),
            (hostname, "hostname"),
            (client_name, "client_name"),
            (source_host, "source_host"),
            (target_host, "target_host"),
        ):
            problem = self._str_arg(value, field)
            if problem:
                return problem
        if not isinstance(required_evidence_kinds, list):
            return self._err(
                "INVALID_ARGUMENT", "required_evidence_kinds must be an array.", "required_evidence_kinds"
            )
        for kind in required_evidence_kinds:
            if not isinstance(kind, str) or kind not in EVIDENCE_KINDS:
                return self._err(
                    "INVALID_EVIDENCE_KIND",
                    f"required_evidence_kinds may only contain values from {EVIDENCE_KINDS}; got {kind!r}.",
                    "required_evidence_kinds",
                )
        for needed in ("rendered-page", "public-record"):
            if needed not in required_evidence_kinds:
                return self._err(
                    "MISSING_REQUIRED_EVIDENCE_KIND",
                    f"required_evidence_kinds must include {needed!r}, the kind this desk supplies.",
                    "required_evidence_kinds",
                )
        if not HOSTNAME_RE.match(hostname):
            return self._err(
                "INVALID_HOSTNAME",
                "hostname must be a lowercase FQDN such as copperkettlecoffee.com.",
                "hostname",
            )
        desired = {
            "hostname": hostname,
            "client_name": client_name,
            "source_host": source_host,
            "target_host": target_host,
            "required_evidence_kinds": list(required_evidence_kinds),
        }
        existing = self.config.cases.get(case_reference)
        if existing is not None:
            differences = [
                field
                for field in (
                    "hostname",
                    "client_name",
                    "source_host",
                    "target_host",
                    "required_evidence_kinds",
                )
                if getattr(existing, field) != desired[field]
            ]
            if not differences:
                return {"case": self._case_dict(existing)}
            if existing.hostname != hostname:
                return self._err(
                    "CASE_HOSTNAME_CONFLICT",
                    "A handover is already filed for this case with a different hostname; "
                    "correct the case header in CutoverDesk.",
                    "hostname",
                )
            return self._err(
                "CASE_HEADER_CONFLICT",
                f"A handover is already filed for this case with different {differences[0]}; "
                "correct the case header in CutoverDesk rather than re-mirroring it here.",
                differences[0],
            )
        candidate = self.config.model_copy(deep=True)
        mirrored_at = self._now_iso()
        candidate.cases[case_reference] = CaseHandover(
            case_reference=case_reference,
            hostname=hostname,
            client_name=client_name,
            source_host=source_host,
            target_host=target_host,
            required_evidence_kinds=list(required_evidence_kinds),
            mirrored_at=mirrored_at,
        )
        self._add_event(candidate, "HANDOVER_MIRRORED", mirrored_at, case_reference, case_reference)
        self.config = RenderCheckState(**candidate.model_dump())
        return {"case": self._case_dict(self.config.cases[case_reference])}

    @tool
    def read_case(self, case_reference: str) -> dict:
        """Show a filed case with its mirrored standings, captures and extractions.

        Args:
            case_reference: Case to read, as filed by mirror_case_handover.

        Returns:
            The case header under `case`, its `domain_checks` oldest first with is_current flags,
            its `captures` oldest first with their extraction references, and its `extractions`
            with states and void codes.
        """
        problem = self._str_arg(case_reference, "case_reference")
        if problem:
            return problem
        case = self.config.cases.get(case_reference)
        if case is None:
            return self._err(
                "CASE_NOT_FOUND", "No case handover is filed for this case reference.", "case_reference"
            )
        standings = sorted(
            (row for row in self.config.standings.values() if row.case_reference == case_reference),
            key=lambda row: (self._parse_instant(row.mirrored_at), row.check_reference),
        )
        captures = sorted(
            (row for row in self.config.captures.values() if row.case_reference == case_reference),
            key=lambda row: (self._parse_instant(row.captured_at), row.capture_reference),
        )
        extraction_rows = sorted(
            (row for row in self.config.extractions.values() if row.case_reference == case_reference),
            key=lambda row: (self._parse_instant(row.extracted_at), row.extraction_reference),
        )
        capture_items = []
        for capture in captures:
            item = self._capture_dict(capture)
            item["extraction_references"] = [
                row.extraction_reference for row in self._extractions_citing(capture.capture_reference)
            ]
            capture_items.append(item)
        return {
            "case": self._case_dict(case),
            "domain_checks": [self._standing_dict(row) for row in standings],
            "captures": capture_items,
            "extractions": [self._extraction_dict(row) for row in extraction_rows],
        }

    @tool
    def list_cases(
        self,
        hostname: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List filed case handovers with their hostnames and current capture counts.

        Args:
            hostname: Optional exact lowercase FQDN filter.
            limit: Maximum rows to return; default 20, range 1-100.
            offset: Rows to skip for pagination; default 0.

        Returns:
            `items` ordered by filing instant ascending, plus `total`, `limit` and `offset`;
            continue with the same filters and a larger offset for the next page.
        """
        if hostname is not None:
            problem = self._str_arg(hostname, "hostname")
            if problem:
                return problem
        limit_value = 20 if limit is None else limit
        offset_value = 0 if offset is None else offset
        problem = self._int_arg(limit_value, "limit", 1, 100) or self._int_arg(offset_value, "offset", 0)
        if problem:
            return problem
        rows = sorted(
            self.config.cases.values(),
            key=lambda row: (self._parse_instant(row.mirrored_at), row.case_reference),
        )
        if hostname is not None:
            rows = [row for row in rows if row.hostname == hostname]
        total = len(rows)
        page = rows[offset_value : offset_value + limit_value]
        items = []
        for case in page:
            items.append(
                {
                    "case_reference": case.case_reference,
                    "hostname": case.hostname,
                    "client_name": case.client_name,
                    "target_host": case.target_host,
                    "current_capture_count": sum(
                        1
                        for capture in self.config.captures.values()
                        if capture.case_reference == case.case_reference and capture.state == "current"
                    ),
                    "mirrored_at": case.mirrored_at,
                }
            )
        return {"items": items, "total": total, "limit": limit_value, "offset": offset_value}

    @tool
    def mirror_domain_check_standing(
        self,
        case_reference: str,
        check_reference: str,
        hostname: str,
        post_change_checked_as_of: str,
        completeness: bool,
        citable: bool,
    ) -> dict:
        """File DomainDesk's domain check as the temporal gate for this case's captures.

        A standing for a new check reference becomes the case's current gate and the earlier
        standing stays readable with is_current false; captures already taken keep the instant
        they actually followed. A filed standing is immutable: repeating an identical mirror is a
        no-op, and a changed instant or gate flag must be filed under a new check reference from
        DomainDesk rather than rewriting a gate existing captures cite.

        Args:
            case_reference: Case the check belongs to, already filed by mirror_case_handover.
            check_reference: DomainDesk domain check identifier, e.g. DC-2026-001.
            hostname: Hostname the check was made for; must equal the case hostname.
            post_change_checked_as_of: UTC ISO 8601 instant of the post-change public
                delegation read; a capture must be strictly later and copies it.
            completeness: True only when the check holds both a pre-change and a post-change
                delegation read; false blocks captures.
            citable: False when DomainDesk has voided the check; false blocks captures.

        Returns:
            The mirrored standing under `standing` with its post-change instant and gate flags;
            pass `standing.check_reference` to capture_render_observation.
        """
        for value, field in (
            (case_reference, "case_reference"),
            (check_reference, "check_reference"),
            (hostname, "hostname"),
            (post_change_checked_as_of, "post_change_checked_as_of"),
        ):
            problem = self._str_arg(value, field)
            if problem:
                return problem
        problem = self._bool_arg(completeness, "completeness") or self._bool_arg(citable, "citable")
        if problem:
            return problem
        case = self.config.cases.get(case_reference)
        if case is None:
            return self._err(
                "CASE_NOT_FOUND", "No case handover is filed for this case reference.", "case_reference"
            )
        if hostname != case.hostname:
            return self._err(
                "HOSTNAME_MISMATCH",
                f"The check hostname must be the hostname filed for this case ({case.hostname}).",
                "hostname",
            )
        try:
            checked = self._parse_instant(post_change_checked_as_of)
        except ValueError as exc:
            return self._err("INVALID_INSTANT", f"post_change_checked_as_of: {exc}.", "post_change_checked_as_of")
        now = self._now()
        if checked > now:
            return self._err(
                "FUTURE_INSTANT",
                "post_change_checked_as_of is later than the desk clock; a read cannot be dated in the future.",
                "post_change_checked_as_of",
            )
        checked_text = self._format_instant(checked)
        existing = self.config.standings.get(check_reference)
        if existing is not None:
            if existing.case_reference != case_reference:
                return self._err(
                    "CHECK_CASE_CONFLICT",
                    f"Check {check_reference} is already filed against case {existing.case_reference}.",
                    "check_reference",
                )
            differences = [
                field
                for field, stored, supplied in (
                    ("hostname", existing.hostname, hostname),
                    ("post_change_checked_as_of", existing.post_change_checked_as_of, checked_text),
                    ("completeness", existing.completeness, completeness),
                    ("citable", existing.citable, citable),
                )
                if stored != supplied
            ]
            if not differences:
                return {"standing": self._standing_dict(existing)}
            return self._err(
                "STANDING_IMMUTABLE",
                f"Standing {check_reference} is already filed with a different {differences[0]} "
                f"(filed {existing.post_change_checked_as_of}, completeness "
                f"{existing.completeness}, citable {existing.citable}); a mirrored gate is never "
                "rewritten in place. Have DomainDesk issue a new check reference and mirror that.",
                differences[0],
            )
        for row in self.config.standings.values():
            if row.case_reference == case_reference and row.post_change_checked_as_of == checked_text:
                return self._err(
                    "CHECK_INSTANT_CONFLICT",
                    f"Case {case_reference} already cites a post-change instant {checked_text} "
                    f"under check {row.check_reference}; cite that check reference instead.",
                    "post_change_checked_as_of",
                )
        candidate = self.config.model_copy(deep=True)
        for row in candidate.standings.values():
            if row.case_reference == case_reference:
                row.is_current = False
        candidate.standings[check_reference] = DomainCheckStanding(
            check_reference=check_reference,
            case_reference=case_reference,
            hostname=hostname,
            post_change_checked_as_of=checked_text,
            completeness=completeness,
            citable=citable,
            is_current=True,
            mirrored_at=self._now_iso(),
        )
        self._add_event(
            candidate, "STANDING_MIRRORED", self._now_iso(), case_reference, check_reference
        )
        self.config = RenderCheckState(**candidate.model_dump())
        return {"standing": self._standing_dict(self.config.standings[check_reference])}

    @tool
    def capture_render_observation(
        self,
        case_reference: str,
        page_path: str,
        check_reference: str,
        http_status: int,
        final_url: str,
        title: str,
        headings: List[Dict[str, Union[int, str]]],
        asset_count: int,
        snapshot_checksum: str,
        captured_at: Optional[str] = None,
        redirect_count: Optional[int] = None,
        content_type: Optional[str] = None,
    ) -> dict:
        """Record the editor's dated render observation of one page at the case hostname.

        The capture is gated on the case's current mirrored domain-check standing: it must be
        complete and citable, and the capture instant must be strictly later than its post-change
        instant and no later than the desk clock. A capture already current for the same case,
        hostname and page path is voided at the desk clock as RETAKEN together with its extraction,
        so a retake must be captured strictly later than that capture's observation and record
        instants.

        Args:
            case_reference: Case whose site was observed.
            page_path: Path observed, leading '/', no scheme, host or fragment; '/' is the root.
            check_reference: Domain check the capture follows; must be the case's current standing.
            http_status: Final response status after redirects, 100-599.
            final_url: Absolute URL actually served; its host must equal the case hostname.
            title: Document title exactly as rendered; may be empty.
            headings: Ordered array of {level: 1-6, text} for h1-h6; may be empty.
            asset_count: Subresource fetches completed, excluding the document itself; >= 0.
            snapshot_checksum: Lowercase hex SHA-256 of this single capture, 64 characters.
            captured_at: UTC ISO 8601 capture instant; defaults to the desk clock.
            redirect_count: Redirect hops followed; default 0.
            content_type: Final Content-Type header value; stored as null when omitted.

        Returns:
            The capture under `capture` with its reference, checksum, state and gate instant;
            pass `capture.capture_reference` to extract_public_record.
        """
        for value, field in (
            (case_reference, "case_reference"),
            (page_path, "page_path"),
            (check_reference, "check_reference"),
            (final_url, "final_url"),
            (snapshot_checksum, "snapshot_checksum"),
        ):
            problem = self._str_arg(value, field)
            if problem:
                return problem
        if not isinstance(title, str):
            return self._err("INVALID_ARGUMENT", "title must be a string; use \"\" for no title.", "title")
        if content_type is not None and not isinstance(content_type, str):
            return self._err("INVALID_ARGUMENT", "content_type must be a string.", "content_type")
        problem = (
            self._int_arg(http_status, "http_status", 100, 599)
            or self._int_arg(asset_count, "asset_count", 0)
            or (
                None
                if redirect_count is None
                else self._int_arg(redirect_count, "redirect_count", 0)
            )
        )
        if problem:
            return problem
        redirect_value = 0 if redirect_count is None else redirect_count
        case = self.config.cases.get(case_reference)
        if case is None:
            return self._err(
                "CASE_NOT_FOUND", "No case handover is filed for this case reference.", "case_reference"
            )
        if not page_path.startswith("/"):
            return self._err(
                "INVALID_PAGE_PATH", "page_path must start with '/' (e.g. /hillside).", "page_path"
            )
        if page_path.startswith("//"):
            return self._err(
                "INVALID_PAGE_PATH", "page_path must not start with '//' or carry a host.", "page_path"
            )
        if "://" in page_path or "#" in page_path:
            return self._err(
                "INVALID_PAGE_PATH",
                "page_path must be a bare path: no scheme, host or fragment.",
                "page_path",
            )
        if not CHECKSUM_RE.match(snapshot_checksum):
            return self._err(
                "INVALID_SNAPSHOT_CHECKSUM",
                "snapshot_checksum must be 64 lowercase hexadecimal characters (SHA-256).",
                "snapshot_checksum",
            )
        if not isinstance(headings, list):
            return self._err("INVALID_ARGUMENT", "headings must be an array.", "headings")
        heading_rows: List[Heading] = []
        for index, item in enumerate(headings):
            if not isinstance(item, dict):
                return self._err(
                    "INVALID_HEADING", f"headings[{index}] must be an object with level and text.", "headings"
                )
            extra = [key for key in item.keys() if key not in ("level", "text")]
            if extra:
                return self._err(
                    "INVALID_HEADING", f"headings[{index}] has unknown keys {extra}; use level and text.", "headings"
                )
            level = item.get("level")
            text = item.get("text")
            if not isinstance(level, int) or isinstance(level, bool) or not 1 <= level <= 6:
                return self._err(
                    "INVALID_HEADING", f"headings[{index}].level must be an integer 1-6.", "headings"
                )
            if not isinstance(text, str):
                return self._err("INVALID_HEADING", f"headings[{index}].text must be a string.", "headings")
            heading_rows.append(Heading(level=level, text=text))
        try:
            parsed_url = urlsplit(final_url)
        except ValueError:
            parsed_url = None
        if parsed_url is None or parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
            return self._err(
                "INVALID_FINAL_URL", "final_url must be an absolute http(s) URL.", "final_url"
            )
        url_host = (parsed_url.hostname or "").lower()
        if url_host != case.hostname:
            return self._err(
                "FINAL_URL_HOST_MISMATCH",
                f"The final URL host must be the case hostname {case.hostname}; got {url_host or final_url!r}.",
                "final_url",
            )
        standing = self._current_standing(case_reference)
        if standing is None:
            return self._err(
                "NO_CURRENT_STANDING",
                "No current domain-check standing is mirrored for this case; mirror DomainDesk's check first.",
                "check_reference",
            )
        if standing.check_reference != check_reference:
            return self._err(
                "STANDING_NOT_CURRENT",
                f"check_reference must be the case's current standing {standing.check_reference}.",
                "check_reference",
            )
        if not standing.completeness:
            return self._err(
                "STANDING_INCOMPLETE",
                "The domain check does not yet hold both a pre-change and a post-change delegation read.",
                "check_reference",
            )
        if not standing.citable:
            return self._err(
                "STANDING_NOT_CITABLE",
                "The domain check has been voided by DomainDesk and cannot gate a capture.",
                "check_reference",
            )
        now = self._now()
        if captured_at is None:
            captured = now
        else:
            problem = self._str_arg(captured_at, "captured_at")
            if problem:
                return problem
            try:
                captured = self._parse_instant(captured_at)
            except ValueError as exc:
                return self._err("INVALID_INSTANT", f"captured_at: {exc}.", "captured_at")
        gate = self._parse_instant(standing.post_change_checked_as_of)
        if captured <= gate:
            return self._err(
                "CAPTURE_BEFORE_DOMAIN_CHECK",
                f"captured_at must be strictly later than the domain check's post-change instant "
                f"{standing.post_change_checked_as_of}; got {self._format_instant(captured)}.",
                "captured_at",
            )
        if captured > now:
            return self._err(
                "FUTURE_CAPTURE_INSTANT",
                f"captured_at cannot be later than the desk clock {self._now_iso()}; got "
                f"{self._format_instant(captured)}.",
                "captured_at",
            )
        captured_text = self._format_instant(captured)
        previous = self._current_capture(case_reference, case.hostname, page_path)
        if previous is not None:
            prior_floor = max(
                self._parse_instant(previous.captured_at),
                self._parse_instant(previous.recorded_at),
            )
            if captured <= prior_floor:
                return self._err(
                    "CAPTURE_RETAKEN_NOT_LATER",
                    f"A retake of {previous.capture_reference} must be captured strictly later than "
                    f"that capture's observation instant {previous.captured_at} and record instant "
                    f"{previous.recorded_at}; got {captured_text}. Void the earlier capture instead "
                    "of retaking it from an earlier instant.",
                    "captured_at",
                )
        now_text = self._now_iso()
        candidate = self.config.model_copy(deep=True)
        sequence, reference = self._peek_id(candidate, "RC-", "capture_seq", 4, candidate.captures)
        candidate.capture_seq = sequence
        candidate.captures[reference] = RenderCapture(
            capture_reference=reference,
            case_reference=case_reference,
            hostname=case.hostname,
            page_path=page_path,
            captured_at=captured_text,
            follows_check_reference=standing.check_reference,
            follows_checked_as_of=standing.post_change_checked_as_of,
            http_status=http_status,
            final_url=final_url,
            redirect_count=redirect_value,
            content_type=content_type,
            title=title,
            headings=heading_rows,
            asset_count=asset_count,
            snapshot_checksum=snapshot_checksum,
            state="current",
            supersedes_capture_reference=previous.capture_reference if previous is not None else None,
            recorded_at=now_text,
        )
        self._add_event(
            candidate, "CAPTURE_RECORDED", captured_text, case_reference, reference
        )
        if previous is not None:
            prior = candidate.captures[previous.capture_reference]
            prior.state = "voided"
            prior.voided_at = now_text
            prior.void_reason_code = "RETAKEN"
            prior.retaken_by_capture_reference = reference
            for extraction in candidate.extractions.values():
                if extraction.capture_reference == prior.capture_reference and extraction.state == "current":
                    extraction.state = "voided"
                    extraction.voided_at = now_text
                    extraction.void_reason_code = "RETAKEN"
                    self._add_event(
                        candidate,
                        "EXTRACTION_VOIDED",
                        now_text,
                        extraction.case_reference,
                        extraction.extraction_reference,
                        "RETAKEN",
                    )
            self._add_event(
                candidate,
                "CAPTURE_RETAKEN",
                now_text,
                case_reference,
                previous.capture_reference,
                "RETAKEN",
            )
        self.config = RenderCheckState(**candidate.model_dump())
        return {"capture": self._capture_dict(self.config.captures[reference])}

    @tool
    def void_render_capture(
        self, capture_reference: str, void_reason_code: str
    ) -> dict:
        """Retire a capture so a corrected one can be taken, keeping it readable for audit.

        The capture's observed facts stay unchanged, and any current extraction citing it is
        voided as RETAKEN in the same step. Voiding an already-voided capture changes nothing
        and returns it unchanged.

        Args:
            capture_reference: Capture to retire, from list_captures, read_case or a prior capture.
            void_reason_code: One of RETAKEN, WRONG_CASE, WRONG_PAGE_PATH,
                WRONG_DOMAIN_CHECK_INSTANT, WRONG_CAPTURE_INSTANT, BAD_SNAPSHOT_CHECKSUM.

        Returns:
            The retired capture under `capture` with its state, void instant, reason code and
            `extraction_references`; take a fresh capture for the same path to correct it.
        """
        problem = self._str_arg(capture_reference, "capture_reference") or self._str_arg(
            void_reason_code, "void_reason_code"
        )
        if problem:
            return problem
        if void_reason_code not in CAPTURE_VOID_REASON_CODES:
            return self._err(
                "INVALID_VOID_REASON",
                f"void_reason_code is not in the capture void-reason catalogue {CAPTURE_VOID_REASON_CODES}.",
                "void_reason_code",
            )
        capture = self.config.captures.get(capture_reference)
        if capture is None:
            return self._err(
                "CAPTURE_NOT_FOUND", "No capture exists for this reference.", "capture_reference"
            )
        if capture.state == "voided":
            item = self._capture_dict(capture)
            item["extraction_references"] = [
                row.extraction_reference for row in self._extractions_citing(capture_reference)
            ]
            return {"capture": item}
        candidate = self.config.model_copy(deep=True)
        now_text = self._now_iso()
        target = candidate.captures[capture_reference]
        target.state = "voided"
        target.voided_at = now_text
        target.void_reason_code = void_reason_code
        self._add_event(
            candidate,
            "CAPTURE_VOIDED",
            now_text,
            target.case_reference,
            capture_reference,
            void_reason_code,
        )
        for extraction in sorted(
            candidate.extractions.values(), key=lambda row: row.extraction_reference
        ):
            if extraction.capture_reference != capture_reference or extraction.state != "current":
                continue
            extraction.state = "voided"
            extraction.voided_at = now_text
            extraction.void_reason_code = "RETAKEN"
            self._add_event(
                candidate,
                "EXTRACTION_VOIDED",
                now_text,
                extraction.case_reference,
                extraction.extraction_reference,
                "RETAKEN",
            )
        self.config = RenderCheckState(**candidate.model_dump())
        item = self._capture_dict(self.config.captures[capture_reference])
        item["extraction_references"] = [
            row.extraction_reference for row in self._extractions_citing(capture_reference)
        ]
        return {"capture": item}

    @tool
    def get_capture(self, capture_reference: str) -> dict:
        """Return one capture in full, including its state and bound extractions.

        Args:
            capture_reference: Capture to read, e.g. RC-0001.

        Returns:
            The capture under `capture` with every observed fact, its gate instant, state, void
            details and `extraction_references` (current or voided) citing it.
        """
        problem = self._str_arg(capture_reference, "capture_reference")
        if problem:
            return problem
        capture = self.config.captures.get(capture_reference)
        if capture is None:
            return self._err(
                "CAPTURE_NOT_FOUND", "No capture exists for this reference.", "capture_reference"
            )
        item = self._capture_dict(capture)
        item["extraction_references"] = [
            row.extraction_reference for row in self._extractions_citing(capture_reference)
        ]
        return {"capture": item}

    @tool
    def list_captures(
        self,
        case_reference: Optional[str] = None,
        page_path: Optional[str] = None,
        state: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List captures, keeping retired ones discoverable after a retake.

        Args:
            case_reference: Optional case filter.
            page_path: Optional exact page-path filter, e.g. /hillside.
            state: Optional state filter: current or voided.
            limit: Maximum rows to return; default 20, range 1-100.
            offset: Rows to skip for pagination; default 0.

        Returns:
            `items` ordered by capture instant ascending with state and void reason, plus
            `total`, `limit` and `offset`; raise the offset with the same filters to page on.
        """
        for value, field in ((case_reference, "case_reference"), (page_path, "page_path"), (state, "state")):
            if value is not None:
                problem = self._str_arg(value, field)
                if problem:
                    return problem
        if state is not None and state not in CAPTURE_STATES:
            return self._err(
                "INVALID_STATE", f"state must be one of {CAPTURE_STATES}.", "state"
            )
        limit_value = 20 if limit is None else limit
        offset_value = 0 if offset is None else offset
        problem = self._int_arg(limit_value, "limit", 1, 100) or self._int_arg(offset_value, "offset", 0)
        if problem:
            return problem
        rows = sorted(
            self.config.captures.values(),
            key=lambda row: (self._parse_instant(row.captured_at), row.capture_reference),
        )
        if case_reference is not None:
            rows = [row for row in rows if row.case_reference == case_reference]
        if page_path is not None:
            rows = [row for row in rows if row.page_path == page_path]
        if state is not None:
            rows = [row for row in rows if row.state == state]
        total = len(rows)
        items = []
        for capture in rows[offset_value : offset_value + limit_value]:
            items.append(
                {
                    "capture_reference": capture.capture_reference,
                    "case_reference": capture.case_reference,
                    "hostname": capture.hostname,
                    "page_path": capture.page_path,
                    "captured_at": capture.captured_at,
                    "follows_checked_as_of": capture.follows_checked_as_of,
                    "http_status": capture.http_status,
                    "title": capture.title,
                    "snapshot_checksum": capture.snapshot_checksum,
                    "state": capture.state,
                    "void_reason_code": capture.void_reason_code,
                    "retaken_by_capture_reference": capture.retaken_by_capture_reference,
                }
            )
        return {"items": items, "total": total, "limit": limit_value, "offset": offset_value}

    @tool
    def extract_public_record(
        self,
        case_reference: str,
        capture_reference: str,
        record_type: str,
        fields: Dict[str, Union[str, List[Dict[str, str]]]],
    ) -> dict:
        """Record one client-named public record read off a current capture, values verbatim.

        The extraction binds to that capture's snapshot checksum. Rendered values are never
        normalized or edited in place: a mis-keyed or absent value is corrected by voiding the
        extraction and re-extracting the same current capture. Only one current extraction per
        record type per case may exist.

        Args:
            case_reference: Case the record is extracted for.
            capture_reference: Current capture the record was read from, e.g. RC-0002.
            record_type: Record type code from get_reference_data; currently only STORE_VISIT.
            fields: Verbatim rendered values keyed by the type's required keys: name,
                street_address, address_locality, address_region, postal_code, address_country
                (strings) and hours (array of {day_of_week, opens, closes} in rendered order, or
                one verbatim hours string).

        Returns:
            The extraction under `extraction` with its reference, bound `capture_checksum`,
            verbatim `fields` and standing; cite it downstream as the public-record evidence.
        """
        for value, field in (
            (case_reference, "case_reference"),
            (capture_reference, "capture_reference"),
            (record_type, "record_type"),
        ):
            problem = self._str_arg(value, field)
            if problem:
                return problem
        case = self.config.cases.get(case_reference)
        if case is None:
            return self._err(
                "CASE_NOT_FOUND", "No case handover is filed for this case reference.", "case_reference"
            )
        spec = RECORD_TYPES.get(record_type)
        if spec is None:
            return self._err(
                "UNKNOWN_RECORD_TYPE",
                f"record_type must be one of {sorted(RECORD_TYPES.keys())}.",
                "record_type",
            )
        capture = self.config.captures.get(capture_reference)
        if capture is None:
            return self._err(
                "CAPTURE_NOT_FOUND", "No capture exists for this reference.", "capture_reference"
            )
        if capture.case_reference != case_reference:
            return self._err(
                "CAPTURE_CASE_MISMATCH",
                f"Capture {capture_reference} belongs to case {capture.case_reference}.",
                "capture_reference",
            )
        if capture.state != "current":
            return self._err(
                "CAPTURE_NOT_CURRENT",
                f"Capture {capture_reference} is {capture.state} "
                f"({capture.void_reason_code or 'no reason'}); extract only from a current capture.",
                "capture_reference",
            )
        if not isinstance(fields, dict):
            return self._err("INVALID_ARGUMENT", "fields must be an object.", "fields")
        required = spec["required_field_keys"]
        unknown = sorted(key for key in fields.keys() if key not in required)
        if unknown:
            return self._err(
                "INVALID_FIELD_KEY",
                f"fields contains keys outside the {record_type} catalogue: {unknown}; allowed keys "
                f"are {required}.",
                "fields",
            )
        missing = []
        for key in required:
            if key not in fields:
                missing.append(key)
                continue
            value = fields[key]
            if isinstance(value, str):
                if value == "":
                    missing.append(key)
            elif isinstance(value, list):
                if not value:
                    missing.append(key)
            else:
                missing.append(key)
        if missing:
            return self._err(
                "RECORD_NOT_ON_CAPTURE",
                f"A required field for {record_type} is absent from the supplied values: {missing}; "
                "the record is not present on this capture.",
                "fields",
            )
        hours = fields["hours"]
        if isinstance(hours, list):
            rows: List[HoursRow] = []
            for index, item in enumerate(hours):
                if not isinstance(item, dict):
                    return self._err(
                        "RECORD_NOT_ON_CAPTURE",
                        f"fields.hours[{index}] must be an object with day_of_week, opens and closes.",
                        "fields",
                    )
                extra = sorted(key for key in item.keys() if key not in HOURS_ROW_KEYS)
                if extra:
                    return self._err(
                        "INVALID_FIELD_KEY",
                        f"fields.hours[{index}] has keys outside the catalogue: {extra}.",
                        "fields",
                    )
                bad = [
                    key
                    for key in HOURS_ROW_KEYS
                    if not isinstance(item.get(key), str) or item.get(key, "") == ""
                ]
                if bad:
                    return self._err(
                        "RECORD_NOT_ON_CAPTURE",
                        f"fields.hours[{index}] is missing rendered values for {bad}; the record is "
                        "not present on this capture.",
                        "fields",
                    )
                rows.append(
                    HoursRow(
                        day_of_week=item["day_of_week"], opens=item["opens"], closes=item["closes"]
                    )
                )
            hours_value: Union[str, List[HoursRow]] = rows
        else:
            hours_value = hours
        for existing in self.config.extractions.values():
            if (
                existing.case_reference == case_reference
                and existing.record_type == record_type
                and existing.state == "current"
            ):
                return self._err(
                    "RECORD_ALREADY_CURRENT",
                    f"Case {case_reference} already holds current extraction "
                    f"{existing.extraction_reference} for {record_type}; void it with "
                    "void_public_record_extraction before re-extracting.",
                    "record_type",
                )
        record_fields = StoreVisitFields(
            name=fields["name"],
            street_address=fields["street_address"],
            address_locality=fields["address_locality"],
            address_region=fields["address_region"],
            postal_code=fields["postal_code"],
            address_country=fields["address_country"],
            hours=hours_value,
        )
        candidate = self.config.model_copy(deep=True)
        sequence, reference = self._peek_id(
            candidate, "PR-", "extraction_seq", 4, candidate.extractions
        )
        candidate.extraction_seq = sequence
        superseded = None
        for row in sorted(candidate.extractions.values(), key=lambda row: row.extraction_reference):
            if (
                row.case_reference == case_reference
                and row.record_type == record_type
                and row.state == "voided"
                and row.superseded_by_extraction_reference is None
            ):
                superseded = row
        if superseded is not None:
            superseded.superseded_by_extraction_reference = reference
        candidate.extractions[reference] = PublicRecordExtraction(
            extraction_reference=reference,
            case_reference=case_reference,
            capture_reference=capture_reference,
            capture_checksum=capture.snapshot_checksum,
            record_type=record_type,
            record_label=spec["record_label"],
            fields=record_fields,
            extracted_at=self._now_iso(),
            state="current",
        )
        self._add_event(
            candidate,
            "EXTRACTION_RECORDED",
            self._now_iso(),
            case_reference,
            reference,
        )
        self.config = RenderCheckState(**candidate.model_dump())
        return {"extraction": self._extraction_dict(self.config.extractions[reference])}

    @tool
    def void_public_record_extraction(
        self, extraction_reference: str, void_reason_code: str
    ) -> dict:
        """Retire a mis-keyed extraction so the same current capture can be re-extracted.

        Rendered values are never edited in place. Voiding an already-voided extraction changes
        nothing and returns it unchanged. RETAKEN is normally applied automatically when the cited
        capture is retaken or voided; use it here only to retire an extraction whose snapshot is
        being replaced.

        Args:
            extraction_reference: Extraction to retire, e.g. PR-0001.
            void_reason_code: One of MISKEYED_RECORD_FIELD, RECORD_NOT_ON_CAPTURE, RETAKEN.

        Returns:
            The retired extraction under `extraction` with its state, void instant, reason code
            and verbatim fields; re-extract the cited current capture to correct it.
        """
        problem = self._str_arg(extraction_reference, "extraction_reference") or self._str_arg(
            void_reason_code, "void_reason_code"
        )
        if problem:
            return problem
        if void_reason_code not in EXTRACTION_VOID_REASON_CODES:
            return self._err(
                "INVALID_VOID_REASON",
                f"void_reason_code is not in the extraction void-reason catalogue "
                f"{EXTRACTION_VOID_REASON_CODES}.",
                "void_reason_code",
            )
        extraction = self.config.extractions.get(extraction_reference)
        if extraction is None:
            return self._err(
                "EXTRACTION_NOT_FOUND",
                "No public record extraction exists for this reference.",
                "extraction_reference",
            )
        if extraction.state == "voided":
            return {"extraction": self._extraction_dict(extraction)}
        candidate = self.config.model_copy(deep=True)
        now_text = self._now_iso()
        target = candidate.extractions[extraction_reference]
        target.state = "voided"
        target.voided_at = now_text
        target.void_reason_code = void_reason_code
        self._add_event(
            candidate,
            "EXTRACTION_VOIDED",
            now_text,
            target.case_reference,
            extraction_reference,
            void_reason_code,
        )
        self.config = RenderCheckState(**candidate.model_dump())
        return {"extraction": self._extraction_dict(self.config.extractions[extraction_reference])}

    @tool
    def get_public_record_extraction(self, extraction_reference: str) -> dict:
        """Return one extraction with its verbatim values, checksum binding and standing.

        Args:
            extraction_reference: Extraction to read, e.g. PR-0002.

        Returns:
            The extraction under `extraction` with its verbatim `fields`, `capture_checksum`,
            state and void details, plus `capture` naming the snapshot's hostname, page path,
            capture instant and current state.
        """
        problem = self._str_arg(extraction_reference, "extraction_reference")
        if problem:
            return problem
        extraction = self.config.extractions.get(extraction_reference)
        if extraction is None:
            return self._err(
                "EXTRACTION_NOT_FOUND",
                "No public record extraction exists for this reference.",
                "extraction_reference",
            )
        item = self._extraction_dict(extraction)
        capture = self.config.captures.get(extraction.capture_reference)
        if capture is None:
            item["capture"] = None
        else:
            item["capture"] = {
                "hostname": capture.hostname,
                "page_path": capture.page_path,
                "captured_at": capture.captured_at,
                "state": capture.state,
            }
        return {"extraction": item}

    @tool
    def compare_snapshots(self, first_capture_reference: str, second_capture_reference: str) -> dict:
        """Compare two captures of the same page by snapshot checksum.

        A SHA-256 snapshot checksum is only comparable within the same hostname and page path,
        so a cross-page or cross-host pair is refused rather than reported as a mismatch. The
        result reports observed values only and asserts no verdict about which host served.

        Args:
            first_capture_reference: First capture to compare, e.g. RC-0001.
            second_capture_reference: Second capture of the same hostname and page path.

        Returns:
            `comparison` with `checksums_equal`, the shared hostname and page path, and each
            capture's reference, instant, checksum, title and state; voided captures may be compared.
        """
        problem = self._str_arg(first_capture_reference, "first_capture_reference") or self._str_arg(
            second_capture_reference, "second_capture_reference"
        )
        if problem:
            return problem
        first = self.config.captures.get(first_capture_reference)
        if first is None:
            return self._err(
                "CAPTURE_NOT_FOUND",
                "No capture exists for the first reference.",
                "first_capture_reference",
            )
        second = self.config.captures.get(second_capture_reference)
        if second is None:
            return self._err(
                "CAPTURE_NOT_FOUND",
                "No capture exists for the second reference.",
                "second_capture_reference",
            )
        if first.hostname != second.hostname or first.page_path != second.page_path:
            return self._err(
                "INCOMPARABLE_SNAPSHOTS",
                f"The two captures are of different pages ({first.hostname}{first.page_path} and "
                f"{second.hostname}{second.page_path}); a snapshot checksum is only comparable "
                "within the same hostname and page path.",
                "second_capture_reference",
            )
        return {
            "comparison": {
                "hostname": first.hostname,
                "page_path": first.page_path,
                "checksums_equal": first.snapshot_checksum == second.snapshot_checksum,
                "first": {
                    "capture_reference": first.capture_reference,
                    "captured_at": first.captured_at,
                    "snapshot_checksum": first.snapshot_checksum,
                    "title": first.title,
                    "state": first.state,
                },
                "second": {
                    "capture_reference": second.capture_reference,
                    "captured_at": second.captured_at,
                    "snapshot_checksum": second.snapshot_checksum,
                    "title": second.title,
                    "state": second.state,
                },
            }
        }

    @tool
    def list_desk_events(
        self,
        case_reference: Optional[str] = None,
        subject_reference: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the append-only desk audit trail, including retired captures and extractions.

        Args:
            case_reference: Optional case filter.
            subject_reference: Optional filter on the capture or extraction the event concerns.
            limit: Maximum rows to return; default 50, range 1-200.
            offset: Rows to skip for pagination; default 0.

        Returns:
            `items` ordered by event instant ascending, each naming the event type, instant, case,
            subject and any void or retake reason, plus `total`, `limit` and `offset`.
        """
        for value, field in (
            (case_reference, "case_reference"),
            (subject_reference, "subject_reference"),
        ):
            if value is not None:
                problem = self._str_arg(value, field)
                if problem:
                    return problem
        limit_value = 50 if limit is None else limit
        offset_value = 0 if offset is None else offset
        problem = self._int_arg(limit_value, "limit", 1, 200) or self._int_arg(offset_value, "offset", 0)
        if problem:
            return problem
        rows = sorted(
            self.config.events.values(),
            key=lambda row: (self._parse_instant(row.occurred_at), row.event_reference),
        )
        if case_reference is not None:
            rows = [row for row in rows if row.case_reference == case_reference]
        if subject_reference is not None:
            rows = [row for row in rows if row.subject_reference == subject_reference]
        total = len(rows)
        items = [
            {
                "event_reference": row.event_reference,
                "event_type": row.event_type,
                "occurred_at": row.occurred_at,
                "case_reference": row.case_reference,
                "subject_reference": row.subject_reference,
                "reason_code": row.reason_code,
            }
            for row in rows[offset_value : offset_value + limit_value]
        ]
        return {"items": items, "total": total, "limit": limit_value, "offset": offset_value}


TOOL_CLASS = RenderCheck
