"""CorpusQuotes: the citation editor's receipt-validation and packet-issuance desk.

Harborline Municipal Records Office.  The member owns draft/packet CP-2026-0142,
validates operator-carried CorpusPages exact-slice receipts and never stores
archive lines, an index or an edition catalogue of its own.
"""

from __future__ import annotations

import datetime
import hashlib
import re
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CURRENT_TIME_DEFAULT = "2026-07-20T14:00:00+00:00"
FIXED_EVALUATION_DATE = "2026-07-20"
FIXED_REQUEST_ID = "RQ-2026-0142"
PACKET_ID = "CP-2026-0142"
PAGE_SIZE = 120
DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")

VerificationStatus = Literal["unreviewed", "verified", "rejected_stale_edition", "stale"]
PacketStatus = Literal["draft", "issued", "rejected"]
CoverageStatus = Literal["complete", "partial", "gap"]
TopicCode = Literal["RELOC-EMERG", "RELOC-TEMP", "RELOC-APPEAL"]
RejectReason = Literal["REQUEST_WITHDRAWN", "SOURCE_UNAVAILABLE", "DRAFT_SUPERSEDED"]
SubmissionKind = Literal["validation", "readback"]
FindingCode = Literal[
    "DIGEST_MISMATCH",
    "LINE_COUNT_MISMATCH",
    "PAGE_BOUNDS_MISMATCH",
    "EDITION_EXPIRED",
    "EDITION_NOT_YET_EFFECTIVE",
    "REVISION_MISMATCH",
    "QUOTE_BOUNDS_MISMATCH",
    "DUPLICATE_RECEIPT",
    "READBACK_DIGEST_MISMATCH",
    "READBACK_REVISION_MISMATCH",
    "READBACK_BOUNDS_MISMATCH",
]
HistoryEvent = Literal[
    "draft_opened",
    "draft_refreshed",
    "draft_reopened",
    "receipt_submitted",
    "readback_submitted",
    "packet_issued",
    "packet_abandoned",
]


class RequestIntake(BaseModel):
    """Fixed case anchor for request RQ-2026-0142; never edited by a tool."""

    request_id: str = Field(description="Request identifier RQ-2026-0142.")
    requester_name: str = Field(description="Requester, Dana Ruiz.")
    owner_office: str = Field(description="Owning office, Housing Stability Office.")
    received_date: str = Field(description="ISO 8601 date 2026-07-20.")
    due_date: str = Field(description="ISO 8601 date the packet is due, 2026-07-24.")
    evaluation_date: str = Field(description="Immutable ISO 8601 date anchor, 2026-07-20.")
    request_type: Literal["CITATION"] = Field(description="Request type enum, CITATION.")


class HistoryEntry(BaseModel):
    """One lifecycle entry on a citation packet."""

    event: HistoryEvent = Field(description="Lifecycle event name.")
    at: str = Field(description="UTC timestamp of the event.")
    draft_version: int = Field(description="Draft version live at the event.")
    reason: Optional[str] = Field(default=None, description="Reason code when relevant.")


class ReadbackRecord(BaseModel):
    """The accepted independent readback comparison."""

    receipt_ref: str = Field(description="Archive reference of the readback receipt.")
    digest: str = Field(description="Digest recomputed by this member over the readback text.")
    read_at: str = Field(description="read_at carried by the readback receipt.")
    compared_at: str = Field(description="UTC timestamp of the comparison.")
    digest_match: bool = Field(description="Readback digest equals the validated digest.")
    revision_match: bool = Field(description="Readback revision equals the drafted revision.")
    bounds_match: bool = Field(description="Readback coordinates equal the drafted coordinates.")


class VerificationFinding(BaseModel):
    """One named check result inside a receipt submission."""

    code: FindingCode = Field(description="Named check code.")
    outcome: Literal["passed", "failed"] = Field(description="Whether the check passed.")
    message: str = Field(description="Short human explanation.")
    observed: Optional[str] = Field(default=None, description="Observed value, null when passed.")
    expected: Optional[str] = Field(default=None, description="Required value, null when passed.")


class ReceiptSubmission(BaseModel):
    """Metadata-only audit row for one submitted archive receipt (no archive text)."""

    submission_id: str = Field(description="Server-assigned identifier RSUB-0001 upward.")
    packet_id: str = Field(description="Packet the submission belongs to.")
    draft_version: int = Field(description="Draft version live at submission time.")
    kind: SubmissionKind = Field(description="validation or readback.")
    receipt_ref: str = Field(description="Archive receipt reference carried by the operator.")
    corpus_id: str = Field(description="Corpus reported by the receipt.")
    edition_id: str = Field(description="Edition reported by the receipt.")
    revision_id: str = Field(description="Revision reported by the receipt.")
    document_id: str = Field(description="Document reported by the receipt.")
    line_start: int = Field(description="1-based inclusive first line reported.")
    line_end: int = Field(description="1-based inclusive last line reported.")
    page_start: int = Field(description="1-based inclusive first page reported.")
    page_end: int = Field(description="1-based inclusive last page reported.")
    effective_from: str = Field(description="Effective-from date reported by the receipt.")
    effective_to: Optional[str] = Field(default=None, description="Effective-to date or null.")
    digest: str = Field(description="Digest exactly as submitted; never trusted.")
    recomputed_digest: str = Field(description="Digest recomputed by this member.")
    digest_match: bool = Field(description="Recomputed digest equals the submitted digest.")
    observed_line_count: int = Field(description="Lines actually present in the submitted text.")
    read_at: str = Field(description="read_at timestamp carried by the receipt.")
    submitted_at: str = Field(description="UTC timestamp of the submission.")
    duplicate_of: Optional[str] = Field(default=None, description="Earlier identical submission id.")
    outcome: VerificationStatus = Field(description="Verification status this submission produced.")
    superseded_by_draft_version: Optional[int] = Field(
        default=None, description="Draft version that superseded this submission."
    )
    findings: List[VerificationFinding] = Field(
        default_factory=list, description="Ordered findings for this submission."
    )


class CitationPacket(BaseModel):
    """Case record CP-2026-0142: routing coordinates, verification and frozen citation."""

    packet_id: str = Field(description="Case packet identifier CP-2026-0142.")
    request_id: str = Field(description="Request answered, RQ-2026-0142.")
    query_id: str = Field(description="Saved query carried from the discovery payload.")
    corpus_id: str = Field(description="Corpus carried from the payload, TRH.")
    document_id: str = Field(description="Document carried from the payload, TRH-HANDBOOK.")
    edition_id: str = Field(description="Edition pinned by the draft.")
    revision_id: str = Field(description="Revision pinned by the draft.")
    line_start: int = Field(ge=1, description="1-based inclusive first source line.")
    line_end: int = Field(ge=1, description="1-based inclusive last source line.")
    page_start: int = Field(ge=1, description="1-based inclusive first page.")
    page_end: int = Field(ge=1, description="1-based inclusive last page.")
    line_count: int = Field(ge=1, description="line_end - line_start + 1.")
    topic_code: TopicCode = Field(description="Topic code of the drafted passage.")
    decision_owner: str = Field(default="Citation Editor", description="Accountable role.")
    coverage_at_open: CoverageStatus = Field(description="Coverage carried at open; routing only.")
    draft_version: int = Field(default=1, description="Increments on every refresh or reopen.")
    verification_status: VerificationStatus = Field(default="unreviewed", description="Receipt state.")
    packet_status: PacketStatus = Field(default="draft", description="Packet lifecycle state.")
    effective_from: Optional[str] = Field(default=None, description="Effective-from of validated receipt.")
    effective_to: Optional[str] = Field(default=None, description="Effective-to of validated receipt.")
    digest: Optional[str] = Field(default=None, description="Recomputed digest of validated receipt.")
    receipt_ref: Optional[str] = Field(default=None, description="Validated archive receipt reference.")
    receipt_read_at: Optional[str] = Field(default=None, description="read_at of validated receipt.")
    readback: Optional[ReadbackRecord] = Field(default=None, description="Accepted readback comparison.")
    issued_at: Optional[str] = Field(default=None, description="UTC issuance timestamp.")
    rejected_reason: Optional[RejectReason] = Field(default=None, description="Abandonment reason code.")
    rejected_at: Optional[str] = Field(default=None, description="UTC abandonment timestamp.")
    created_at: str = Field(description="UTC timestamp of the first draft open.")
    updated_at: str = Field(description="UTC timestamp of the last state change.")
    history: List[HistoryEntry] = Field(default_factory=list, description="Ordered lifecycle entries.")


class MainModel(BaseModel):
    """Complete state of the citation desk."""

    current_time: str = Field(
        default=CURRENT_TIME_DEFAULT, description="Environment clock, ISO 8601 UTC."
    )
    request: RequestIntake = Field(
        default_factory=lambda: RequestIntake(
            request_id=FIXED_REQUEST_ID,
            requester_name="Dana Ruiz",
            owner_office="Housing Stability Office",
            received_date="2026-07-20",
            due_date="2026-07-24",
            evaluation_date=FIXED_EVALUATION_DATE,
            request_type="CITATION",
        ),
        description="Fixed request intake row.",
    )
    packets: Dict[str, CitationPacket] = Field(
        default_factory=dict, description="Citation packets keyed by packet_id."
    )
    submissions: Dict[str, ReceiptSubmission] = Field(
        default_factory=dict, description="Receipt submissions keyed by submission_id."
    )


AUTHORING_POLICY = {
    "seed": ["/request/requester_name", "/request/owner_office", "/request/received_date", "/request/due_date", "/request/request_type"],
    "advance": [],
    "protected": [
        "/request/request_id",
        "/request/evaluation_date",
        "/packets",
        "/submissions",
    ],
    "collections": {},
}


# --------------------------------------------------------------------------- helpers


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _err(code: str, message: str, fields: Optional[List[str]] = None) -> dict:
    return {"error": {"code": code, "message": message, "fields": list(fields or [])}}


def _parse_date_strict(value: object) -> Optional[datetime.date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_utc_ts(value: object) -> Optional[datetime.datetime]:
    if not isinstance(value, str) or not value.endswith("Z"):
        return None
    body = value[:-1]
    if "T" not in body:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return None
    if parsed.utcoffset() != datetime.timedelta(0):
        return None
    return parsed


def _parse_clock(value: object) -> Optional[datetime.datetime]:
    """Parse the state clock into an aware UTC datetime (None when unparsable)."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc)


def _canonical_text(text: str) -> str:
    normalised = text.replace("\r\n", "\n")
    if normalised.endswith("\n"):
        normalised = normalised[:-1]
    return normalised


def _digest_of(text: str) -> str:
    # Lowercase 64-hex SHA-256 digest of the exact UTF-8 slice text.
    hasher = hashlib.sha256(text.encode("utf-8"))
    return hasher.digest().hex()


def _count_lines(text: str) -> int:
    if text == "":
        return 0
    return text.count("\n") + 1


def _page_of(line: int) -> int:
    return (line - 1) // PAGE_SIZE + 1


def _finding(
    code: str,
    ok: bool,
    pass_message: str,
    fail_message: str,
    observed: Optional[str] = None,
    expected: Optional[str] = None,
) -> VerificationFinding:
    return VerificationFinding(
        code=code,
        outcome="passed" if ok else "failed",
        message=pass_message if ok else fail_message,
        observed=None if ok else observed,
        expected=None if ok else expected,
    )


RECEIPT_STRING_FIELDS = (
    "corpus_id",
    "edition_id",
    "revision_id",
    "document_id",
    "effective_from",
    "text",
    "digest",
    "read_at",
    "receipt_ref",
)
RECEIPT_INT_FIELDS = ("line_start", "line_end", "page_start", "page_end")
RECEIPT_REQUIRED_FIELDS = (
    "corpus_id",
    "edition_id",
    "revision_id",
    "document_id",
    "line_start",
    "line_end",
    "page_start",
    "page_end",
    "effective_from",
    "effective_to",
    "text",
    "digest",
    "read_at",
    "receipt_ref",
)


def _validate_receipt(receipt: object) -> "tuple[Optional[dict], Optional[dict]]":
    """Structural validation of a complete archive receipt; no state is touched."""
    if not isinstance(receipt, dict):
        return None, _err(
            "FIELD_TYPE_INVALID",
            "receipt must be a JSON object carrying every archive field",
            ["receipt"],
        )
    missing = ["receipt." + name for name in RECEIPT_REQUIRED_FIELDS if name not in receipt]
    if missing:
        return None, _err(
            "RECEIPT_INCOMPLETE",
            "receipt must include every archive field; a status, a digest or an excerpt summary is not a receipt",
            missing,
        )
    type_errors: List[str] = []
    for name in RECEIPT_STRING_FIELDS:
        if not isinstance(receipt[name], str):
            type_errors.append("receipt." + name)
    for name in RECEIPT_INT_FIELDS:
        if not _is_int(receipt[name]):
            type_errors.append("receipt." + name)
    if receipt["effective_to"] is not None and not isinstance(receipt["effective_to"], str):
        type_errors.append("receipt.effective_to")
    if type_errors:
        return None, _err(
            "FIELD_TYPE_INVALID",
            "receipt fields must carry the declared JSON types: strings for identifiers, dates and text, integers for line and page bounds",
            type_errors,
        )

    format_errors: List[str] = []
    effective_from = _parse_date_strict(receipt["effective_from"])
    if effective_from is None:
        format_errors.append("receipt.effective_from")
    effective_to_date: Optional[datetime.date] = None
    if receipt["effective_to"] is not None:
        effective_to_date = _parse_date_strict(receipt["effective_to"])
        if effective_to_date is None:
            format_errors.append("receipt.effective_to")
    canonical = _canonical_text(receipt["text"])
    if canonical == "" or receipt["text"].endswith("\n"):
        format_errors.append("receipt.text")
    read_at_dt = _parse_utc_ts(receipt["read_at"])
    if read_at_dt is None:
        format_errors.append("receipt.read_at")
    if format_errors:
        return None, _err(
            "FIELD_FORMAT_INVALID",
            "effective dates must be ISO 8601 YYYY-MM-DD dates, read_at a UTC timestamp ending in Z, and text an exact non-empty slice with single line-feeds and no trailing line-feed",
            format_errors,
        )
    if not DIGEST_RE.match(receipt["digest"]):
        return None, _err(
            "DIGEST_FORMAT_INVALID",
            "digest must be 64 lowercase hexadecimal characters",
            ["receipt.digest"],
        )

    return (
        {
            "corpus_id": receipt["corpus_id"],
            "edition_id": receipt["edition_id"],
            "revision_id": receipt["revision_id"],
            "document_id": receipt["document_id"],
            "line_start": receipt["line_start"],
            "line_end": receipt["line_end"],
            "page_start": receipt["page_start"],
            "page_end": receipt["page_end"],
            "effective_from": receipt["effective_from"],
            "effective_to": receipt["effective_to"],
            "effective_from_date": effective_from,
            "effective_to_date": effective_to_date,
            "digest": receipt["digest"],
            "receipt_ref": receipt["receipt_ref"],
            "read_at": receipt["read_at"],
            "read_at_dt": read_at_dt,
            "observed_line_count": _count_lines(canonical),
            "recomputed_digest": _digest_of(canonical),
        },
        None,
    )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring (path policy is host-owned)."""
    before = before or {}
    after = after or {}
    req_before = before.get("request") or {}
    req_after = after.get("request") or {}
    for field in (
        "request_id",
        "requester_name",
        "owner_office",
        "received_date",
        "due_date",
        "evaluation_date",
        "request_type",
    ):
        if field in req_before and req_after.get(field) != req_before.get(field):
            raise ValueError(
                "request.{0} is fixed case-anchor data: was {1!r}, would become {2!r}; "
                "accept {1!r}".format(field, req_before.get(field), req_after.get(field))
            )
    for table in ("packets", "submissions"):
        rows_before = before.get(table) or {}
        rows_after = after.get(table) or {}
        for key, row in rows_before.items():
            if key not in rows_after:
                raise ValueError(
                    "{0}[{1}] is a tool-written record and may not be removed by {2} authoring".format(
                        table, key, mode
                    )
                )
            if rows_after[key] != row:
                raise ValueError(
                    "{0}[{1}] is a tool-written record and may not be edited by {2} authoring; "
                    "keep {3!r}".format(table, key, mode, row)
                )
        for key in rows_after:
            if key not in rows_before:
                raise ValueError(
                    "{0}[{1}] must be created through the public tools, not {2} authoring".format(
                        table, key, mode
                    )
                )


# --------------------------------------------------------------------------- environment


class CorpusQuotes:
    """Citation editor desk for request RQ-2026-0142."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---- private helpers -------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _packet_or_error(self, packet_id: object) -> "tuple[Optional[CitationPacket], Optional[dict]]":
        if not isinstance(packet_id, str):
            return None, _err("FIELD_TYPE_INVALID", "packet_id must be a string", ["packet_id"])
        packet = self.config.packets.get(packet_id)
        if packet is None:
            return None, _err(
                "PACKET_NOT_FOUND",
                "no citation packet exists for this packet_id; open the draft first",
                ["packet_id"],
            )
        return packet, None

    def _packet_view(self, packet: CitationPacket) -> dict:
        request = self.config.request
        return {
            "packet": {
                "packet_id": packet.packet_id,
                "request_id": packet.request_id,
                "requester_name": request.requester_name,
                "owner_office": request.owner_office,
                "due_date": request.due_date,
                "evaluation_date": request.evaluation_date,
                "query_id": packet.query_id,
                "draft_version": packet.draft_version,
                "decision_owner": packet.decision_owner,
                "coverage_at_open": packet.coverage_at_open,
                "citation": {
                    "corpus_id": packet.corpus_id,
                    "document_id": packet.document_id,
                    "edition_id": packet.edition_id,
                    "revision_id": packet.revision_id,
                    "line_start": packet.line_start,
                    "line_end": packet.line_end,
                    "page_start": packet.page_start,
                    "page_end": packet.page_end,
                    "line_count": packet.line_count,
                    "topic_code": packet.topic_code,
                },
                "verification_status": packet.verification_status,
                "packet_status": packet.packet_status,
                "effective_from": packet.effective_from,
                "effective_to": packet.effective_to,
                "digest": packet.digest,
                "receipt_ref": packet.receipt_ref,
                "receipt_read_at": packet.receipt_read_at,
                "readback": None if packet.readback is None else packet.readback.model_dump(),
                "issued_at": packet.issued_at,
                "rejected_reason": packet.rejected_reason,
                "rejected_at": packet.rejected_at,
                "created_at": packet.created_at,
                "updated_at": packet.updated_at,
                "history": [entry.model_dump() for entry in packet.history],
            }
        }

    def _next_submission_id(self) -> str:
        taken = set(self.config.submissions.keys())
        highest = 0
        for key in taken:
            if key.startswith("RSUB-"):
                suffix = key[5:]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        candidate = highest + 1
        while "RSUB-{:04d}".format(candidate) in taken:
            candidate += 1
        return "RSUB-{:04d}".format(candidate)

    def _submission_rows(self, packet: CitationPacket) -> List[ReceiptSubmission]:
        def sort_key(row: ReceiptSubmission) -> "tuple[int, int, str]":
            suffix = row.submission_id[5:] if row.submission_id.startswith("RSUB-") else ""
            if suffix.isdigit():
                return (0, int(suffix), row.submission_id)
            return (1, 0, row.submission_id)

        rows = [row for row in self.config.submissions.values() if row.packet_id == packet.packet_id]
        return sorted(rows, key=sort_key)

    def _find_duplicate(self, packet: CitationPacket, parsed: dict) -> Optional[str]:
        for row in self._submission_rows(packet):
            if (
                row.kind == "validation"
                and row.draft_version == packet.draft_version
                and row.receipt_ref == parsed["receipt_ref"]
                and row.digest == parsed["digest"]
            ):
                return row.submission_id
        return None

    def _store_submission(
        self,
        packet: CitationPacket,
        kind: str,
        parsed: dict,
        findings: List[VerificationFinding],
        outcome: str,
        duplicate_of: Optional[str],
    ) -> ReceiptSubmission:
        submission_id = self._next_submission_id()
        row = ReceiptSubmission(
            submission_id=submission_id,
            packet_id=packet.packet_id,
            draft_version=packet.draft_version,
            kind=kind,
            receipt_ref=parsed["receipt_ref"],
            corpus_id=parsed["corpus_id"],
            edition_id=parsed["edition_id"],
            revision_id=parsed["revision_id"],
            document_id=parsed["document_id"],
            line_start=parsed["line_start"],
            line_end=parsed["line_end"],
            page_start=parsed["page_start"],
            page_end=parsed["page_end"],
            effective_from=parsed["effective_from"],
            effective_to=parsed["effective_to"],
            digest=parsed["digest"],
            recomputed_digest=parsed["recomputed_digest"],
            digest_match=parsed["recomputed_digest"] == parsed["digest"],
            observed_line_count=parsed["observed_line_count"],
            read_at=parsed["read_at"],
            submitted_at=self._now(),
            duplicate_of=duplicate_of,
            outcome=outcome,
            findings=findings,
        )
        self.config.submissions[submission_id] = row
        return row

    def _append_history(self, packet: CitationPacket, event: str, reason: Optional[str] = None) -> None:
        packet.history.append(
            HistoryEntry(
                event=event,
                at=self._now(),
                draft_version=packet.draft_version,
                reason=reason,
            )
        )

    # --- tools ---

    @tool
    def open_citation_draft(
        self,
        request_id: str,
        query_id: str,
        corpus_id: str,
        document_id: str,
        edition_id: str,
        revision_id: str,
        line_start: int,
        line_end: int,
        page_start: int,
        page_end: int,
        topic_code: Literal["RELOC-EMERG", "RELOC-TEMP", "RELOC-APPEAL"],
        coverage_status: Literal["complete", "partial", "gap"],
        evaluation_date: str,
    ) -> dict:
        """Open or refresh citation case CP-2026-0142 from the librarian's discovery payload.

        The payload is routing evidence only: it can never set verification_status. Coordinates
        are pinned to edition, revision, 1-based inclusive line and page bounds and topic; page
        bounds must match 120-line paging. A refresh or reopen bumps draft_version, resets
        verification to unreviewed and blanks the validated receipt metadata, so an archive
        receipt must be submitted again. Issued packets refuse any refresh.

        Args:
            request_id: Request being answered; must be RQ-2026-0142, the only intake record.
            query_id: Saved query identifier from the payload, e.g. Q-2026-0142-A.
            corpus_id: Corpus key from the payload, e.g. TRH.
            document_id: Document key from the payload, e.g. TRH-HANDBOOK.
            edition_id: Edition to cite, e.g. TRH-2026.1 (current) or TRH-2024.2 (superseded).
            revision_id: Revision of that edition reported by the archive, e.g. r7.
            line_start: 1-based inclusive first source line of the passage.
            line_end: 1-based inclusive last source line, not before line_start.
            page_start: 1-based first page, must equal floor((line_start-1)/120)+1.
            page_end: 1-based last page, must equal floor((line_end-1)/120)+1.
            topic_code: One of RELOC-EMERG, RELOC-TEMP, RELOC-APPEAL.
            coverage_status: Coverage verdict carried from the librarian; only complete opens a draft.
            evaluation_date: ISO 8601 date from the payload; must equal the request's fixed 2026-07-20.

        Returns:
            The packet view with citation coordinates, draft_version, verification_status
            (unreviewed), packet_status (draft) and the lifecycle history. A refusal returns an
            error object naming the offending fields and leaves state unchanged.
        """
        for name, value in (
            ("request_id", request_id),
            ("query_id", query_id),
            ("corpus_id", corpus_id),
            ("document_id", document_id),
            ("edition_id", edition_id),
            ("revision_id", revision_id),
            ("topic_code", topic_code),
            ("coverage_status", coverage_status),
            ("evaluation_date", evaluation_date),
        ):
            if not isinstance(value, str):
                return _err("FIELD_TYPE_INVALID", "{0} must be a string".format(name), [name])
        for name, value in (
            ("line_start", line_start),
            ("line_end", line_end),
            ("page_start", page_start),
            ("page_end", page_end),
        ):
            if not _is_int(value):
                return _err("FIELD_TYPE_INVALID", "{0} must be an integer".format(name), [name])

        if request_id != self.config.request.request_id:
            return _err(
                "UNKNOWN_REQUEST",
                "no request intake record exists for this request_id; the only known request is {0}".format(
                    self.config.request.request_id
                ),
                ["request_id"],
            )
        if evaluation_date != self.config.request.evaluation_date:
            return _err(
                "EVALUATION_DATE_MISMATCH",
                "evaluation_date is fixed by the request intake record and cannot be substituted",
                ["evaluation_date"],
            )
        if coverage_status != "complete":
            return _err(
                "DISCOVERY_COVERAGE_INCOMPLETE",
                "coverage_status must be complete before a citation draft can be opened; finish the missing search page first",
                ["coverage_status"],
            )
        if topic_code not in ("RELOC-EMERG", "RELOC-TEMP", "RELOC-APPEAL"):
            return _err(
                "INVALID_TOPIC_CODE",
                "topic_code must be one of RELOC-EMERG, RELOC-TEMP, RELOC-APPEAL",
                ["topic_code"],
            )
        if line_start < 1 or line_end < 1 or page_start < 1 or page_end < 1 or line_start > line_end or page_start > page_end:
            return _err(
                "INVALID_BOUNDS",
                "line and page bounds are 1-based inclusive and must be ordered: 1 <= line_start <= line_end and 1 <= page_start <= page_end",
                ["line_start", "line_end", "page_start", "page_end"],
            )
        if page_start != _page_of(line_start) or page_end != _page_of(line_end):
            return _err(
                "PAGE_BOUNDS_MISMATCH",
                "page bounds do not match 120-line paging for the given 1-based line bounds",
                ["page_start", "page_end"],
            )

        now = self._now()
        packet = self.config.packets.get(PACKET_ID)
        if packet is None:
            packet = CitationPacket(
                packet_id=PACKET_ID,
                request_id=request_id,
                query_id=query_id,
                corpus_id=corpus_id,
                document_id=document_id,
                edition_id=edition_id,
                revision_id=revision_id,
                line_start=line_start,
                line_end=line_end,
                page_start=page_start,
                page_end=page_end,
                line_count=line_end - line_start + 1,
                topic_code=topic_code,
                decision_owner="Citation Editor",
                coverage_at_open=coverage_status,
                draft_version=1,
                verification_status="unreviewed",
                packet_status="draft",
                created_at=now,
                updated_at=now,
            )
            self._append_history(packet, "draft_opened")
            self.config.packets[PACKET_ID] = packet
            return self._packet_view(packet)

        if packet.packet_status == "issued":
            return _err(
                "PACKET_ALREADY_ISSUED",
                "an issued packet is frozen and cannot be refreshed or reopened",
                ["packet_id"],
            )

        was_rejected = packet.packet_status == "rejected"
        archived_reason = packet.rejected_reason
        packet.query_id = query_id
        packet.corpus_id = corpus_id
        packet.document_id = document_id
        packet.edition_id = edition_id
        packet.revision_id = revision_id
        packet.line_start = line_start
        packet.line_end = line_end
        packet.page_start = page_start
        packet.page_end = page_end
        packet.line_count = line_end - line_start + 1
        packet.topic_code = topic_code
        packet.coverage_at_open = coverage_status
        packet.draft_version += 1
        packet.verification_status = "unreviewed"
        packet.packet_status = "draft"
        packet.effective_from = None
        packet.effective_to = None
        packet.digest = None
        packet.receipt_ref = None
        packet.receipt_read_at = None
        packet.readback = None
        packet.issued_at = None
        packet.rejected_reason = None
        packet.rejected_at = None
        for row in self.config.submissions.values():
            if row.packet_id == packet.packet_id and row.superseded_by_draft_version is None:
                row.superseded_by_draft_version = packet.draft_version
        packet.updated_at = now
        if was_rejected:
            self._append_history(packet, "draft_reopened", archived_reason)
        else:
            self._append_history(packet, "draft_refreshed")
        return self._packet_view(packet)

    @tool
    def get_packet(
        self,
        packet_id: str,
        submission_offset: int = 0,
        submission_limit: int = 10,
    ) -> dict:
        """Read-only inspection of case CP-2026-0142 and its paginated receipt history.

        Returns the packet view plus the stored receipt submissions oldest first, so an operator
        can check the outcome independently of whichever write call was just attempted and can
        still see a preserved draft after a rejection. No archive text is ever returned.

        Args:
            packet_id: Case identifier, CP-2026-0142, as returned by open_citation_draft.
            submission_offset: Zero-based index of the first submission row to return; defaults to 0.
            submission_limit: Maximum submission rows to return, 1-25; defaults to 10.

        Returns:
            The packet view and a submissions page of items, offset, limit, next_offset and
            truncated; an empty items list is normal before any receipt is submitted.
        """
        packet, error = self._packet_or_error(packet_id)
        if error is not None:
            return error
        if not _is_int(submission_offset) or not _is_int(submission_limit):
            return _err(
                "FIELD_TYPE_INVALID",
                "submission_offset and submission_limit must be integers",
                ["submission_offset", "submission_limit"],
            )
        if submission_offset < 0 or submission_limit < 1 or submission_limit > 25:
            return _err(
                "FIELD_TYPE_INVALID",
                "submission_offset must be 0 or greater and submission_limit must be between 1 and 25",
                ["submission_offset", "submission_limit"],
            )
        view = self._packet_view(packet)
        rows = self._submission_rows(packet)
        window = rows[submission_offset : submission_offset + submission_limit]
        truncated = submission_offset + submission_limit < len(rows)
        view["submissions"] = {
            "items": [row.model_dump() for row in window],
            "offset": submission_offset,
            "limit": submission_limit,
            "next_offset": submission_offset + submission_limit if truncated else None,
            "truncated": truncated,
        }
        return view

    @tool
    def recompute_digest(self, text: str, stated_digest: Optional[str] = None) -> dict:
        """Stateless read-only recomputation of the canonical archive digest.

        Canonicalizes the supplied text exactly as the archive defines it: CRLF becomes LF, at
        most one trailing line-feed is removed, consecutive source lines stay separated by a
        single line-feed. Nothing is written and no packet is read, so an operator can confirm or
        refute any digest claim independently of a submit call's outcome.

        Args:
            text: Exact slice text with its line breaks, as returned by an archive exact-slice read.
            stated_digest: Optional lowercase 64-hex digest to compare against the computed one.

        Returns:
            digest (lowercase 64-hex SHA-256), line_count, byte_length, whether a trailing
            line-feed was stripped, the stated_digest and the digest_match flag (both null when
            no stated_digest was supplied).
        """
        if not isinstance(text, str):
            return _err("FIELD_TYPE_INVALID", "text must be a string", ["text"])
        if stated_digest is not None and not isinstance(stated_digest, str):
            return _err("FIELD_TYPE_INVALID", "stated_digest must be a string", ["stated_digest"])
        if stated_digest is not None and not DIGEST_RE.match(stated_digest):
            return _err(
                "DIGEST_FORMAT_INVALID",
                "stated_digest must be 64 lowercase hexadecimal characters",
                ["stated_digest"],
            )
        normalised = text.replace("\r\n", "\n")
        stripped = normalised.endswith("\n")
        canonical = normalised[:-1] if stripped else normalised
        digest = _digest_of(canonical)
        return {
            "digest": digest,
            "line_count": _count_lines(canonical),
            "byte_length": len(canonical.encode("utf-8")),
            "trailing_line_feed_stripped": stripped,
            "stated_digest": stated_digest,
            "digest_match": None if stated_digest is None else digest == stated_digest,
        }

    @tool
    def submit_archive_receipt(
        self,
        packet_id: str,
        receipt: Dict[str, Union[str, int, None]],
    ) -> dict:
        """Submit a complete archive exact-slice receipt for validation against draft CP-2026-0142.

        The receipt must carry every archive field; a status, digest or excerpt summary is not a
        receipt and is refused with no state change. This member recomputes the canonical SHA-256
        over the supplied text itself and never trusts the submitted digest. A well-formed receipt
        is always stored with its findings even when the citation is rejected. EDITION_EXPIRED
        against the request's fixed evaluation date 2026-07-20 gives rejected_stale_edition, which
        outranks stale; revision, bounds, line count, page or digest failures give stale; only a
        receipt whose checks all pass gives verified. Any submission clears the stored readback.

        Args:
            packet_id: Case identifier, CP-2026-0142, as returned by open_citation_draft.
            receipt: Complete archive receipt object with keys corpus_id, edition_id, revision_id,
                document_id, line_start, line_end, page_start, page_end, effective_from,
                effective_to (ISO 8601 date or explicit null), text (exact lines separated by
                single line-feeds, no trailing line-feed), digest (lowercase 64-hex), read_at
                (UTC timestamp ending in Z, not later than the current clock) and receipt_ref,
                exactly as the archive returned them.

        Returns:
            The packet view plus submission_id and the findings list for this submission; each
            finding names the check, whether it passed, and the observed and expected values.
        """
        packet, error = self._packet_or_error(packet_id)
        if error is not None:
            return error
        if packet.packet_status == "issued":
            return _err(
                "PACKET_ALREADY_ISSUED",
                "an issued packet is frozen and cannot accept further receipts",
                ["packet_id"],
            )
        if packet.packet_status == "rejected":
            return _err(
                "PACKET_ABANDONED",
                "this packet was abandoned; reopen it with open_citation_draft before submitting receipts",
                ["packet_id"],
            )
        parsed, error = _validate_receipt(receipt)
        if error is not None:
            return error
        clock = _parse_clock(self._now())
        if clock is not None and parsed["read_at_dt"] > clock:
            return _err(
                "FUTURE_READ_AT",
                "receipt.read_at is later than the current environment clock; an archive read cannot postdate this submission",
                ["receipt.read_at"],
            )

        findings: List[VerificationFinding] = []
        recomputed = parsed["recomputed_digest"]
        digest_ok = recomputed == parsed["digest"]
        findings.append(
            _finding(
                "DIGEST_MISMATCH",
                digest_ok,
                "recomputed digest matches the submitted digest",
                "the slice text does not hash to the submitted digest; obtain a fresh archive receipt",
                parsed["digest"],
                recomputed,
            )
        )

        expected_lines = parsed["line_end"] - parsed["line_start"] + 1
        lines_ok = expected_lines >= 1 and parsed["observed_line_count"] == expected_lines
        findings.append(
            _finding(
                "LINE_COUNT_MISMATCH",
                lines_ok,
                "the receipt text carries one line per requested source line",
                "the number of lines in the receipt text differs from the line bounds it claims",
                str(parsed["observed_line_count"]),
                str(expected_lines),
            )
        )

        if parsed["line_start"] >= 1 and parsed["line_end"] >= parsed["line_start"]:
            expected_page_start = _page_of(parsed["line_start"])
            expected_page_end = _page_of(parsed["line_end"])
            pages_ok = (
                parsed["page_start"] == expected_page_start
                and parsed["page_end"] == expected_page_end
            )
            pages_observed = "{0}-{1}".format(parsed["page_start"], parsed["page_end"])
            pages_expected = "{0}-{1}".format(expected_page_start, expected_page_end)
        else:
            pages_ok = False
            pages_observed = "{0}-{1}".format(parsed["page_start"], parsed["page_end"])
            pages_expected = "pages implied by ordered 1-based line bounds"
        findings.append(
            _finding(
                "PAGE_BOUNDS_MISMATCH",
                pages_ok,
                "page bounds match 120-line paging for the reported line bounds",
                "page bounds do not match 120-line paging for the reported line bounds",
                pages_observed,
                pages_expected,
            )
        )

        evaluation = _parse_date_strict(self.config.request.evaluation_date)
        expired = parsed["effective_to_date"] is not None and parsed["effective_to_date"] < evaluation
        findings.append(
            _finding(
                "EDITION_EXPIRED",
                not expired,
                "the edition is in force on the evaluation date",
                "the edition effective window ends before the evaluation date; obtain a receipt from the current edition",
                parsed["effective_to"],
                "effective_to on or after {0}, or null".format(self.config.request.evaluation_date),
            )
        )
        not_yet_effective = parsed["effective_from_date"] > evaluation
        findings.append(
            _finding(
                "EDITION_NOT_YET_EFFECTIVE",
                not not_yet_effective,
                "the edition is in force on the evaluation date",
                "the edition takes effect after the evaluation date, so the passage is not yet in force",
                parsed["effective_from"],
                "effective_from on or before {0}".format(self.config.request.evaluation_date),
            )
        )

        revision_ok = parsed["revision_id"] == packet.revision_id
        findings.append(
            _finding(
                "REVISION_MISMATCH",
                revision_ok,
                "the receipt revision matches the drafted revision",
                "the archive reports a different revision; refresh the draft from a fresh discovery payload and resubmit",
                parsed["revision_id"],
                packet.revision_id,
            )
        )

        coords_ok = (
            parsed["corpus_id"] == packet.corpus_id
            and parsed["document_id"] == packet.document_id
            and parsed["edition_id"] == packet.edition_id
            and parsed["line_start"] == packet.line_start
            and parsed["line_end"] == packet.line_end
            and parsed["page_start"] == packet.page_start
            and parsed["page_end"] == packet.page_end
        )
        observed_coords = "{0} {1} lines {2}-{3} pages {4}-{5}".format(
            parsed["edition_id"],
            parsed["revision_id"],
            parsed["line_start"],
            parsed["line_end"],
            parsed["page_start"],
            parsed["page_end"],
        )
        expected_coords = "{0} {1} lines {2}-{3} pages {4}-{5}".format(
            packet.edition_id,
            packet.revision_id,
            packet.line_start,
            packet.line_end,
            packet.page_start,
            packet.page_end,
        )
        findings.append(
            _finding(
                "QUOTE_BOUNDS_MISMATCH",
                coords_ok,
                "receipt coordinates match the draft citation",
                "receipt coordinates differ from the draft citation; submit the slice the draft pins",
                observed_coords,
                expected_coords,
            )
        )

        duplicate_of = self._find_duplicate(packet, parsed)
        findings.append(
            _finding(
                "DUPLICATE_RECEIPT",
                duplicate_of is None,
                "this receipt has not been submitted for this draft version before",
                "this receipt reference and digest were already submitted for this draft version; obtain a fresh archive read",
                parsed["receipt_ref"],
                "a fresh receipt reference for draft version {0}".format(packet.draft_version),
            )
        )

        if expired:
            outcome = "rejected_stale_edition"
        elif any(finding.outcome == "failed" for finding in findings):
            outcome = "stale"
        else:
            outcome = "verified"

        row = self._store_submission(packet, "validation", parsed, findings, outcome, duplicate_of)

        if outcome == "verified":
            packet.effective_from = parsed["effective_from"]
            packet.effective_to = parsed["effective_to"]
            packet.digest = recomputed
            packet.receipt_ref = parsed["receipt_ref"]
            packet.receipt_read_at = parsed["read_at"]
        else:
            packet.effective_from = None
            packet.effective_to = None
            packet.digest = None
            packet.receipt_ref = None
            packet.receipt_read_at = None
        packet.readback = None
        packet.verification_status = outcome
        packet.updated_at = self._now()
        self._append_history(packet, "receipt_submitted")

        view = self._packet_view(packet)
        view["submission_id"] = row.submission_id
        view["findings"] = [finding.model_dump() for finding in findings]
        return view

    @tool
    def submit_readback_receipt(
        self,
        packet_id: str,
        receipt: Dict[str, Union[str, int, None]],
    ) -> dict:
        """Submit a second independent archive read of the same slice before any packet is issued.

        Requires a verified draft. The readback must be a genuinely different read: its
        receipt_ref must differ from the validated receipt and its read_at must not precede that
        receipt's read_at. The member recomputes the readback digest and compares digest, revision
        and coordinates with the validated receipt; a full match keeps verification verified and
        records the readback, while any divergence sets verification to stale and clears it, so
        the packet stays unissued and the draft is preserved for correction.

        Args:
            packet_id: Case identifier, CP-2026-0142.
            receipt: A second complete archive receipt for the same slice, with the same keys and
                types as submit_archive_receipt, produced by a fresh archive exact-slice read; its
                read_at must not postdate the current clock.

        Returns:
            The packet view plus submission_id and the readback findings list; the view's readback
            object carries the accepted receipt_ref, digest, read_at, compared_at and match flags.
        """
        packet, error = self._packet_or_error(packet_id)
        if error is not None:
            return error
        if packet.packet_status == "issued":
            return _err(
                "PACKET_ALREADY_ISSUED",
                "an issued packet is frozen and cannot accept a readback",
                ["packet_id"],
            )
        if packet.packet_status == "rejected":
            return _err(
                "PACKET_ABANDONED",
                "this packet was abandoned; reopen it with open_citation_draft first",
                ["packet_id"],
            )
        if packet.verification_status != "verified" or not packet.receipt_ref or not packet.digest:
            return _err(
                "NO_VALID_RECEIPT",
                "no verified archive receipt is stored for this draft; submit a current-edition receipt first",
                ["receipt"],
            )
        parsed, error = _validate_receipt(receipt)
        if error is not None:
            return error
        clock = _parse_clock(self._now())
        if clock is not None and parsed["read_at_dt"] > clock:
            return _err(
                "FUTURE_READ_AT",
                "receipt.read_at is later than the current environment clock; readback evidence cannot postdate this submission",
                ["receipt.read_at"],
            )

        validated_read_at = _parse_utc_ts(packet.receipt_read_at)
        precedes = validated_read_at is not None and parsed["read_at_dt"] < validated_read_at
        if parsed["receipt_ref"] == packet.receipt_ref or precedes:
            return _err(
                "READBACK_NOT_FRESH",
                "readback must be a different read: receipt_ref must differ from the validated receipt and read_at must not precede it",
                ["receipt.receipt_ref", "receipt.read_at"],
            )

        findings: List[VerificationFinding] = []
        recomputed = parsed["recomputed_digest"]
        digest_ok = recomputed == packet.digest
        findings.append(
            _finding(
                "READBACK_DIGEST_MISMATCH",
                digest_ok,
                "the readback digest equals the validated receipt digest",
                "the archive now returns different text for this slice; reopen the draft and resubmit both receipts",
                recomputed,
                packet.digest,
            )
        )
        revision_ok = parsed["revision_id"] == packet.revision_id
        findings.append(
            _finding(
                "READBACK_REVISION_MISMATCH",
                revision_ok,
                "the readback revision equals the drafted revision",
                "the archive now reports a different revision; reopen the draft from a refreshed discovery payload and resubmit both receipts",
                parsed["revision_id"],
                packet.revision_id,
            )
        )
        coords_ok = (
            parsed["corpus_id"] == packet.corpus_id
            and parsed["document_id"] == packet.document_id
            and parsed["edition_id"] == packet.edition_id
            and parsed["line_start"] == packet.line_start
            and parsed["line_end"] == packet.line_end
            and parsed["page_start"] == packet.page_start
            and parsed["page_end"] == packet.page_end
        )
        findings.append(
            _finding(
                "READBACK_BOUNDS_MISMATCH",
                coords_ok,
                "the readback coordinates equal the drafted coordinates",
                "the readback covers different coordinates than the validated receipt",
                "{0} {1} lines {2}-{3} pages {4}-{5}".format(
                    parsed["edition_id"],
                    parsed["revision_id"],
                    parsed["line_start"],
                    parsed["line_end"],
                    parsed["page_start"],
                    parsed["page_end"],
                ),
                "{0} {1} lines {2}-{3} pages {4}-{5}".format(
                    packet.edition_id,
                    packet.revision_id,
                    packet.line_start,
                    packet.line_end,
                    packet.page_start,
                    packet.page_end,
                ),
            )
        )

        matched = digest_ok and revision_ok and coords_ok
        now = self._now()
        if matched:
            outcome = "verified"
            packet.readback = ReadbackRecord(
                receipt_ref=parsed["receipt_ref"],
                digest=recomputed,
                read_at=parsed["read_at"],
                compared_at=now,
                digest_match=True,
                revision_match=True,
                bounds_match=True,
            )
            packet.verification_status = "verified"
        else:
            outcome = "stale"
            packet.readback = None
            packet.verification_status = "stale"

        row = self._store_submission(packet, "readback", parsed, findings, outcome, None)
        packet.updated_at = now
        self._append_history(packet, "readback_submitted")

        view = self._packet_view(packet)
        view["submission_id"] = row.submission_id
        view["findings"] = [finding.model_dump() for finding in findings]
        return view

    @tool
    def issue_citation_packet(self, packet_id: str) -> dict:
        """Issue citation packet CP-2026-0142 from a verified receipt plus a matched readback.

        Preconditions are checked from current state: the packet must not already be issued or
        abandoned, verification_status must be verified with a stored validated receipt, and an
        accepted independent readback must still be recorded (a later receipt submission clears
        it). On success the packet freezes edition, revision, line and page bounds, effective
        dates, the recomputed digest, the receipt reference, the readback reference and issued_at.
        The packet holds no archive text, only the receipt reference and digest for retrieval.

        Args:
            packet_id: Case identifier, CP-2026-0142, after a verified receipt and a matched readback.

        Returns:
            The packet view with packet_status issued, verification_status verified, issued_at,
            the frozen citation coordinates, digest and both receipt references.
        """
        packet, error = self._packet_or_error(packet_id)
        if error is not None:
            return error
        if packet.packet_status == "issued":
            return _err(
                "PACKET_ALREADY_ISSUED",
                "this packet is already issued; its citation identity is frozen",
                ["packet_id"],
            )
        if packet.packet_status == "rejected":
            return _err(
                "PACKET_ABANDONED",
                "this packet was abandoned; reopen it with open_citation_draft before issuing",
                ["packet_id"],
            )
        if packet.verification_status != "verified" or not packet.receipt_ref or not packet.digest:
            return _err(
                "NO_VALID_RECEIPT",
                "issuance requires a verified archive receipt for the current revision; submit a receipt from the current edition first",
                ["receipt_ref"],
            )
        if packet.readback is None:
            return _err(
                "READBACK_MISSING",
                "an accepted independent readback receipt of the same slice is required before issuance",
                ["readback_receipt_ref"],
            )

        now = self._now()
        packet.packet_status = "issued"
        packet.issued_at = now
        packet.updated_at = now
        self._append_history(packet, "packet_issued")
        return self._packet_view(packet)

    @tool
    def abandon_citation_packet(
        self,
        packet_id: str,
        reason_code: Literal["REQUEST_WITHDRAWN", "SOURCE_UNAVAILABLE", "DRAFT_SUPERSEDED"],
    ) -> dict:
        """Record the editor's terminal decision to stop work on CP-2026-0142 with an auditable reason.

        This is the only path that sets packet_status rejected. An issued packet cannot be
        abandoned, and an already abandoned packet cannot be abandoned twice. Verification state,
        the validated receipt metadata and every stored submission stay readable afterwards, and
        open_citation_draft reopens the case at a new draft_version that resets verification and
        archives the reason in history.

        Args:
            packet_id: Case identifier, CP-2026-0142.
            reason_code: One of REQUEST_WITHDRAWN, SOURCE_UNAVAILABLE, DRAFT_SUPERSEDED.

        Returns:
            The packet view with packet_status rejected, rejected_reason, rejected_at and the
            packet_abandoned history entry; the stored submissions remain in get_packet.
        """
        packet, error = self._packet_or_error(packet_id)
        if error is not None:
            return error
        if not isinstance(reason_code, str):
            return _err("FIELD_TYPE_INVALID", "reason_code must be a string", ["reason_code"])
        if reason_code not in ("REQUEST_WITHDRAWN", "SOURCE_UNAVAILABLE", "DRAFT_SUPERSEDED"):
            return _err(
                "INVALID_REASON_CODE",
                "reason_code must be one of REQUEST_WITHDRAWN, SOURCE_UNAVAILABLE, DRAFT_SUPERSEDED",
                ["reason_code"],
            )
        if packet.packet_status == "issued":
            return _err(
                "PACKET_ALREADY_ISSUED",
                "an issued packet cannot be abandoned; its citation identity is frozen",
                ["packet_id"],
            )
        if packet.packet_status == "rejected":
            return _err(
                "PACKET_ALREADY_ABANDONED",
                "this packet is already abandoned; reopen it with open_citation_draft to work it again",
                ["packet_id"],
            )

        now = self._now()
        packet.packet_status = "rejected"
        packet.rejected_reason = reason_code
        packet.rejected_at = now
        packet.updated_at = now
        self._append_history(packet, "packet_abandoned", reason_code)
        return self._packet_view(packet)


DATABASE_SCHEMA = [
    RequestIntake,
    HistoryEntry,
    ReadbackRecord,
    VerificationFinding,
    ReceiptSubmission,
    CitationPacket,
    MainModel,
]

TOOL_CLASS = CorpusQuotes
