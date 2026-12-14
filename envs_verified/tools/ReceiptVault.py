"""ReceiptVault - the document-evidence registry of Harlow Foods' benefits office.

The document clerk files uploaded itemized statements against a reimbursement claim,
pins SHA-256 file identity, records page-by-page review, accepts, rejects, replaces or
voids each version, and answers whether a claim's billed amount is substantiated.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Closed vocabularies
# ---------------------------------------------------------------------------

DocumentTypeCode = Literal[
    "ITEMIZED_STATEMENT",
    "RECEIPT",
    "EXPLANATION_OF_BENEFITS",
    "SUPERBILL",
    "CARD_RECEIPT",
]
DocumentStatus = Literal["PENDING_REVIEW", "IN_REVIEW", "ACCEPTED", "REJECTED", "VOID"]
VersionStatus = Literal[
    "SUBMITTED", "IN_REVIEW", "ACCEPTED", "REJECTED", "SUPERSEDED", "WITHDRAWN"
]
IntegrityStatus = Literal["NOT_VERIFIED", "VERIFIED", "FAILED"]
PageOutcomeCode = Literal[
    "PRESENT_LEGIBLE",
    "PRESENT_ILLEGIBLE",
    "MISSING",
    "BLANK",
    "DUPLICATE",
    "WRONG_DOCUMENT",
]
ElementCode = Literal[
    "PROVIDER_NAME",
    "SERVICE_DATE",
    "BILLED_AMOUNT",
    "PATIENT_RESPONSIBILITY",
    "LINE_ITEM_DETAIL",
]
ElementOutcome = Literal["FOUND", "NOT_FOUND", "UNREADABLE"]
RejectionReasonCode = Literal[
    "PAGE_MISSING",
    "PAGE_ILLEGIBLE",
    "AMOUNT_UNREADABLE",
    "PROVIDER_MISMATCH",
    "SERVICE_DATE_MISMATCH",
    "NOT_PROVIDER_DOCUMENT",
    "WRONG_DOCUMENT_TYPE",
    "DUPLICATE_SUBMISSION",
    "WRONG_CLAIM",
    "CHECKSUM_MISMATCH",
]
VoidReasonCode = Literal[
    "MISFILED_WRONG_CLAIM",
    "WRONG_EMPLOYEE",
    "DUPLICATE_DOCUMENT",
    "SUPERSEDED_BY_CORRECTED_STATEMENT",
    "WITHDRAWN_BY_EMPLOYEE",
]
ReplacementReasonCode = Literal[
    "MISSING_PAGE_SUPPLIED",
    "ILLEGIBLE_RESCAN",
    "TRUNCATED_FILE",
    "WRONG_FILE_ATTACHED",
    "CORRECTED_PROVIDER_STATEMENT",
]
ContentTypeCode = Literal["application/pdf", "image/jpeg", "image/png", "image/tiff"]
ReceiptEventType = Literal[
    "registered",
    "integrity-verified",
    "integrity-failed",
    "reviewed",
    "corrected",
    "accepted",
    "rejected",
    "replaced",
    "voided",
    "superseded",
]

DOCUMENT_TYPE_CODES: List[str] = [
    "ITEMIZED_STATEMENT",
    "RECEIPT",
    "EXPLANATION_OF_BENEFITS",
    "SUPERBILL",
    "CARD_RECEIPT",
]
REQUIRED_ELEMENT_CODES: List[str] = ["PROVIDER_NAME", "SERVICE_DATE", "BILLED_AMOUNT"]
ELEMENT_CODES: List[str] = REQUIRED_ELEMENT_CODES + [
    "PATIENT_RESPONSIBILITY",
    "LINE_ITEM_DETAIL",
]
ELEMENT_OUTCOMES: List[str] = ["FOUND", "NOT_FOUND", "UNREADABLE"]
PAGE_OUTCOME_CODES: List[str] = [
    "PRESENT_LEGIBLE",
    "PRESENT_ILLEGIBLE",
    "MISSING",
    "BLANK",
    "DUPLICATE",
    "WRONG_DOCUMENT",
]
UNACCEPTABLE_PAGE_OUTCOMES: List[str] = [
    "PRESENT_ILLEGIBLE",
    "MISSING",
    "BLANK",
    "DUPLICATE",
    "WRONG_DOCUMENT",
]
REJECTION_REASON_CODES: List[str] = [
    "PAGE_MISSING",
    "PAGE_ILLEGIBLE",
    "AMOUNT_UNREADABLE",
    "PROVIDER_MISMATCH",
    "SERVICE_DATE_MISMATCH",
    "NOT_PROVIDER_DOCUMENT",
    "WRONG_DOCUMENT_TYPE",
    "DUPLICATE_SUBMISSION",
    "WRONG_CLAIM",
    "CHECKSUM_MISMATCH",
]
VOID_REASON_CODES: List[str] = [
    "MISFILED_WRONG_CLAIM",
    "WRONG_EMPLOYEE",
    "DUPLICATE_DOCUMENT",
    "SUPERSEDED_BY_CORRECTED_STATEMENT",
    "WITHDRAWN_BY_EMPLOYEE",
]
REPLACEMENT_REASON_CODES: List[str] = [
    "MISSING_PAGE_SUPPLIED",
    "ILLEGIBLE_RESCAN",
    "TRUNCATED_FILE",
    "WRONG_FILE_ATTACHED",
    "CORRECTED_PROVIDER_STATEMENT",
]
CONTENT_TYPE_CODES: List[str] = [
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/tiff",
]
EVENT_TYPES: List[str] = [
    "registered",
    "integrity-verified",
    "integrity-failed",
    "reviewed",
    "corrected",
    "accepted",
    "rejected",
    "replaced",
    "voided",
    "superseded",
]

_ACTOR = "document_clerk"
_MAX_UPLOAD_BYTES = 15728640
_CLAIM_RE = re.compile(r"^CLM-\d{4}-\d{4}-\d{4}$")
_EMPLOYEE_RE = re.compile(r"^\d{4,8}$")
_CHECKSUM_RE = re.compile(r"^[0-9a-f]{64}$")

OPENING_RECEIPT_REFERENCE = "RCPT-2026-0041"
OPENING_CLAIM_REFERENCE = "CLM-2026-0714-2481"
OPENING_CHECKSUM = (
    "a3f1c9d47b2e80569c6d0e2f4b8a13575e7d2c4b8a690f310c9b4a70e2d6f831"
)
OPENING_RECEIVED_AT = "2026-07-14T13:20:00Z"


# ---------------------------------------------------------------------------
# Pydantic v2 state models
# ---------------------------------------------------------------------------


class LastRejection(BaseModel):
    version_number: int = Field(description="Version that was rejected.")
    reason_codes: List[RejectionReasonCode] = Field(
        description="One to three codes from the document-review catalog."
    )
    note: str = Field(description="Clerk's explanation of the refusal.")
    rejected_at: str = Field(description="Instant the rejection was recorded.")
    cleared_at: Optional[str] = Field(
        default=None,
        description="Instant a later acceptance of the repaired version closed the request.",
    )


class ElementFinding(BaseModel):
    element_code: ElementCode = Field(description="Substantiation element looked for.")
    outcome: ElementOutcome = Field(description="FOUND, NOT_FOUND or UNREADABLE.")
    value_text: Optional[str] = Field(
        default=None, description="Text read off the page, or null."
    )


class ReceiptDocument(BaseModel):
    receipt_reference: str = Field(description="Stable registry identifier.")
    claim_reference: str = Field(description="Opaque ClaimDesk claim reference.")
    employee_number: str = Field(description="Opaque employee number quoted from the claim.")
    plan_year: int = Field(description="Plan year quoted from the claim.")
    service_date: str = Field(description="Service date asserted by the claim, YYYY-MM-DD.")
    provider_name: str = Field(description="Provider asserted by the claim.")
    claimed_billed_amount_usd: float = Field(
        ge=0, description="USD amount the claim asserts it was billed."
    )
    document_type_code: DocumentTypeCode = Field(description="Document type code.")
    status: DocumentStatus = Field(description="Document-level verdict.")
    current_version_number: int = Field(ge=1, description="Newest attached version number.")
    accepted_version_number: Optional[int] = Field(
        default=None, description="Accepted version number, or null."
    )
    accepted_at: Optional[str] = Field(default=None, description="Instant of acceptance.")
    last_rejection: Optional[LastRejection] = Field(
        default=None, description="Most recent rejection, retained as history."
    )
    superseded_by_receipt_reference: Optional[str] = Field(
        default=None, description="Corrected statement that replaced this document on void."
    )
    void_reason_code: Optional[VoidReasonCode] = Field(
        default=None, description="Void reason code."
    )
    void_note: Optional[str] = Field(default=None, description="Clerk's void explanation.")
    voided_at: Optional[str] = Field(default=None, description="Instant of the void.")
    received_at: str = Field(description="Instant the version-1 upload reached the office.")
    created_at: str = Field(description="Instant the document was registered.")
    updated_at: str = Field(description="Instant of the most recent header change.")


class DocumentVersion(BaseModel):
    version_id: str = Field(description="Row key: receipt reference plus version number.")
    version_number: int = Field(ge=1, description="1-based position within the document.")
    receipt_reference: str = Field(description="Owning document reference.")
    file_name: str = Field(description="Uploaded file name as received.")
    content_type: ContentTypeCode = Field(description="Declared content type.")
    size_bytes: int = Field(ge=1, description="Declared upload size in bytes.")
    page_count: int = Field(ge=1, description="Declared page manifest length.")
    checksum_sha256: str = Field(
        pattern=r"^[0-9a-f]{64}$", description="Lowercase hex SHA-256 of the uploaded bytes."
    )
    integrity_status: IntegrityStatus = Field(
        default="NOT_VERIFIED", description="Result of the latest integrity verification."
    )
    integrity_verified_at: Optional[str] = Field(
        default=None, description="Instant of the latest verification."
    )
    integrity_verified_checksum_sha256: Optional[str] = Field(
        default=None, description="Checksum observed during the latest verification."
    )
    integrity_note: Optional[str] = Field(
        default=None, description="Simulator note naming a mismatch."
    )
    version_status: VersionStatus = Field(
        default="SUBMITTED", description="Per-version review verdict."
    )
    received_at: str = Field(description="Instant this version's upload arrived.")
    reviewed_at: Optional[str] = Field(default=None, description="Instant of the page review.")
    reviewer_note: Optional[str] = Field(default=None, description="Clerk's note on the version.")
    replacement_reason_code: Optional[ReplacementReasonCode] = Field(
        default=None, description="Why this version replaced the prior one."
    )
    replacement_note: Optional[str] = Field(
        default=None, description="Clerk's explanation for the replacement."
    )
    supersedes_version_number: Optional[int] = Field(
        default=None, description="Version this one replaces, or null for version 1."
    )
    documented_provider_name: Optional[str] = Field(
        default=None, description="Provider name read off the document."
    )
    documented_service_date: Optional[str] = Field(
        default=None, description="Date of service shown on the document."
    )
    documented_billed_amount_usd: Optional[float] = Field(
        default=None, description="Billed total shown on the document."
    )
    documented_patient_responsibility_usd: Optional[float] = Field(
        default=None, description="Patient-responsibility amount printed on the statement."
    )
    documented_card_payment_usd: Optional[float] = Field(
        default=None, description="Card payment amount printed on the statement."
    )


class PageReview(BaseModel):
    page_review_id: str = Field(description="Row key: reference, version, page and revision.")
    receipt_reference: str = Field(description="Owning document reference.")
    version_number: int = Field(ge=1, description="Version this page row belongs to.")
    page_number: int = Field(ge=1, description="Page number within the version.")
    stated_page_label: Optional[str] = Field(
        default=None, description="The document's own printed page label."
    )
    page_outcome_code: PageOutcomeCode = Field(description="Clerk-recorded page outcome.")
    element_findings: List[ElementFinding] = Field(
        default_factory=list, description="Page-anchored element findings."
    )
    note: Optional[str] = Field(default=None, description="Clerk's per-page note.")
    reviewed_at: str = Field(description="Instant this revision was recorded.")
    reviewed_by: str = Field(description="Actor label of the signed-in document clerk.")
    revision_number: int = Field(ge=1, description="1 for the original row, incremented by corrections.")
    is_current: bool = Field(description="True only for the revision that governs the page.")
    corrected_at: Optional[str] = Field(default=None, description="Instant of the correction.")
    correction_reason: Optional[str] = Field(
        default=None, description="Mandatory explanation when a correction supersedes a row."
    )


class ReceiptEvent(BaseModel):
    event_id: str = Field(description="Monotonic event identifier.")
    receipt_reference: str = Field(description="Document the event belongs to.")
    version_number: Optional[int] = Field(
        default=None, description="Version affected, or null for document-level events."
    )
    event_type: ReceiptEventType = Field(description="What happened.")
    occurred_at: str = Field(description="Instant of the event.")
    actor: str = Field(description="Actor label of the signed-in document clerk.")
    field_name: Optional[str] = Field(default=None, description="Field changed, for corrections.")
    previous_value: Optional[str] = Field(default=None, description="Prior value, for corrections.")
    new_value: Optional[str] = Field(default=None, description="New value, for corrections.")
    summary: Optional[str] = Field(default=None, description="Short human-readable description.")


# ---------------------------------------------------------------------------
# Opening world
# ---------------------------------------------------------------------------


def _version_id(receipt_reference: str, version_number: int) -> str:
    return f"{receipt_reference}-V{version_number}"


def _page_review_id(
    receipt_reference: str, version_number: int, page_number: int, revision_number: int
) -> str:
    return f"{receipt_reference}-V{version_number}-P{page_number}-R{revision_number}"


def _opening_document() -> ReceiptDocument:
    return ReceiptDocument(
        receipt_reference=OPENING_RECEIPT_REFERENCE,
        claim_reference=OPENING_CLAIM_REFERENCE,
        employee_number="2481",
        plan_year=2026,
        service_date="2026-06-29",
        provider_name="Riverbend Urgent Care",
        claimed_billed_amount_usd=486.0,
        document_type_code="ITEMIZED_STATEMENT",
        status="PENDING_REVIEW",
        current_version_number=1,
        received_at=OPENING_RECEIVED_AT,
        created_at=OPENING_RECEIVED_AT,
        updated_at=OPENING_RECEIVED_AT,
    )


def _opening_version() -> DocumentVersion:
    return DocumentVersion(
        version_id=_version_id(OPENING_RECEIPT_REFERENCE, 1),
        version_number=1,
        receipt_reference=OPENING_RECEIPT_REFERENCE,
        file_name="riverbend-urgent-care-statement-2026-06-29.pdf",
        content_type="application/pdf",
        size_bytes=184320,
        page_count=2,
        checksum_sha256=OPENING_CHECKSUM,
        integrity_status="NOT_VERIFIED",
        version_status="SUBMITTED",
        received_at=OPENING_RECEIVED_AT,
    )


def _opening_event() -> ReceiptEvent:
    return ReceiptEvent(
        event_id="EVT-000001",
        receipt_reference=OPENING_RECEIPT_REFERENCE,
        version_number=1,
        event_type="registered",
        occurred_at=OPENING_RECEIVED_AT,
        actor=_ACTOR,
        summary=(
            "Version 1 registered against claim CLM-2026-0714-2481; 2 pages, 184320 bytes."
        ),
    )


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00", description="Current instant, ISO-8601 UTC."
    )
    time_zone: str = Field(default="America/New_York", description="Office time zone.")
    plan_year: int = Field(default=2026, description="Plan year the registry serves.")
    receipt_seq: int = Field(default=42, description="Next receipt number to allocate.")
    event_seq: int = Field(default=2, description="Next event number to allocate.")
    documents: Dict[str, ReceiptDocument] = Field(
        default_factory=lambda: {OPENING_RECEIPT_REFERENCE: _opening_document()},
        description="Receipt documents keyed by receipt reference.",
    )
    versions: Dict[str, DocumentVersion] = Field(
        default_factory=lambda: {_version_id(OPENING_RECEIPT_REFERENCE, 1): _opening_version()},
        description="Document versions keyed by reference and version number.",
    )
    page_reviews: Dict[str, PageReview] = Field(
        default_factory=dict, description="Page review revisions keyed by row id."
    )
    events: Dict[str, ReceiptEvent] = Field(
        default_factory=lambda: {"EVT-000001": _opening_event()},
        description="Append-only audit events keyed by event id.",
    )


AUTHORING_POLICY = {
    "seed": ["/documents", "/versions", "/page_reviews", "/events"],
    "advance": [],
    "protected": [
        "/documents/*/receipt_reference",
        "/documents/*/claim_reference",
        "/documents/*/employee_number",
        "/documents/*/plan_year",
        "/documents/*/service_date",
        "/documents/*/provider_name",
        "/documents/*/claimed_billed_amount_usd",
        "/documents/*/received_at",
        "/documents/*/created_at",
        "/versions/*/version_number",
        "/versions/*/receipt_reference",
        "/versions/*/checksum_sha256",
        "/events/*",
    ],
    "collections": {
        "/documents": {
            "key": "receipt_reference",
            "counter": "/receipt_seq",
            "counter_prefix": "RCPT-2026-",
            "counter_offset": 1,
        },
        "/versions": {"key": "version_id"},
        "/page_reviews": {"key": "page_review_id"},
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_offset": 1,
        },
    },
}


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_text(value) -> bool:
    return isinstance(value, str)


def _is_blank(value: str) -> bool:
    return value.strip() == ""


def _parse_instant(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_calendar_date(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _money(value):
    """Return a Decimal for a JSON number with at most two decimal places."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        amount = Decimal(value)
    elif isinstance(value, float):
        amount = Decimal(str(value))
    else:
        return None
    if not amount.is_finite():
        return None
    if amount.as_tuple().exponent < -2:
        return None
    return amount


def _same_text(left, right) -> bool:
    if not isinstance(left, str) or not isinstance(right, str):
        return False
    return left.strip().casefold() == right.strip().casefold()


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": code, "code": code, "message": message, "field": field}


def _sorted_instants(value) -> float:
    parsed = _parse_instant(value) if isinstance(value, str) else None
    return parsed.timestamp() if parsed is not None else 0.0


def _event_number(event_id: str) -> int:
    try:
        return int(event_id.rsplit("-", 1)[1])
    except (IndexError, ValueError):
        return 0


# ---------------------------------------------------------------------------
# Authoring validation hook
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored states that break ReceiptVault's documentary invariants."""
    before_docs = before.get("documents") or {}
    after_docs = after.get("documents") or {}
    after_versions = after.get("versions") or {}
    after_pages = after.get("page_reviews") or {}
    before_versions = before.get("versions") or {}
    before_pages = before.get("page_reviews") or {}
    before_events = before.get("events") or {}
    after_events = after.get("events") or {}

    immutable_doc_fields = (
        "claim_reference",
        "employee_number",
        "plan_year",
        "service_date",
        "provider_name",
        "claimed_billed_amount_usd",
        "received_at",
        "created_at",
    )
    for ref, doc in after_docs.items():
        if not isinstance(doc, dict):
            raise ValueError(f"documents/{ref} must be an object")
        if doc.get("receipt_reference") != ref:
            raise ValueError(
                f"documents/{ref}: receipt_reference must equal the row key; "
                f"accepted {ref!r}"
            )
        if not _CHECKSUM_RE.fullmatch(str(doc.get("checksum_sha256") or "")):
            pass
        status = doc.get("status")
        accepted_version = doc.get("accepted_version_number")
        if status == "ACCEPTED":
            if not _is_int(accepted_version):
                raise ValueError(
                    f"documents/{ref}/accepted_version_number: an ACCEPTED document must "
                    f"name the accepted version; accepted an integer version number"
                )
            version = after_versions.get(_version_id(ref, accepted_version))
            if not isinstance(version, dict):
                raise ValueError(
                    f"documents/{ref}/accepted_version_number: no version "
                    f"{accepted_version} exists; accepted a version key present in /versions"
                )
            if version.get("version_status") != "ACCEPTED":
                raise ValueError(
                    f"versions/{_version_id(ref, accepted_version)}/version_status: the "
                    f"accepted version must read ACCEPTED; accepted 'ACCEPTED'"
                )
            if version.get("integrity_status") != "VERIFIED":
                raise ValueError(
                    f"versions/{_version_id(ref, accepted_version)}/integrity_status: only a "
                    f"VERIFIED file can back an accepted document; accepted 'VERIFIED'"
                )
        if status == "VOID":
            if doc.get("void_reason_code") not in VOID_REASON_CODES:
                raise ValueError(
                    f"documents/{ref}/void_reason_code: a VOID document needs a catalog "
                    f"reason; accepted one of {', '.join(VOID_REASON_CODES)}"
                )
            if not doc.get("voided_at"):
                raise ValueError(
                    f"documents/{ref}/voided_at: a VOID document needs the void instant"
                )
        previous = before_docs.get(ref)
        if isinstance(previous, dict):
            for field_name in immutable_doc_fields:
                if previous.get(field_name) != doc.get(field_name):
                    raise ValueError(
                        f"documents/{ref}/{field_name}: quoted claim key is immutable; "
                        f"accepted {previous.get(field_name)!r}"
                    )

    for version_id, version in after_versions.items():
        if not isinstance(version, dict):
            raise ValueError(f"versions/{version_id} must be an object")
        if version.get("version_id") != version_id:
            raise ValueError(
                f"versions/{version_id}: version_id must equal the row key; accepted {version_id!r}"
            )
        ref = version.get("receipt_reference")
        if ref not in after_docs:
            raise ValueError(
                f"versions/{version_id}/receipt_reference: unknown document; accepted a "
                f"receipt_reference present in /documents"
            )
        if not _CHECKSUM_RE.fullmatch(str(version.get("checksum_sha256") or "")):
            raise ValueError(
                f"versions/{version_id}/checksum_sha256: expected 64 lowercase hex characters"
            )
        previous = before_versions.get(version_id)
        if isinstance(previous, dict):
            for field_name in ("checksum_sha256", "size_bytes", "page_count", "version_number"):
                if previous.get(field_name) != version.get(field_name):
                    raise ValueError(
                        f"versions/{version_id}/{field_name}: a stored file identity is "
                        f"immutable; accepted {previous.get(field_name)!r}"
                    )
            if previous.get("version_status") in ("ACCEPTED", "REJECTED", "SUPERSEDED") and \
                    version.get("version_status") in ("SUBMITTED", "IN_REVIEW"):
                raise ValueError(
                    f"versions/{version_id}/version_status: a decided version cannot reopen; "
                    f"accepted a new version instead"
                )

    for row_id, row in after_pages.items():
        if not isinstance(row, dict):
            raise ValueError(f"page_reviews/{row_id} must be an object")
        if row.get("page_review_id") != row_id:
            raise ValueError(
                f"page_reviews/{row_id}: page_review_id must equal the row key; accepted {row_id!r}"
            )
        ref = row.get("receipt_reference")
        version = after_versions.get(_version_id(ref, row.get("version_number")))
        if not isinstance(version, dict):
            raise ValueError(
                f"page_reviews/{row_id}: no matching version {row.get('version_number')} on "
                f"{ref}; accepted a row tied to a version present in /versions"
            )
        if not _is_int(row.get("page_number")) or row["page_number"] < 1 or \
                row["page_number"] > version.get("page_count", 0):
            raise ValueError(
                f"page_reviews/{row_id}/page_number: must fall in 1..{version.get('page_count')}"
            )
        previous = before_pages.get(row_id)
        if isinstance(previous, dict):
            for field_name in (
                "page_number",
                "version_number",
                "receipt_reference",
                "revision_number",
                "page_outcome_code",
                "element_findings",
            ):
                if previous.get(field_name) != row.get(field_name):
                    raise ValueError(
                        f"page_reviews/{row_id}/{field_name}: a recorded revision is immutable; "
                        f"append a new revision instead"
                    )

    for event_id, event in before_events.items():
        if after_events.get(event_id) != event:
            raise ValueError(
                f"events/{event_id}: the audit trail is append-only; an existing event cannot "
                f"change or be removed"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

FindingInput = Dict[str, Union[str, None]]
PageInput = Dict[str, Union[str, int, None, List[FindingInput]]]


def _local_tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("America/New_York")
    except Exception:
        return timezone(timedelta(hours=-4))


class ReceiptVault:
    """The document clerk's receipt registry for Harlow Foods' benefits office."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- clock ----------------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            parsed = datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        return parsed

    def _now_text(self) -> str:
        return self.config.current_time

    def _local_now(self) -> datetime:
        return self._now().astimezone(_local_tz())

    def _today(self) -> date:
        return self._local_now().date()

    # -- identifiers ----------------------------------------------------

    def _mint_receipt_reference(self) -> str:
        seq = self.config.receipt_seq
        while True:
            candidate = f"RCPT-{self.config.plan_year}-{seq:04d}"
            if candidate not in self.config.documents:
                self.config.receipt_seq = seq + 1
                return candidate
            seq += 1

    def _mint_event_id(self) -> str:
        seq = self.config.event_seq
        while True:
            candidate = f"EVT-{seq:06d}"
            if candidate not in self.config.events:
                self.config.event_seq = seq + 1
                return candidate
            seq += 1

    # -- lookups --------------------------------------------------------

    def _versions_of(self, receipt_reference: str) -> List[DocumentVersion]:
        rows = [
            v
            for v in self.config.versions.values()
            if v.receipt_reference == receipt_reference
        ]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _version(
        self, receipt_reference: str, version_number: int
    ) -> Optional[DocumentVersion]:
        return self.config.versions.get(_version_id(receipt_reference, version_number))

    def _current_version(self, doc: ReceiptDocument) -> Optional[DocumentVersion]:
        return self._version(doc.receipt_reference, doc.current_version_number)

    def _page_rows(self, receipt_reference: str, version_number: int) -> List[PageReview]:
        rows = [
            r
            for r in self.config.page_reviews.values()
            if r.receipt_reference == receipt_reference and r.version_number == version_number
        ]
        rows.sort(key=lambda r: (r.page_number, r.revision_number))
        return rows

    def _current_pages(
        self, receipt_reference: str, version_number: int
    ) -> Dict[int, PageReview]:
        return {
            r.page_number: r
            for r in self._page_rows(receipt_reference, version_number)
            if r.is_current
        }

    def _docs_of_claim(self, claim_reference: str) -> List[ReceiptDocument]:
        rows = [
            d for d in self.config.documents.values() if d.claim_reference == claim_reference
        ]
        rows.sort(key=lambda d: d.receipt_reference)
        return rows

    # -- events ---------------------------------------------------------

    def _append_event(
        self,
        receipt_reference: str,
        version_number: Optional[int],
        event_type: str,
        summary: str,
        field_name: Optional[str] = None,
        previous_value: Optional[str] = None,
        new_value: Optional[str] = None,
    ) -> None:
        event_id = self._mint_event_id()
        self.config.events[event_id] = ReceiptEvent(
            event_id=event_id,
            receipt_reference=receipt_reference,
            version_number=version_number,
            event_type=event_type,
            occurred_at=self._now_text(),
            actor=_ACTOR,
            field_name=field_name,
            previous_value=previous_value,
            new_value=new_value,
            summary=summary,
        )

    # -- serializers ----------------------------------------------------

    @staticmethod
    def _finding_dict(finding: ElementFinding) -> dict:
        return {
            "element_code": finding.element_code,
            "outcome": finding.outcome,
            "value_text": finding.value_text,
        }

    @classmethod
    def _page_dict(cls, row: PageReview) -> dict:
        return {
            "receipt_reference": row.receipt_reference,
            "version_number": row.version_number,
            "page_number": row.page_number,
            "stated_page_label": row.stated_page_label,
            "page_outcome_code": row.page_outcome_code,
            "element_findings": [cls._finding_dict(f) for f in row.element_findings],
            "note": row.note,
            "reviewed_at": row.reviewed_at,
            "reviewed_by": row.reviewed_by,
            "revision_number": row.revision_number,
            "is_current": row.is_current,
            "corrected_at": row.corrected_at,
            "correction_reason": row.correction_reason,
        }

    @staticmethod
    def _version_dict(version: DocumentVersion) -> dict:
        return {
            "version_number": version.version_number,
            "receipt_reference": version.receipt_reference,
            "file_name": version.file_name,
            "content_type": version.content_type,
            "size_bytes": version.size_bytes,
            "page_count": version.page_count,
            "checksum_sha256": version.checksum_sha256,
            "integrity_status": version.integrity_status,
            "integrity_verified_at": version.integrity_verified_at,
            "integrity_verified_checksum_sha256": version.integrity_verified_checksum_sha256,
            "integrity_note": version.integrity_note,
            "version_status": version.version_status,
            "received_at": version.received_at,
            "reviewed_at": version.reviewed_at,
            "reviewer_note": version.reviewer_note,
            "replacement_reason_code": version.replacement_reason_code,
            "replacement_note": version.replacement_note,
            "supersedes_version_number": version.supersedes_version_number,
            "documented_provider_name": version.documented_provider_name,
            "documented_service_date": version.documented_service_date,
            "documented_billed_amount_usd": version.documented_billed_amount_usd,
            "documented_patient_responsibility_usd": (
                version.documented_patient_responsibility_usd
            ),
            "documented_card_payment_usd": version.documented_card_payment_usd,
        }

    @staticmethod
    def _header_dict(doc: ReceiptDocument) -> dict:
        rejection = None
        if doc.last_rejection is not None:
            rejection = {
                "version_number": doc.last_rejection.version_number,
                "reason_codes": list(doc.last_rejection.reason_codes),
                "note": doc.last_rejection.note,
                "rejected_at": doc.last_rejection.rejected_at,
                "cleared_at": doc.last_rejection.cleared_at,
            }
        return {
            "receipt_reference": doc.receipt_reference,
            "claim_reference": doc.claim_reference,
            "employee_number": doc.employee_number,
            "plan_year": doc.plan_year,
            "service_date": doc.service_date,
            "provider_name": doc.provider_name,
            "claimed_billed_amount_usd": doc.claimed_billed_amount_usd,
            "document_type_code": doc.document_type_code,
            "status": doc.status,
            "current_version_number": doc.current_version_number,
            "accepted_version_number": doc.accepted_version_number,
            "accepted_at": doc.accepted_at,
            "last_rejection": rejection,
            "superseded_by_receipt_reference": doc.superseded_by_receipt_reference,
            "void_reason_code": doc.void_reason_code,
            "void_note": doc.void_note,
            "voided_at": doc.voided_at,
            "received_at": doc.received_at,
            "created_at": doc.created_at,
            "updated_at": doc.updated_at,
        }

    def _summary_dict(self, doc: ReceiptDocument) -> dict:
        current = self._current_version(doc)
        rejection = None
        if doc.last_rejection is not None:
            rejection = {
                "version_number": doc.last_rejection.version_number,
                "reason_codes": list(doc.last_rejection.reason_codes),
                "note": doc.last_rejection.note,
                "rejected_at": doc.last_rejection.rejected_at,
                "cleared_at": doc.last_rejection.cleared_at,
            }
        return {
            "receipt_reference": doc.receipt_reference,
            "claim_reference": doc.claim_reference,
            "employee_number": doc.employee_number,
            "service_date": doc.service_date,
            "provider_name": doc.provider_name,
            "claimed_billed_amount_usd": doc.claimed_billed_amount_usd,
            "document_type_code": doc.document_type_code,
            "status": doc.status,
            "current_version_number": doc.current_version_number,
            "current_version_status": current.version_status if current else None,
            "integrity_status": current.integrity_status if current else None,
            "accepted_version_number": doc.accepted_version_number,
            "last_rejection": rejection,
            "received_at": doc.received_at,
        }

    def _document_dict(self, doc: ReceiptDocument) -> dict:
        payload = self._header_dict(doc)
        payload["versions"] = [
            self._version_dict(v) for v in self._versions_of(doc.receipt_reference)
        ]
        payload["page_reviews"] = [
            self._page_dict(r)
            for v in self._versions_of(doc.receipt_reference)
            for r in self._page_rows(doc.receipt_reference, v.version_number)
        ]
        payload["substantiation"] = self._substantiation(
            doc.claim_reference,
            pinned_reference=doc.receipt_reference,
            pinned_version_number=doc.accepted_version_number,
        )
        return payload

    # -- substantiation -------------------------------------------------

    def _qualifying_version(
        self, doc: ReceiptDocument
    ) -> Optional[DocumentVersion]:
        if doc.status != "ACCEPTED":
            return None
        if doc.accepted_version_number is None:
            return None
        version = self._version(doc.receipt_reference, doc.accepted_version_number)
        if version is None:
            return None
        if version.version_status != "ACCEPTED":
            return None
        if version.integrity_status != "VERIFIED":
            return None
        if not _same_text(version.documented_provider_name, doc.provider_name):
            return None
        if version.documented_service_date != doc.service_date:
            return None
        if version.documented_billed_amount_usd is None:
            return None
        return version

    def _pin_standing(
        self,
        doc: Optional[ReceiptDocument],
        version_number: Optional[int],
    ) -> Optional[str]:
        if doc is None:
            return "NOT_ACCEPTED"
        if doc.status == "VOID":
            return "VOID"
        if doc.status == "REJECTED":
            return "REJECTED"
        target = version_number
        if target is None:
            target = doc.accepted_version_number or doc.current_version_number
        version = self._version(doc.receipt_reference, target)
        if version is None:
            return "NOT_ACCEPTED"
        if version.integrity_status == "FAILED":
            return "INTEGRITY_FAILED"
        if version.version_status == "SUPERSEDED":
            return "SUPERSEDED"
        if (
            doc.status == "ACCEPTED"
            and doc.accepted_version_number == version.version_number
            and version.version_status == "ACCEPTED"
            and version.integrity_status == "VERIFIED"
        ):
            return "CURRENT"
        return "NOT_ACCEPTED"

    def _required_element_rows(self, version: DocumentVersion) -> List[dict]:
        pages = self._current_pages(version.receipt_reference, version.version_number)
        rows = []
        for code in REQUIRED_ELEMENT_CODES:
            located = False
            page_number = None
            for number in sorted(pages):
                row = pages[number]
                if row.page_outcome_code != "PRESENT_LEGIBLE":
                    continue
                for finding in row.element_findings:
                    if finding.element_code == code and finding.outcome == "FOUND":
                        located = True
                        page_number = number
                        break
                if located:
                    break
            rows.append(
                {"element_code": code, "located": located, "page_number": page_number}
            )
        return rows

    def _substantiation(
        self,
        claim_reference: str,
        pinned_reference: Optional[str] = None,
        pinned_version_number: Optional[int] = None,
    ) -> dict:
        docs = self._docs_of_claim(claim_reference)
        qualifying = []
        for doc in docs:
            version = self._qualifying_version(doc)
            if version is not None:
                qualifying.append((doc, version))

        primary_doc = None
        primary_version = None
        if qualifying:

            def sort_key(pair):
                doc, version = pair
                preference = 1 if doc.document_type_code == "ITEMIZED_STATEMENT" else 0
                return (
                    preference,
                    _sorted_instants(doc.accepted_at),
                    doc.receipt_reference,
                )

            primary_doc, primary_version = max(qualifying, key=sort_key)

        accepted_documents = [
            {
                "receipt_reference": doc.receipt_reference,
                "version_number": version.version_number,
                "document_type_code": doc.document_type_code,
                "documented_billed_amount_usd": version.documented_billed_amount_usd,
            }
            for doc, version in sorted(qualifying, key=lambda p: p[0].receipt_reference)
        ]

        latest_rejection = None
        rejected_docs = [
            d
            for d in docs
            if d.last_rejection is not None and d.last_rejection.cleared_at is None
        ]
        if rejected_docs:
            rejected_docs.sort(
                key=lambda d: (
                    _sorted_instants(d.last_rejection.rejected_at),
                    d.receipt_reference,
                )
            )
            latest = rejected_docs[-1]
            latest_rejection = {
                "receipt_reference": latest.receipt_reference,
                "version_number": latest.last_rejection.version_number,
                "reason_codes": list(latest.last_rejection.reason_codes),
                "rejected_at": latest.last_rejection.rejected_at,
                "cleared_at": latest.last_rejection.cleared_at,
            }

        claimed = docs[0].claimed_billed_amount_usd if docs else None
        employee_number = docs[0].employee_number if docs else None
        service_date = docs[0].service_date if docs else None

        substantiated = None
        variance = None
        outcome = "NOT_SUBSTANTIATED"
        billed_substantiated = False
        if primary_doc is not None and primary_version is not None:
            documented = Decimal(str(primary_version.documented_billed_amount_usd))
            claimed_amount = Decimal(str(claimed))
            substantiated = float(documented)
            variance = float(documented - claimed_amount)
            billed_substantiated = documented == claimed_amount
            outcome = "SUBSTANTIATED" if billed_substantiated else "PARTIALLY_SUBSTANTIATED"

        rejection = latest_rejection if outcome == "NOT_SUBSTANTIATED" else None

        pin_standing = None
        if pinned_reference is not None:
            pin_standing = self._pin_standing(
                self.config.documents.get(pinned_reference), pinned_version_number
            )

        return {
            "claim_reference": claim_reference,
            "employee_number": employee_number,
            "service_date": service_date,
            "claimed_billed_amount_usd": claimed,
            "outcome": outcome,
            "billed_amount_substantiated": billed_substantiated,
            "substantiated_amount_usd": substantiated,
            "variance_usd": variance,
            "primary_receipt_reference": (
                primary_doc.receipt_reference if primary_doc else None
            ),
            "primary_version_number": (
                primary_version.version_number if primary_version else None
            ),
            "accepted_at": primary_doc.accepted_at if primary_doc else None,
            "documented_provider_name": (
                primary_version.documented_provider_name if primary_version else None
            ),
            "documented_service_date": (
                primary_version.documented_service_date if primary_version else None
            ),
            "documented_billed_amount_usd": (
                primary_version.documented_billed_amount_usd if primary_version else None
            ),
            "required_elements": (
                self._required_element_rows(primary_version) if primary_version else []
            ),
            "accepted_documents": accepted_documents,
            "rejection": rejection,
            "pin_standing": pin_standing,
            "evaluated_at": self._now_text(),
        }

    # -- shared validation helpers --------------------------------------

    @staticmethod
    def _found_pages(rows: List[dict]) -> Dict[str, int]:
        found: Dict[str, int] = {}
        for row in rows:
            if row.get("page_outcome_code") != "PRESENT_LEGIBLE":
                continue
            for finding in row.get("element_findings") or []:
                if isinstance(finding, dict):
                    code = finding.get("element_code")
                    outcome = finding.get("outcome")
                else:
                    code = finding.element_code
                    outcome = finding.outcome
                if outcome == "FOUND" and code not in found:
                    found[code] = row.get("page_number")
        return found

    def _parse_findings(self, raw) -> tuple:
        if not isinstance(raw, list):
            return None, _err(
                "INVALID_ELEMENT_CODE", "element_findings must be an array.", "element_findings"
            )
        findings: List[ElementFinding] = []
        for item in raw:
            if not isinstance(item, dict):
                return None, _err(
                    "INVALID_ELEMENT_CODE",
                    "Each element finding must be an object with element_code, outcome and "
                    "value_text.",
                    "element_findings",
                )
            code = item.get("element_code")
            outcome = item.get("outcome")
            value_text = item.get("value_text")
            if code not in ELEMENT_CODES:
                return None, _err(
                    "INVALID_ELEMENT_CODE",
                    f"Unknown element_code {code!r}; use one of "
                    f"{', '.join(ELEMENT_CODES)}.",
                    "element_code",
                )
            if outcome not in ELEMENT_OUTCOMES:
                return None, _err(
                    "INVALID_ELEMENT_OUTCOME",
                    f"Unknown outcome {outcome!r}; use one of {', '.join(ELEMENT_OUTCOMES)}.",
                    "outcome",
                )
            if value_text is not None and not isinstance(value_text, str):
                return None, _err(
                    "INVALID_ELEMENT_VALUE",
                    "value_text must be a string or null.",
                    "value_text",
                )
            findings.append(
                ElementFinding(
                    element_code=code, outcome=outcome, value_text=value_text
                )
            )
        return findings, None

    def _check_documented_values(
        self,
        found_pages: Dict[str, int],
        documented_provider_name,
        documented_service_date,
        documented_billed_amount_usd,
        documented_patient_responsibility_usd,
        documented_card_payment_usd,
    ) -> Optional[dict]:
        if documented_provider_name is not None:
            if not isinstance(documented_provider_name, str) or _is_blank(
                documented_provider_name
            ):
                return _err(
                    "INVALID_PROVIDER_NAME",
                    "documented_provider_name must be a non-blank string.",
                    "documented_provider_name",
                )
            if "PROVIDER_NAME" not in found_pages:
                return _err(
                    "DOCUMENTED_VALUE_UNSUPPORTED",
                    "documented_provider_name was supplied but PROVIDER_NAME is not FOUND on "
                    "a PRESENT_LEGIBLE page of this review.",
                    "documented_provider_name",
                )
        if documented_service_date is not None:
            parsed = _parse_calendar_date(documented_service_date)
            if parsed is None:
                return _err(
                    "INVALID_SERVICE_DATE",
                    "documented_service_date must be a YYYY-MM-DD calendar date.",
                    "documented_service_date",
                )
            if parsed > self._today():
                return _err(
                    "INVALID_SERVICE_DATE",
                    "documented_service_date is later than today's America/New_York date "
                    f"{self._today().isoformat()}.",
                    "documented_service_date",
                )
            if "SERVICE_DATE" not in found_pages:
                return _err(
                    "DOCUMENTED_VALUE_UNSUPPORTED",
                    "documented_service_date was supplied but SERVICE_DATE is not FOUND on "
                    "a PRESENT_LEGIBLE page of this review.",
                    "documented_service_date",
                )
        for field_name, value, element_code in (
            ("documented_billed_amount_usd", documented_billed_amount_usd, "BILLED_AMOUNT"),
            (
                "documented_patient_responsibility_usd",
                documented_patient_responsibility_usd,
                "PATIENT_RESPONSIBILITY",
            ),
            ("documented_card_payment_usd", documented_card_payment_usd, None),
        ):
            if value is None:
                continue
            amount = _money(value)
            if amount is None or amount <= 0:
                return _err(
                    "INVALID_AMOUNT",
                    f"{field_name} must be a positive USD amount with at most 2 decimal "
                    f"places.",
                    field_name,
                )
            if element_code is not None and element_code not in found_pages:
                return _err(
                    "DOCUMENTED_VALUE_UNSUPPORTED",
                    f"{field_name} was supplied but {element_code} is not FOUND on a "
                    f"PRESENT_LEGIBLE page of this review.",
                    field_name,
                )
        return None

    def _commit(self) -> None:
        self.config = MainModel.model_validate(self.config.model_dump())

    @contextmanager
    def _atomic(self):
        snapshot = self.config.model_dump()
        try:
            yield
            self._commit()
        except Exception:
            self.config = MainModel.model_validate(snapshot)
            raise

    # ------------------------------------------------------------------
    # Reference and discovery
    # ------------------------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed code catalogs, file constraints and office clock context.

        Returns the document type, element, page outcome, rejection, void and replacement
        codes, the supported content types, the 15 MiB upload ceiling and the SHA-256
        algorithm note, plus the current instant, the America/New_York local date and time,
        office hours and the plan-year window. It reports no coverage, claim state, card or
        payment facts, which other desks own.
        """
        local = self._local_now()
        return {
            "current_time": self.config.current_time,
            "local_date": local.date().isoformat(),
            "local_time": local.strftime("%H:%M"),
            "time_zone": self.config.time_zone,
            "office_hours": "08:00-17:00 Mon-Fri",
            "plan_year": self.config.plan_year,
            "plan_year_window": {"start": "2026-01-01", "end": "2026-12-31"},
            "document_type_codes": list(DOCUMENT_TYPE_CODES),
            "element_codes": [
                {"element_code": code, "required": code in REQUIRED_ELEMENT_CODES}
                for code in ELEMENT_CODES
            ],
            "element_outcomes": list(ELEMENT_OUTCOMES),
            "page_outcome_codes": list(PAGE_OUTCOME_CODES),
            "rejection_reason_codes": list(REJECTION_REASON_CODES),
            "void_reason_codes": list(VOID_REASON_CODES),
            "replacement_reason_codes": list(REPLACEMENT_REASON_CODES),
            "event_types": list(EVENT_TYPES),
            "supported_content_types": list(CONTENT_TYPE_CODES),
            "max_upload_bytes": _MAX_UPLOAD_BYTES,
            "checksum_algorithm": "SHA-256 (lowercase hex, 64 characters)",
        }

    @tool
    def list_receipt_documents(
        self,
        claim_reference: Optional[str] = None,
        employee_number: Optional[str] = None,
        status: Optional[str] = None,
        document_type_code: Optional[str] = None,
        service_date_from: Optional[str] = None,
        service_date_to: Optional[str] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        provider_name: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List receipt documents, newest received first, for discovery of a receipt reference.

        All filters are optional and combine with AND. service_date_from/service_date_to bound
        the claim's asserted service date inclusively as YYYY-MM-DD; received_from/received_to
        bound the received instant inclusively as ISO-8601; provider_name matches
        case-insensitively after trimming. Voided and rejected documents are included. The
        answer reports documentary facts only, never eligibility or substantiation.

        Args:
            claim_reference: ClaimDesk claim reference, e.g. CLM-2026-0714-2481.
            employee_number: Employee number quoted from the claim, e.g. "2481".
            status: PENDING_REVIEW, IN_REVIEW, ACCEPTED, REJECTED or VOID.
            document_type_code: ITEMIZED_STATEMENT, RECEIPT, EXPLANATION_OF_BENEFITS,
                SUPERBILL or CARD_RECEIPT.
            service_date_from: Earliest asserted service date, YYYY-MM-DD.
            service_date_to: Latest asserted service date, YYYY-MM-DD.
            received_from: Earliest received instant, ISO-8601, e.g. 2026-07-01T00:00:00Z.
            received_to: Latest received instant, ISO-8601.
            provider_name: Provider name to match case-insensitively after trimming.
            limit: Page size 1-100, default 25.
            offset: Rows to skip, default 0.

        Returns:
            items with each document's header summary and current version verdict, plus total,
            limit and offset for paging.
        """
        if status is not None and status not in (
            "PENDING_REVIEW",
            "IN_REVIEW",
            "ACCEPTED",
            "REJECTED",
            "VOID",
        ):
            return _err(
                "INVALID_FILTER", f"Unknown status {status!r}.", "status"
            )
        if document_type_code is not None and document_type_code not in DOCUMENT_TYPE_CODES:
            return _err(
                "INVALID_FILTER",
                f"Unknown document_type_code {document_type_code!r}.",
                "document_type_code",
            )
        bounds = {}
        for name, value in (
            ("service_date_from", service_date_from),
            ("service_date_to", service_date_to),
        ):
            if value is None:
                continue
            parsed = _parse_calendar_date(value)
            if parsed is None:
                return _err(
                    "INVALID_FILTER",
                    f"{name} must be a YYYY-MM-DD calendar date.",
                    name,
                )
            bounds[name] = parsed
        instants = {}
        for name, value in (
            ("received_from", received_from),
            ("received_to", received_to),
        ):
            if value is None:
                continue
            parsed = _parse_instant(value)
            if parsed is None:
                return _err(
                    "INVALID_FILTER",
                    f"{name} must be an ISO-8601 instant.",
                    name,
                )
            instants[name] = parsed
        for name, value in (("limit", limit), ("offset", offset)):
            if not _is_int(value):
                return _err("INVALID_FILTER", f"{name} must be an integer.", name)
        if limit < 1 or limit > 100:
            return _err("INVALID_FILTER", "limit must be 1-100.", "limit")
        if offset < 0:
            return _err("INVALID_FILTER", "offset must be zero or greater.", "offset")

        rows = []
        for doc in self.config.documents.values():
            if claim_reference is not None and doc.claim_reference != claim_reference:
                continue
            if employee_number is not None and doc.employee_number != employee_number:
                continue
            if status is not None and doc.status != status:
                continue
            if (
                document_type_code is not None
                and doc.document_type_code != document_type_code
            ):
                continue
            service = _parse_calendar_date(doc.service_date)
            if "service_date_from" in bounds and (
                service is None or service < bounds["service_date_from"]
            ):
                continue
            if "service_date_to" in bounds and (
                service is None or service > bounds["service_date_to"]
            ):
                continue
            received = _parse_instant(doc.received_at)
            if "received_from" in instants and (
                received is None or received < instants["received_from"]
            ):
                continue
            if "received_to" in instants and (
                received is None or received > instants["received_to"]
            ):
                continue
            if provider_name is not None and not _same_text(
                doc.provider_name, provider_name
            ):
                continue
            rows.append(doc)

        rows.sort(key=lambda d: (-_sorted_instants(d.received_at), d.receipt_reference))
        total = len(rows)
        window = rows[offset : offset + limit]
        return {
            "items": [self._summary_dict(doc) for doc in window],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_receipt_document(self, receipt_reference: str) -> dict:
        """Read one receipt document in full, including every version and page review revision.

        Args:
            receipt_reference: Registry reference such as RCPT-2026-0041, from
                list_receipt_documents or from a claim record.

        Returns:
            The document header, its versions oldest first with file identity and verdicts, all
            page review revisions with is_current marking the governing row, void and
            supersession links, and the current substantiation state for its claim.
        """
        if not _is_text(receipt_reference) or _is_blank(receipt_reference):
            return _err(
                "DOCUMENT_NOT_FOUND",
                "receipt_reference must be a non-blank string.",
                "receipt_reference",
            )
        doc = self.config.documents.get(receipt_reference)
        if doc is None:
            return _err(
                "DOCUMENT_NOT_FOUND",
                f"No receipt document {receipt_reference!r} is registered.",
                "receipt_reference",
            )
        return self._document_dict(doc)

    @tool
    def get_substantiation_read(
        self,
        claim_reference: str,
        pinned_receipt_reference: Optional[str] = None,
        pinned_version_number: Optional[int] = None,
    ) -> dict:
        """Answer whether a claim's billed amount is substantiated by an accepted document.

        A document qualifies only when it is ACCEPTED, its accepted version is integrity
        VERIFIED, and its documented provider and service date match the claim's. The single
        primary qualifying document's documented total is reported (never a sum); a different
        total yields PARTIALLY_SUBSTANTIATED with a signed variance. Nothing is mutated and no
        coverage, card or payout fact is asserted.

        Args:
            claim_reference: ClaimDesk claim reference, e.g. CLM-2026-0714-2481.
            pinned_receipt_reference: Optional receipt reference the claim has pinned; its
                standing is reported even when it no longer qualifies.
            pinned_version_number: Optional pinned version number; defaults to the accepted or
                current version.

        Returns:
            The outcome, substantiated amount and variance, the primary document and version,
            required element page locations, accepted documents, any uncleared rejection when the
            amount is not substantiated, pin_standing and evaluated_at.
        """
        if not _is_text(claim_reference) or _is_blank(claim_reference):
            return _err(
                "INVALID_CLAIM_REFERENCE",
                "claim_reference must be a non-blank string.",
                "claim_reference",
            )
        if pinned_receipt_reference is not None and (
            not _is_text(pinned_receipt_reference) or _is_blank(pinned_receipt_reference)
        ):
            return _err(
                "INVALID_PIN",
                "pinned_receipt_reference must be a non-blank string when supplied.",
                "pinned_receipt_reference",
            )
        if pinned_version_number is not None and not _is_int(pinned_version_number):
            return _err(
                "INVALID_PIN",
                "pinned_version_number must be an integer when supplied.",
                "pinned_version_number",
            )
        return self._substantiation(
            claim_reference.strip() if False else claim_reference,
            pinned_reference=pinned_receipt_reference,
            pinned_version_number=pinned_version_number,
        )

    @tool
    def list_document_events(
        self,
        receipt_reference: Optional[str] = None,
        claim_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Return the append-only audit trail for one document or every document on one claim.

        Exactly one of receipt_reference or claim_reference is required. Events are returned
        oldest first and are never edited or removed, including for voided documents.

        Args:
            receipt_reference: Document whose audit trail is returned; exclusive with
                claim_reference.
            claim_reference: Claim whose documents' audit events are returned; exclusive with
                receipt_reference.
            event_type: Optional filter: registered, integrity-verified, integrity-failed,
                reviewed, corrected, accepted, rejected, replaced, voided or superseded.
            limit: Page size 1-100, default 50.
            offset: Events to skip, default 0.

        Returns:
            items of audit events with event_id, receipt_reference, version_number, event_type,
            occurred_at, actor, correction fields and summary, plus total, limit and offset.
        """
        if (receipt_reference is None) == (claim_reference is None):
            return _err(
                "INVALID_FILTER",
                "Supply exactly one of receipt_reference or claim_reference.",
                "claim_reference",
            )
        if event_type is not None and event_type not in EVENT_TYPES:
            return _err(
                "INVALID_FILTER", f"Unknown event_type {event_type!r}.", "event_type"
            )
        for name, value in (("limit", limit), ("offset", offset)):
            if not _is_int(value):
                return _err("INVALID_FILTER", f"{name} must be an integer.", name)
        if limit < 1 or limit > 100:
            return _err("INVALID_FILTER", "limit must be 1-100.", "limit")
        if offset < 0:
            return _err("INVALID_FILTER", "offset must be zero or greater.", "offset")

        if receipt_reference is not None:
            if not _is_text(receipt_reference) or _is_blank(receipt_reference):
                return _err(
                    "DOCUMENT_NOT_FOUND",
                    "receipt_reference must be a non-blank string.",
                    "receipt_reference",
                )
            if receipt_reference not in self.config.documents:
                return _err(
                    "DOCUMENT_NOT_FOUND",
                    f"No receipt document {receipt_reference!r} is registered.",
                    "receipt_reference",
                )
            wanted = {receipt_reference}
        else:
            if not _is_text(claim_reference) or _is_blank(claim_reference):
                return _err(
                    "INVALID_FILTER",
                    "claim_reference must be a non-blank string.",
                    "claim_reference",
                )
            wanted = {d.receipt_reference for d in self._docs_of_claim(claim_reference)}

        rows = [
            event
            for event in self.config.events.values()
            if event.receipt_reference in wanted
            and (event_type is None or event.event_type == event_type)
        ]
        rows.sort(key=lambda e: (_event_number(e.event_id), e.event_id))
        total = len(rows)
        window = rows[offset : offset + limit]
        return {
            "items": [
                {
                    "event_id": e.event_id,
                    "receipt_reference": e.receipt_reference,
                    "version_number": e.version_number,
                    "event_type": e.event_type,
                    "occurred_at": e.occurred_at,
                    "actor": e.actor,
                    "field_name": e.field_name,
                    "previous_value": e.previous_value,
                    "new_value": e.new_value,
                    "summary": e.summary,
                }
                for e in window
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    # ------------------------------------------------------------------
    # Intake and integrity
    # ------------------------------------------------------------------

    def _claim_has_checksum(self, claim_reference: str, checksum: str) -> Optional[str]:
        for version in self.config.versions.values():
            if version.checksum_sha256 != checksum:
                continue
            doc = self.config.documents.get(version.receipt_reference)
            if doc is not None and doc.claim_reference == claim_reference:
                return doc.receipt_reference
        return None

    @tool
    def register_receipt_document(
        self,
        claim_reference: str,
        employee_number: str,
        plan_year: int,
        service_date: str,
        provider_name: str,
        claimed_billed_amount_usd: float,
        document_type_code: str,
        received_at: str,
        file_name: str,
        content_type: str,
        size_bytes: int,
        page_count: int,
        checksum_sha256: str,
    ) -> dict:
        """Register an upload that reached the office as version 1 of a new receipt document.

        Mints the stable receipt_reference a claim cites, with status PENDING_REVIEW, version 1
        SUBMITTED and integrity NOT_VERIFIED. Nothing is stored when any check refuses, and the
        same bytes for the same claim are refused as DUPLICATE_DOCUMENT naming the existing
        reference.

        Args:
            claim_reference: ClaimDesk claim reference, format CLM-YYYY-MMDD-NNNN, quoted
                opaquely and not validated against a claim master.
            employee_number: Employee number quoted from the claim, 4-8 digits, e.g. "2481".
            plan_year: Plan year quoted from the claim; only 2026 is accepted.
            service_date: The claim's asserted service date, YYYY-MM-DD America/New_York
                calendar date, not later than today and within 2026.
            provider_name: The claim's asserted provider, e.g. "Riverbend Urgent Care".
            claimed_billed_amount_usd: The amount the claim asserts it was billed, positive USD
                with at most 2 decimal places, e.g. 486.00.
            document_type_code: ITEMIZED_STATEMENT, RECEIPT, EXPLANATION_OF_BENEFITS,
                SUPERBILL or CARD_RECEIPT.
            received_at: ISO-8601 instant the upload reached the office, at or before
                current_time and not before the service date, e.g. 2026-07-14T13:20:00Z.
            file_name: Name of the uploaded file as received.
            content_type: application/pdf, image/jpeg, image/png or image/tiff.
            size_bytes: Upload size in bytes, 1 to 15728640 (15 MiB office ceiling).
            page_count: Pages in the file; this becomes the manifest every page of which must be
                reviewed before acceptance.
            checksum_sha256: Lowercase 64-character hex SHA-256 of the uploaded bytes.

        Returns:
            The created document with its versions array and an empty page_reviews array; cite
            receipt_reference in the claim and verify the file before reviewing pages.
        """
        if not _is_text(claim_reference) or not _CLAIM_RE.fullmatch(claim_reference):
            return _err(
                "INVALID_CLAIM_REFERENCE",
                "claim_reference must look like CLM-YYYY-MMDD-NNNN, e.g. CLM-2026-0714-2481.",
                "claim_reference",
            )
        if not _is_text(employee_number) or not _EMPLOYEE_RE.fullmatch(employee_number):
            return _err(
                "INVALID_EMPLOYEE_NUMBER",
                "employee_number must be 4 to 8 digits, e.g. \"2481\".",
                "employee_number",
            )
        if not _is_int(plan_year) or plan_year != self.config.plan_year:
            return _err(
                "OUTSIDE_PLAN_YEAR",
                f"plan_year must be {self.config.plan_year}.",
                "plan_year",
            )
        service = _parse_calendar_date(service_date)
        if service is None:
            return _err(
                "INVALID_SERVICE_DATE",
                "service_date must be a YYYY-MM-DD calendar date.",
                "service_date",
            )
        if not (date(2026, 1, 1) <= service <= date(2026, 12, 31)):
            return _err(
                "INVALID_SERVICE_DATE",
                "service_date must fall within plan year 2026-01-01..2026-12-31.",
                "service_date",
            )
        if service > self._today():
            return _err(
                "INVALID_SERVICE_DATE",
                f"service_date is later than today's America/New_York date "
                f"{self._today().isoformat()}.",
                "service_date",
            )
        if not _is_text(provider_name) or _is_blank(provider_name):
            return _err(
                "INVALID_PROVIDER_NAME",
                "provider_name must be a non-blank string.",
                "provider_name",
            )
        amount = _money(claimed_billed_amount_usd)
        if amount is None or amount <= 0:
            return _err(
                "INVALID_AMOUNT",
                "claimed_billed_amount_usd must be a positive USD amount with at most 2 "
                "decimal places.",
                "claimed_billed_amount_usd",
            )
        if document_type_code not in DOCUMENT_TYPE_CODES:
            return _err(
                "INVALID_DOCUMENT_TYPE",
                f"Unknown document_type_code {document_type_code!r}; use one of "
                f"{', '.join(DOCUMENT_TYPE_CODES)}.",
                "document_type_code",
            )
        received = _parse_instant(received_at)
        if received is None:
            return _err(
                "INVALID_RECEIVED_AT",
                "received_at must be an ISO-8601 instant, e.g. 2026-07-14T13:20:00Z.",
                "received_at",
            )
        if received > self._now():
            return _err(
                "INVALID_RECEIVED_AT",
                f"received_at {received_at!r} is after the current instant "
                f"{self.config.current_time!r}.",
                "received_at",
            )
        if received.date() < service:
            return _err(
                "INVALID_RECEIVED_AT",
                "received_at cannot precede the service date it documents.",
                "received_at",
            )
        if content_type not in CONTENT_TYPE_CODES:
            return _err(
                "UNSUPPORTED_CONTENT_TYPE",
                f"content_type must be one of {', '.join(CONTENT_TYPE_CODES)}.",
                "content_type",
            )
        if not _is_int(size_bytes) or size_bytes < 1:
            return _err(
                "FILE_TOO_LARGE",
                f"size_bytes must be an integer from 1 to {_MAX_UPLOAD_BYTES}.",
                "size_bytes",
            )
        if size_bytes > _MAX_UPLOAD_BYTES:
            return _err(
                "FILE_TOO_LARGE",
                f"size_bytes {size_bytes} exceeds the {_MAX_UPLOAD_BYTES}-byte (15 MiB) office "
                f"ceiling.",
                "size_bytes",
            )
        if not _is_int(page_count) or page_count < 1:
            return _err(
                "INVALID_PAGE_COUNT",
                "page_count must be an integer of at least 1.",
                "page_count",
            )
        if not _is_text(checksum_sha256) or not _CHECKSUM_RE.fullmatch(checksum_sha256):
            return _err(
                "INVALID_CHECKSUM",
                "checksum_sha256 must be 64 lowercase hex characters (SHA-256).",
                "checksum_sha256",
            )
        if not _is_text(file_name) or _is_blank(file_name):
            return _err(
                "INVALID_FILE_NAME",
                "file_name must be a non-blank string.",
                "file_name",
            )
        existing = self._claim_has_checksum(claim_reference, checksum_sha256)
        if existing is not None:
            return _err(
                "DUPLICATE_DOCUMENT",
                f"These bytes are already registered for claim {claim_reference} as "
                f"{existing}.",
                "checksum_sha256",
            )

        with self._atomic():
            receipt_reference = self._mint_receipt_reference()
            now_text = self._now_text()
            self.config.documents[receipt_reference] = ReceiptDocument(
                receipt_reference=receipt_reference,
                claim_reference=claim_reference,
                employee_number=employee_number,
                plan_year=plan_year,
                service_date=service_date,
                provider_name=provider_name,
                claimed_billed_amount_usd=float(amount),
                document_type_code=document_type_code,
                status="PENDING_REVIEW",
                current_version_number=1,
                received_at=received_at,
                created_at=now_text,
                updated_at=now_text,
            )
            self.config.versions[_version_id(receipt_reference, 1)] = DocumentVersion(
                version_id=_version_id(receipt_reference, 1),
                version_number=1,
                receipt_reference=receipt_reference,
                file_name=file_name,
                content_type=content_type,
                size_bytes=size_bytes,
                page_count=page_count,
                checksum_sha256=checksum_sha256,
                integrity_status="NOT_VERIFIED",
                version_status="SUBMITTED",
                received_at=received_at,
            )
            self._append_event(
                receipt_reference,
                1,
                "registered",
                f"Version 1 registered against claim {claim_reference}; {page_count} pages, "
                f"{size_bytes} bytes.",
            )
            payload = self._document_dict(self.config.documents[receipt_reference])
            payload.pop("substantiation", None)
            return payload

    @tool
    def verify_document_file(
        self,
        receipt_reference: str,
        version_number: int,
        recomputed_checksum_sha256: Optional[str] = None,
    ) -> dict:
        """Check that a version's stored bytes still hash to the checksum recorded at intake.

        Sets integrity_status VERIFIED when the digests agree and FAILED when they differ, and
        records the observation. A FAILED version can never be accepted; attach the correct
        bytes with replace_document_version. Void or superseded versions may still be verified
        for audit.

        Args:
            receipt_reference: Document whose stored file is being verified, e.g.
                RCPT-2026-0041.
            version_number: Version to verify, from get_receipt_document.
            recomputed_checksum_sha256: Optional lowercase 64-character hex SHA-256 produced by
                the office hashing utility; when omitted the simulator re-hashes its stored copy
                of the recorded bytes.

        Returns:
            receipt_reference, the document status and the version readback with its integrity
            fields and verdict; acceptance is possible only after VERIFIED.
        """
        if not _is_text(receipt_reference) or _is_blank(receipt_reference):
            return _err(
                "DOCUMENT_NOT_FOUND",
                "receipt_reference must be a non-blank string.",
                "receipt_reference",
            )
        doc = self.config.documents.get(receipt_reference)
        if doc is None:
            return _err(
                "DOCUMENT_NOT_FOUND",
                f"No receipt document {receipt_reference!r} is registered.",
                "receipt_reference",
            )
        if not _is_int(version_number):
            return _err(
                "VERSION_NOT_FOUND", "version_number must be an integer.", "version_number"
            )
        version = self._version(receipt_reference, version_number)
        if version is None:
            return _err(
                "VERSION_NOT_FOUND",
                f"{receipt_reference} has no version {version_number}.",
                "version_number",
            )
        if recomputed_checksum_sha256 is None:
            observed = version.checksum_sha256
        else:
            if not _is_text(recomputed_checksum_sha256) or not _CHECKSUM_RE.fullmatch(
                recomputed_checksum_sha256
            ):
                return _err(
                    "INVALID_CHECKSUM",
                    "recomputed_checksum_sha256 must be 64 lowercase hex characters "
                    "(SHA-256).",
                    "recomputed_checksum_sha256",
                )
            observed = recomputed_checksum_sha256

        with self._atomic():
            live = self._version(receipt_reference, version_number)
            previous = live.integrity_status
            now_text = self._now_text()
            live.integrity_verified_at = now_text
            live.integrity_verified_checksum_sha256 = observed
            if observed == live.checksum_sha256:
                live.integrity_status = "VERIFIED"
                live.integrity_note = None
                event_type = "integrity-verified"
                summary = "Stored bytes re-hash to the recorded SHA-256."
            else:
                live.integrity_status = "FAILED"
                live.integrity_note = (
                    f"Observed SHA-256 {observed} does not match the recorded "
                    f"{live.checksum_sha256}; attach the correct bytes as a replacement "
                    f"version."
                )
                event_type = "integrity-failed"
                summary = (
                    f"Stored bytes hash to {observed}, not the recorded "
                    f"{live.checksum_sha256}."
                )
            live_doc = self.config.documents[receipt_reference]
            live_doc.updated_at = now_text
            self._append_event(
                receipt_reference,
                version_number,
                event_type,
                summary,
                field_name="integrity_status",
                previous_value=previous,
                new_value=live.integrity_status,
            )
            return {
                "receipt_reference": receipt_reference,
                "status": live_doc.status,
                "version": self._version_dict(live),
            }

    # ------------------------------------------------------------------
    # Page-level review
    # ------------------------------------------------------------------

    def _normalize_pages(self, pages, page_count: int) -> tuple:
        if not isinstance(pages, list):
            return None, _err(
                "PAGE_MANIFEST_INCOMPLETE",
                f"pages must be an array with one entry per declared page (1..{page_count}).",
                "pages",
            )
        rows = []
        seen = {}
        for item in pages:
            if not isinstance(item, dict):
                return None, _err(
                    "PAGE_MANIFEST_INCOMPLETE",
                    "Each page entry must be an object.",
                    "pages",
                )
            number = item.get("page_number")
            if not _is_int(number) or number < 1 or number > page_count:
                return None, _err(
                    "INVALID_PAGE_NUMBER",
                    f"page_number must be an integer in 1..{page_count}.",
                    "page_number",
                )
            if number in seen:
                return None, _err(
                    "INVALID_PAGE_NUMBER",
                    f"page {number} appears more than once in this batch.",
                    "page_number",
                )
            outcome = item.get("page_outcome_code")
            if outcome not in PAGE_OUTCOME_CODES:
                return None, _err(
                    "INVALID_PAGE_OUTCOME",
                    f"Unknown page_outcome_code {outcome!r}; use one of "
                    f"{', '.join(PAGE_OUTCOME_CODES)}.",
                    "page_outcome_code",
                )
            label = item.get("stated_page_label")
            if label is not None and not isinstance(label, str):
                return None, _err(
                    "INVALID_PAGE_LABEL",
                    "stated_page_label must be a string or null.",
                    "stated_page_label",
                )
            note = item.get("note")
            if note is not None and not isinstance(note, str):
                return None, _err(
                    "INVALID_PAGE_NOTE", "note must be a string or null.", "note"
                )
            raw_findings = item.get("element_findings")
            if raw_findings is None:
                raw_findings = []
            findings, error = self._parse_findings(raw_findings)
            if error is not None:
                return None, error
            seen[number] = True
            rows.append(
                {
                    "page_number": number,
                    "stated_page_label": label,
                    "page_outcome_code": outcome,
                    "element_findings": findings,
                    "note": note,
                }
            )
        missing = [n for n in range(1, page_count + 1) if n not in seen]
        if missing:
            return None, _err(
                "PAGE_MANIFEST_INCOMPLETE",
                f"The manifest declares {page_count} pages; page {missing[0]} has no outcome.",
                "pages",
            )
        rows.sort(key=lambda r: r["page_number"])
        for row in rows:
            if row["page_outcome_code"] == "PRESENT_LEGIBLE":
                continue
            for finding in row["element_findings"]:
                if finding.outcome == "FOUND":
                    return None, _err(
                        "ELEMENT_NOT_ON_LEGIBLE_PAGE",
                        f"{finding.element_code} is marked FOUND on page "
                        f"{row['page_number']}, whose outcome is "
                        f"{row['page_outcome_code']}.",
                        "element_findings",
                    )
        return rows, None

    def _rows_as_input(self, rows: List[PageReview]) -> List[dict]:
        return [
            {
                "page_number": row.page_number,
                "stated_page_label": row.stated_page_label,
                "page_outcome_code": row.page_outcome_code,
                "element_findings": [
                    {
                        "element_code": f.element_code,
                        "outcome": f.outcome,
                        "value_text": f.value_text,
                    }
                    for f in row.element_findings
                ],
                "note": row.note,
            }
            for row in rows
        ]

    @tool
    def record_page_review(
        self,
        receipt_reference: str,
        version_number: int,
        pages: List[PageInput],
        documented_provider_name: Optional[str] = None,
        documented_service_date: Optional[str] = None,
        documented_billed_amount_usd: Optional[float] = None,
        documented_patient_responsibility_usd: Optional[float] = None,
        documented_card_payment_usd: Optional[float] = None,
        reviewer_note: Optional[str] = None,
    ) -> dict:
        """Record the clerk's page-by-page reading of the current version of a document.

        The batch must cover every declared page exactly once. Findings anchor each element to
        the page it was read on, and documented header values are accepted only when the
        matching element is FOUND on a PRESENT_LEGIBLE page. A missing, blank, duplicated,
        wrong or illegible page is recorded here and refused later at acceptance.

        Args:
            receipt_reference: Document being reviewed, e.g. RCPT-2026-0041.
            version_number: Version being reviewed; must equal the document's current version.
            pages: One entry per declared page, 1..page_count, no gaps or repeats. Each entry
                takes page_number, stated_page_label (the document's own label such as
                "Page 2 of 2", or null), page_outcome_code (PRESENT_LEGIBLE,
                PRESENT_ILLEGIBLE, MISSING, BLANK, DUPLICATE or WRONG_DOCUMENT),
                element_findings (array of {element_code, outcome: FOUND|NOT_FOUND|UNREADABLE,
                value_text}) and note (or null).
            documented_provider_name: Provider name read off the document; requires
                PROVIDER_NAME FOUND on a legible page.
            documented_service_date: Date of service shown on the document, YYYY-MM-DD; not
                later than today.
            documented_billed_amount_usd: Billed total shown on the document, positive USD with
                at most 2 decimal places; requires BILLED_AMOUNT FOUND on a legible page.
            documented_patient_responsibility_usd: Optional patient-responsibility amount
                printed on the statement.
            documented_card_payment_usd: Optional card payment amount printed on the statement;
                informational only.
            reviewer_note: Clerk's overall note on this version.

        Returns:
            receipt_reference, the document status IN_REVIEW, the version readback with its
            documented values, and every page review row; accept or reject next.
        """
        if not _is_text(receipt_reference) or _is_blank(receipt_reference):
            return _err(
                "DOCUMENT_NOT_FOUND",
                "receipt_reference must be a non-blank string.",
                "receipt_reference",
            )
        doc = self.config.documents.get(receipt_reference)
        if doc is None:
            return _err(
                "DOCUMENT_NOT_FOUND",
                f"No receipt document {receipt_reference!r} is registered.",
                "receipt_reference",
            )
        if not _is_int(version_number):
            return _err(
                "VERSION_NOT_FOUND", "version_number must be an integer.", "version_number"
            )
        version = self._version(receipt_reference, version_number)
        if version is None:
            return _err(
                "VERSION_NOT_FOUND",
                f"{receipt_reference} has no version {version_number}.",
                "version_number",
            )
        if version_number != doc.current_version_number:
            return _err(
                "VERSION_NOT_CURRENT",
                f"{receipt_reference} version {version_number} is not the current version "
                f"{doc.current_version_number}.",
                "version_number",
            )
        if doc.status == "VOID" or version.version_status in (
            "ACCEPTED",
            "SUPERSEDED",
            "WITHDRAWN",
        ):
            return _err(
                "VERSION_NOT_REVIEWABLE",
                f"{receipt_reference} version {version_number} is {version.version_status} "
                f"on a {doc.status} document and cannot be reviewed again.",
                "version_number",
            )
        existing = self._current_pages(receipt_reference, version_number)
        if len(existing) >= version.page_count:
            return _err(
                "PAGE_REVIEW_EXISTS",
                f"{receipt_reference} version {version_number} already carries a complete page "
                f"review; use correct_page_review to repair a row.",
                "version_number",
            )
        rows, error = self._normalize_pages(pages, version.page_count)
        if error is not None:
            return error
        found_pages = self._found_pages(rows)
        error = self._check_documented_values(
            found_pages,
            documented_provider_name,
            documented_service_date,
            documented_billed_amount_usd,
            documented_patient_responsibility_usd,
            documented_card_payment_usd,
        )
        if error is not None:
            return error
        if reviewer_note is not None and not isinstance(reviewer_note, str):
            return _err(
                "INVALID_REVIEWER_NOTE",
                "reviewer_note must be a string when supplied.",
                "reviewer_note",
            )

        with self._atomic():
            live_doc = self.config.documents[receipt_reference]
            live = self._version(receipt_reference, version_number)
            now_text = self._now_text()
            for row in rows:
                row_id = _page_review_id(
                    receipt_reference, version_number, row["page_number"], 1
                )
                self.config.page_reviews[row_id] = PageReview(
                    page_review_id=row_id,
                    receipt_reference=receipt_reference,
                    version_number=version_number,
                    page_number=row["page_number"],
                    stated_page_label=row["stated_page_label"],
                    page_outcome_code=row["page_outcome_code"],
                    element_findings=row["element_findings"],
                    note=row["note"],
                    reviewed_at=now_text,
                    reviewed_by=_ACTOR,
                    revision_number=1,
                    is_current=True,
                )
            live.documented_provider_name = documented_provider_name
            live.documented_service_date = documented_service_date
            live.documented_billed_amount_usd = (
                None
                if documented_billed_amount_usd is None
                else float(_money(documented_billed_amount_usd))
            )
            live.documented_patient_responsibility_usd = (
                None
                if documented_patient_responsibility_usd is None
                else float(_money(documented_patient_responsibility_usd))
            )
            live.documented_card_payment_usd = (
                None
                if documented_card_payment_usd is None
                else float(_money(documented_card_payment_usd))
            )
            live.version_status = "IN_REVIEW"
            live.reviewed_at = now_text
            if reviewer_note is not None:
                live.reviewer_note = reviewer_note
            live_doc.status = "IN_REVIEW"
            live_doc.updated_at = now_text
            self._append_event(
                receipt_reference,
                version_number,
                "reviewed",
                f"{len(rows)} page(s) reviewed on version {version_number}; "
                f"{len(found_pages)} element(s) located on legible pages.",
            )
            return {
                "receipt_reference": receipt_reference,
                "status": live_doc.status,
                "current_version_number": live_doc.current_version_number,
                "version": self._version_dict(live),
                "page_reviews": [
                    self._page_dict(r)
                    for r in self._page_rows(receipt_reference, version_number)
                ],
            }

    @tool
    def correct_page_review(
        self,
        receipt_reference: str,
        version_number: int,
        page_number: int,
        correction_reason: str,
        page_outcome_code: Optional[str] = None,
        element_findings: Optional[List[FindingInput]] = None,
        note: Optional[str] = None,
        documented_provider_name: Optional[str] = None,
        documented_service_date: Optional[str] = None,
        documented_billed_amount_usd: Optional[float] = None,
        documented_patient_responsibility_usd: Optional[float] = None,
        documented_card_payment_usd: Optional[float] = None,
    ) -> dict:
        """Supersede one page review row with a corrected outcome, findings or documented value.

        The prior revision stays readable with is_current false. The verdict reopens to
        IN_REVIEW, any acceptance of that version is withdrawn, and a retained rejection for the
        version is marked cleared; the clerk must accept or reject again.

        Args:
            receipt_reference: Document holding the page row being corrected.
            version_number: Version the page row belongs to.
            page_number: Page whose row is superseded, 1..page_count.
            correction_reason: Mandatory explanation of the mis-key.
            page_outcome_code: Corrected outcome; omitted means the previous outcome stands.
            element_findings: Corrected findings for this page; omitted means the previous
                findings stand.
            note: Corrected per-page note; omitted means the previous note stands.
            documented_provider_name: Corrected provider name read off the document.
            documented_service_date: Corrected documented date of service, YYYY-MM-DD.
            documented_billed_amount_usd: Corrected documented billed total, positive USD.
            documented_patient_responsibility_usd: Corrected optional patient-responsibility
                amount.
            documented_card_payment_usd: Corrected optional card payment amount.

        Returns:
            receipt_reference, the reopened document status, accepted fields now cleared, the
            retained rejection, the version readback and every page review revision.
        """
        if not _is_text(receipt_reference) or _is_blank(receipt_reference):
            return _err(
                "DOCUMENT_NOT_FOUND",
                "receipt_reference must be a non-blank string.",
                "receipt_reference",
            )
        doc = self.config.documents.get(receipt_reference)
        if doc is None:
            return _err(
                "DOCUMENT_NOT_FOUND",
                f"No receipt document {receipt_reference!r} is registered.",
                "receipt_reference",
            )
        if not _is_int(version_number):
            return _err(
                "VERSION_NOT_FOUND", "version_number must be an integer.", "version_number"
            )
        version = self._version(receipt_reference, version_number)
        if version is None:
            return _err(
                "VERSION_NOT_FOUND",
                f"{receipt_reference} has no version {version_number}.",
                "version_number",
            )
        if doc.status == "VOID" or version.version_status == "SUPERSEDED":
            return _err(
                "CORRECTION_NOT_ALLOWED",
                f"{receipt_reference} is {doc.status} and version {version_number} is "
                f"{version.version_status}; a voided or superseded version cannot be "
                f"corrected. Register a new document or attach a replacement version.",
                "receipt_reference",
            )
        if not _is_int(page_number) or page_number < 1 or page_number > version.page_count:
            return _err(
                "INVALID_PAGE_NUMBER",
                f"page_number must be an integer in 1..{version.page_count}.",
                "page_number",
            )
        if not _is_text(correction_reason) or _is_blank(correction_reason):
            return _err(
                "CORRECTION_REASON_REQUIRED",
                "correction_reason must explain what was mis-keyed.",
                "correction_reason",
            )
        current = self._current_pages(receipt_reference, version_number)
        prior = current.get(page_number)
        if prior is None:
            return _err(
                "PAGE_REVIEW_MISSING",
                f"{receipt_reference} version {version_number} has no page review for page "
                f"{page_number}; record the page review first.",
                "page_number",
            )

        outcome = (
            prior.page_outcome_code if page_outcome_code is None else page_outcome_code
        )
        if outcome not in PAGE_OUTCOME_CODES:
            return _err(
                "INVALID_PAGE_OUTCOME",
                f"Unknown page_outcome_code {page_outcome_code!r}; use one of "
                f"{', '.join(PAGE_OUTCOME_CODES)}.",
                "page_outcome_code",
            )
        if element_findings is None:
            findings = list(prior.element_findings)
        else:
            findings, error = self._parse_findings(element_findings)
            if error is not None:
                return error
        new_note = prior.note if note is None else note
        if new_note is not None and not isinstance(new_note, str):
            return _err("INVALID_PAGE_NOTE", "note must be a string or null.", "note")
        corrected_row = {
            "page_number": page_number,
            "stated_page_label": prior.stated_page_label,
            "page_outcome_code": outcome,
            "element_findings": findings,
            "note": new_note,
        }
        merged_rows = []
        for number in sorted(current):
            if number == page_number:
                merged_rows.append(corrected_row)
            else:
                merged_rows.append(
                    {
                        "page_number": number,
                        "stated_page_label": current[number].stated_page_label,
                        "page_outcome_code": current[number].page_outcome_code,
                        "element_findings": list(current[number].element_findings),
                        "note": current[number].note,
                    }
                )
        for row in merged_rows:
            if row["page_outcome_code"] == "PRESENT_LEGIBLE":
                continue
            for finding in row["element_findings"]:
                if finding.outcome == "FOUND":
                    return _err(
                        "ELEMENT_NOT_ON_LEGIBLE_PAGE",
                        f"{finding.element_code} would be FOUND on page {row['page_number']} "
                        f"whose outcome is {row['page_outcome_code']}.",
                        "element_findings",
                    )
        found_pages = self._found_pages(merged_rows)
        error = self._check_documented_values(
            found_pages,
            documented_provider_name,
            documented_service_date,
            documented_billed_amount_usd,
            documented_patient_responsibility_usd,
            documented_card_payment_usd,
        )
        if error is not None:
            return error

        with self._atomic():
            live_doc = self.config.documents[receipt_reference]
            live = self._version(receipt_reference, version_number)
            now_text = self._now_text()
            prior_live = self._current_pages(receipt_reference, version_number)[page_number]
            prior_live.is_current = False
            prior_live.corrected_at = now_text
            prior_live.correction_reason = correction_reason
            revision = prior_live.revision_number + 1
            row_id = _page_review_id(
                receipt_reference, version_number, page_number, revision
            )
            self.config.page_reviews[row_id] = PageReview(
                page_review_id=row_id,
                receipt_reference=receipt_reference,
                version_number=version_number,
                page_number=page_number,
                stated_page_label=prior_live.stated_page_label,
                page_outcome_code=outcome,
                element_findings=findings,
                note=new_note,
                reviewed_at=now_text,
                reviewed_by=_ACTOR,
                revision_number=revision,
                is_current=True,
                corrected_at=now_text,
                correction_reason=correction_reason,
            )
            previous_values = []
            if documented_provider_name is not None:
                previous_values.append(
                    ("documented_provider_name", live.documented_provider_name)
                )
                live.documented_provider_name = documented_provider_name
            if documented_service_date is not None:
                previous_values.append(
                    ("documented_service_date", live.documented_service_date)
                )
                live.documented_service_date = documented_service_date
            if documented_billed_amount_usd is not None:
                previous_values.append(
                    (
                        "documented_billed_amount_usd",
                        live.documented_billed_amount_usd,
                    )
                )
                live.documented_billed_amount_usd = float(
                    _money(documented_billed_amount_usd)
                )
            if documented_patient_responsibility_usd is not None:
                live.documented_patient_responsibility_usd = float(
                    _money(documented_patient_responsibility_usd)
                )
            if documented_card_payment_usd is not None:
                live.documented_card_payment_usd = float(_money(documented_card_payment_usd))
            for field_name, element_code in (
                ("documented_provider_name", "PROVIDER_NAME"),
                ("documented_service_date", "SERVICE_DATE"),
                ("documented_billed_amount_usd", "BILLED_AMOUNT"),
                ("documented_patient_responsibility_usd", "PATIENT_RESPONSIBILITY"),
            ):
                if getattr(live, field_name) is not None and element_code not in found_pages:
                    setattr(live, field_name, None)
            if live.version_status == "ACCEPTED":
                live_doc.accepted_version_number = None
                live_doc.accepted_at = None
            live.version_status = "IN_REVIEW"
            live.reviewed_at = now_text
            if live_doc.status != "VOID":
                live_doc.status = "IN_REVIEW"
            if live_doc.last_rejection is not None and \
                    live_doc.last_rejection.version_number == version_number and \
                    live_doc.last_rejection.cleared_at is None:
                live_doc.last_rejection.cleared_at = now_text
            live_doc.updated_at = now_text
            self._append_event(
                receipt_reference,
                version_number,
                "corrected",
                f"Page {page_number} revision {revision} recorded: {correction_reason}",
                field_name="page_outcome_code",
                previous_value=prior.page_outcome_code,
                new_value=outcome,
            )
            return {
                "receipt_reference": receipt_reference,
                "status": live_doc.status,
                "accepted_version_number": live_doc.accepted_version_number,
                "accepted_at": live_doc.accepted_at,
                "last_rejection": self._header_dict(live_doc)["last_rejection"],
                "version": self._version_dict(live),
                "page_reviews": [
                    self._page_dict(r)
                    for r in self._page_rows(receipt_reference, version_number)
                ],
            }

    # ------------------------------------------------------------------
    # Verdicts
    # ------------------------------------------------------------------

    @tool
    def accept_document_version(
        self,
        receipt_reference: str,
        version_number: int,
        reviewer_note: Optional[str] = None,
    ) -> dict:
        """Accept the current version, minting the substantiated receipt basis a claim pins.

        Acceptance requires the current version, a complete page review, a VERIFIED file, the
        three required elements FOUND on legible pages, and a documented provider and service
        date matching the claim. A documented billed total that differs from the claim is kept
        and surfaces as a signed variance rather than a refusal.

        Args:
            receipt_reference: Document whose current version is being accepted.
            version_number: Current version number to accept, from get_receipt_document.
            reviewer_note: Optional clerk note stored on the version.

        Returns:
            receipt_reference, status ACCEPTED, the accepted version and instant, the version
            readback and the recomputed substantiation for the claim.
        """
        if not _is_text(receipt_reference) or _is_blank(receipt_reference):
            return _err(
                "DOCUMENT_NOT_FOUND",
                "receipt_reference must be a non-blank string.",
                "receipt_reference",
            )
        doc = self.config.documents.get(receipt_reference)
        if doc is None:
            return _err(
                "DOCUMENT_NOT_FOUND",
                f"No receipt document {receipt_reference!r} is registered.",
                "receipt_reference",
            )
        if not _is_int(version_number):
            return _err(
                "VERSION_NOT_FOUND", "version_number must be an integer.", "version_number"
            )
        version = self._version(receipt_reference, version_number)
        if version is None:
            return _err(
                "VERSION_NOT_FOUND",
                f"{receipt_reference} has no version {version_number}.",
                "version_number",
            )
        if doc.status == "VOID":
            return _err(
                "DOCUMENT_VOID",
                f"{receipt_reference} is VOID and cannot substantiate anything. Register a new "
                f"document instead.",
                "receipt_reference",
            )
        if version_number != doc.current_version_number:
            return _err(
                "VERSION_NOT_CURRENT",
                f"{receipt_reference} version {version_number} is not the current version "
                f"{doc.current_version_number}.",
                "version_number",
            )
        if version.version_status in ("SUPERSEDED", "ACCEPTED", "WITHDRAWN"):
            return _err(
                "VERSION_NOT_ACCEPTABLE",
                f"{receipt_reference} version {version_number} is {version.version_status} and "
                f"cannot be accepted.",
                "version_number",
            )
        if version.integrity_status == "NOT_VERIFIED":
            return _err(
                "INTEGRITY_NOT_VERIFIED",
                f"{receipt_reference} version {version_number} has not been verified; call "
                f"verify_document_file first.",
                "version_number",
            )
        if version.integrity_status == "FAILED":
            return _err(
                "INTEGRITY_FAILED",
                f"{receipt_reference} version {version_number} failed its integrity check; "
                f"attach the correct bytes with replace_document_version.",
                "version_number",
            )
        pages = self._current_pages(receipt_reference, version_number)
        if not pages:
            return _err(
                "PAGE_REVIEW_MISSING",
                f"{receipt_reference} version {version_number} has no page review; record the "
                f"pages before accepting.",
                "version_number",
            )
        missing = [n for n in range(1, version.page_count + 1) if n not in pages]
        if missing:
            return _err(
                "PAGE_MANIFEST_INCOMPLETE",
                f"The manifest declares {version.page_count} pages; page {missing[0]} has no "
                f"current review row.",
                "page_number",
            )
        for number in sorted(pages):
            row = pages[number]
            if row.page_outcome_code not in UNACCEPTABLE_PAGE_OUTCOMES:
                continue
            carries = any(
                f.element_code in REQUIRED_ELEMENT_CODES and f.outcome != "NOT_FOUND"
                for f in row.element_findings
            )
            if carries or row.page_outcome_code != "PRESENT_ILLEGIBLE":
                return _err(
                    "PAGE_NOT_ACCEPTABLE",
                    f"Page {number} of {receipt_reference} version {version_number} is "
                    f"{row.page_outcome_code} and cannot carry substantiation.",
                    "page_number",
                )
        for element in self._required_element_rows(version):
            if not element["located"]:
                return _err(
                    "REQUIRED_ELEMENT_NOT_FOUND",
                    f"{element['element_code']} was not found on any legible page of "
                    f"{receipt_reference} version {version_number}.",
                    "element_code",
                )
        if not _same_text(version.documented_provider_name, doc.provider_name):
            return _err(
                "PROVIDER_MISMATCH",
                f"The document shows provider {version.documented_provider_name!r} but the "
                f"claim asserts {doc.provider_name!r}; reject this document instead.",
                "documented_provider_name",
            )
        if version.documented_service_date != doc.service_date:
            return _err(
                "SERVICE_DATE_MISMATCH",
                f"The document shows service date {version.documented_service_date!r} but the "
                f"claim asserts {doc.service_date!r}; reject this document instead.",
                "documented_service_date",
            )
        if doc.document_type_code == "CARD_RECEIPT":
            return _err(
                "WRONG_DOCUMENT_TYPE",
                "A CARD_RECEIPT alone does not substantiate an expense; a provider-issued "
                "statement is required.",
                "document_type_code",
            )
        if reviewer_note is not None and not isinstance(reviewer_note, str):
            return _err(
                "INVALID_REVIEWER_NOTE",
                "reviewer_note must be a string when supplied.",
                "reviewer_note",
            )

        with self._atomic():
            live_doc = self.config.documents[receipt_reference]
            live = self._version(receipt_reference, version_number)
            now_text = self._now_text()
            earlier = live_doc.accepted_version_number
            if earlier is not None and earlier != version_number:
                previous_version = self._version(receipt_reference, earlier)
                if previous_version is not None and previous_version.version_status == "ACCEPTED":
                    previous_version.version_status = "SUPERSEDED"
                    self._append_event(
                        receipt_reference,
                        earlier,
                        "superseded",
                        f"Version {earlier} superseded by accepted version {version_number}.",
                    )
            live.version_status = "ACCEPTED"
            live.reviewed_at = live.reviewed_at or now_text
            if reviewer_note is not None:
                live.reviewer_note = reviewer_note
            live_doc.status = "ACCEPTED"
            live_doc.accepted_version_number = version_number
            live_doc.accepted_at = now_text
            if live_doc.last_rejection is not None and live_doc.last_rejection.cleared_at is None:
                live_doc.last_rejection.cleared_at = now_text
            live_doc.updated_at = now_text
            documented = live.documented_billed_amount_usd
            self._append_event(
                receipt_reference,
                version_number,
                "accepted",
                f"Version {version_number} accepted; receipt substantiates "
                f"{documented:.2f} USD.",
            )
            return {
                "receipt_reference": receipt_reference,
                "status": live_doc.status,
                "accepted_version_number": live_doc.accepted_version_number,
                "accepted_at": live_doc.accepted_at,
                "last_rejection": self._header_dict(live_doc)["last_rejection"],
                "version": self._version_dict(live),
                "substantiation": self._substantiation(live_doc.claim_reference),
            }

    @tool
    def reject_document_version(
        self,
        receipt_reference: str,
        version_number: int,
        reason_codes: List[str],
        note: str,
    ) -> dict:
        """Record a refusal verdict for the current version with catalog reasons and a note.

        The clerk must have recorded a page review first. Nothing is deleted: the file identity,
        checksum and page reviews stay readable and the reference still resolves. This registry
        computes no documents-due date, claim state or filing deadline; recovery is
        replace_document_version with the missing page or a legible rescan.

        Args:
            receipt_reference: Document being rejected.
            version_number: Current version being rejected.
            reason_codes: One to three of PAGE_MISSING, PAGE_ILLEGIBLE, AMOUNT_UNREADABLE,
                PROVIDER_MISMATCH, SERVICE_DATE_MISMATCH, NOT_PROVIDER_DOCUMENT,
                WRONG_DOCUMENT_TYPE, DUPLICATE_SUBMISSION, WRONG_CLAIM, CHECKSUM_MISMATCH.
            note: Explanation of the refusal, e.g. which page or total was unusable.

        Returns:
            receipt_reference, status REJECTED, the retained last_rejection with its reasons and
            instant, and the version readback.
        """
        if not _is_text(receipt_reference) or _is_blank(receipt_reference):
            return _err(
                "DOCUMENT_NOT_FOUND",
                "receipt_reference must be a non-blank string.",
                "receipt_reference",
            )
        doc = self.config.documents.get(receipt_reference)
        if doc is None:
            return _err(
                "DOCUMENT_NOT_FOUND",
                f"No receipt document {receipt_reference!r} is registered.",
                "receipt_reference",
            )
        if not _is_int(version_number):
            return _err(
                "VERSION_NOT_FOUND", "version_number must be an integer.", "version_number"
            )
        version = self._version(receipt_reference, version_number)
        if version is None:
            return _err(
                "VERSION_NOT_FOUND",
                f"{receipt_reference} has no version {version_number}.",
                "version_number",
            )
        if doc.status == "VOID":
            return _err(
                "DOCUMENT_VOID",
                f"{receipt_reference} is VOID; a voided document cannot be rejected.",
                "receipt_reference",
            )
        if version_number != doc.current_version_number:
            return _err(
                "VERSION_NOT_CURRENT",
                f"{receipt_reference} version {version_number} is not the current version "
                f"{doc.current_version_number}.",
                "version_number",
            )
        if version.version_status == "SUPERSEDED":
            return _err(
                "VERSION_NOT_REJECTABLE",
                f"{receipt_reference} version {version_number} is SUPERSEDED.",
                "version_number",
            )
        if version.version_status == "ACCEPTED":
            return _err(
                "VERSION_ALREADY_ACCEPTED",
                f"{receipt_reference} version {version_number} is already ACCEPTED; correct "
                f"the page review or attach a replacement version.",
                "version_number",
            )
        if not self._current_pages(receipt_reference, version_number):
            return _err(
                "PAGE_REVIEW_MISSING",
                f"{receipt_reference} version {version_number} has no page review; look at the "
                f"pages before rejecting.",
                "version_number",
            )
        if not isinstance(reason_codes, list) or not (1 <= len(reason_codes) <= 3):
            return _err(
                "INVALID_REASON_CODES",
                "Provide one to three reason codes from the document-review catalog.",
                "reason_codes",
            )
        cleaned = []
        for code in reason_codes:
            if not _is_text(code) or code not in REJECTION_REASON_CODES:
                return _err(
                    "INVALID_REASON_CODES",
                    f"Unknown reason code {code!r}; use one of "
                    f"{', '.join(REJECTION_REASON_CODES)}.",
                    "reason_codes",
                )
            if code not in cleaned:
                cleaned.append(code)
        if not _is_text(note) or _is_blank(note):
            return _err(
                "REJECTION_NOTE_REQUIRED",
                "note must explain the refusal.",
                "note",
            )

        with self._atomic():
            live_doc = self.config.documents[receipt_reference]
            live = self._version(receipt_reference, version_number)
            now_text = self._now_text()
            live.version_status = "REJECTED"
            live.reviewed_at = live.reviewed_at or now_text
            live_doc.status = "REJECTED"
            live_doc.accepted_version_number = None
            live_doc.accepted_at = None
            live_doc.last_rejection = LastRejection(
                version_number=version_number,
                reason_codes=cleaned,
                note=note,
                rejected_at=now_text,
            )
            live_doc.updated_at = now_text
            self._append_event(
                receipt_reference,
                version_number,
                "rejected",
                f"Version {version_number} rejected: {', '.join(cleaned)}. {note}",
            )
            return {
                "receipt_reference": receipt_reference,
                "status": live_doc.status,
                "current_version_number": live_doc.current_version_number,
                "accepted_version_number": live_doc.accepted_version_number,
                "last_rejection": self._header_dict(live_doc)["last_rejection"],
                "version": self._version_dict(live),
            }

    @tool
    def replace_document_version(
        self,
        receipt_reference: str,
        file_name: str,
        content_type: str,
        size_bytes: int,
        page_count: int,
        checksum_sha256: str,
        replacement_reason_code: str,
        replacement_note: Optional[str] = None,
        received_at: Optional[str] = None,
    ) -> dict:
        """Attach corrected or complete bytes as version n+1 of the same receipt reference.

        The current version becomes SUPERSEDED; its verdict, page reviews and checksum stay
        readable but never substantiate again. The document returns to PENDING_REVIEW with the
        accepted fields cleared and the rejection history retained, and the new version needs its
        own verification, page review and verdict.

        Args:
            receipt_reference: Document receiving the new version, e.g. RCPT-2026-0041.
            file_name: Name of the replacement file as received.
            content_type: application/pdf, image/jpeg, image/png or image/tiff.
            size_bytes: Replacement file size in bytes, 1 to 15728640.
            page_count: Pages in the replacement file; becomes its review manifest.
            checksum_sha256: Lowercase 64-character hex SHA-256; must differ from every other
                version of this claim.
            replacement_reason_code: MISSING_PAGE_SUPPLIED, ILLEGIBLE_RESCAN, TRUNCATED_FILE,
                WRONG_FILE_ATTACHED or CORRECTED_PROVIDER_STATEMENT.
            replacement_note: Explanation of why a new version is needed.
            received_at: ISO-8601 instant the replacement arrived, at or before current_time;
                defaults to current_time.

        Returns:
            The document readback with status PENDING_REVIEW, the new current version number,
            cleared accepted fields, the retained rejection and every version.
        """
        if not _is_text(receipt_reference) or _is_blank(receipt_reference):
            return _err(
                "DOCUMENT_NOT_FOUND",
                "receipt_reference must be a non-blank string.",
                "receipt_reference",
            )
        doc = self.config.documents.get(receipt_reference)
        if doc is None:
            return _err(
                "DOCUMENT_NOT_FOUND",
                f"No receipt document {receipt_reference!r} is registered.",
                "receipt_reference",
            )
        if doc.status == "VOID":
            return _err(
                "DOCUMENT_VOID",
                f"{receipt_reference} is VOID; register a new document instead of replacing a "
                f"version.",
                "receipt_reference",
            )
        if content_type not in CONTENT_TYPE_CODES:
            return _err(
                "UNSUPPORTED_CONTENT_TYPE",
                f"content_type must be one of {', '.join(CONTENT_TYPE_CODES)}.",
                "content_type",
            )
        if not _is_int(size_bytes) or size_bytes < 1 or size_bytes > _MAX_UPLOAD_BYTES:
            return _err(
                "FILE_TOO_LARGE",
                f"size_bytes must be an integer from 1 to {_MAX_UPLOAD_BYTES}.",
                "size_bytes",
            )
        if not _is_int(page_count) or page_count < 1:
            return _err(
                "INVALID_PAGE_COUNT",
                "page_count must be an integer of at least 1.",
                "page_count",
            )
        if not _is_text(checksum_sha256) or not _CHECKSUM_RE.fullmatch(checksum_sha256):
            return _err(
                "INVALID_CHECKSUM",
                "checksum_sha256 must be 64 lowercase hex characters (SHA-256).",
                "checksum_sha256",
            )
        if replacement_reason_code not in REPLACEMENT_REASON_CODES:
            return _err(
                "INVALID_REPLACEMENT_REASON",
                f"replacement_reason_code must be one of "
                f"{', '.join(REPLACEMENT_REASON_CODES)}.",
                "replacement_reason_code",
            )
        if not _is_text(file_name) or _is_blank(file_name):
            return _err(
                "INVALID_FILE_NAME",
                "file_name must be a non-blank string.",
                "file_name",
            )
        if replacement_note is not None and not isinstance(replacement_note, str):
            return _err(
                "INVALID_REPLACEMENT_NOTE",
                "replacement_note must be a string when supplied.",
                "replacement_note",
            )
        current = self._current_version(doc)
        if current is not None and current.checksum_sha256 == checksum_sha256:
            return _err(
                "CHECKSUM_UNCHANGED",
                f"These bytes match current version {current.version_number} of "
                f"{receipt_reference}; attach the corrected file.",
                "checksum_sha256",
            )
        existing = self._claim_has_checksum(doc.claim_reference, checksum_sha256)
        if existing is not None:
            return _err(
                "DUPLICATE_DOCUMENT",
                f"These bytes are already registered for claim {doc.claim_reference} as "
                f"{existing}.",
                "checksum_sha256",
            )
        if received_at is None:
            received_text = self._now_text()
        else:
            received = _parse_instant(received_at)
            if received is None:
                return _err(
                    "INVALID_RECEIVED_AT",
                    "received_at must be an ISO-8601 instant.",
                    "received_at",
                )
            if received > self._now():
                return _err(
                    "INVALID_RECEIVED_AT",
                    f"received_at {received_at!r} is after the current instant "
                    f"{self.config.current_time!r}.",
                    "received_at",
                )
            received_text = received_at

        with self._atomic():
            live_doc = self.config.documents[receipt_reference]
            previous = self._current_version(live_doc)
            now_text = self._now_text()
            next_number = live_doc.current_version_number + 1
            if previous is not None:
                previous.version_status = "SUPERSEDED"
                self._append_event(
                    receipt_reference,
                    previous.version_number,
                    "superseded",
                    f"Version {previous.version_number} superseded by replacement version "
                    f"{next_number}.",
                )
            self.config.versions[_version_id(receipt_reference, next_number)] = DocumentVersion(
                version_id=_version_id(receipt_reference, next_number),
                version_number=next_number,
                receipt_reference=receipt_reference,
                file_name=file_name,
                content_type=content_type,
                size_bytes=size_bytes,
                page_count=page_count,
                checksum_sha256=checksum_sha256,
                integrity_status="NOT_VERIFIED",
                version_status="SUBMITTED",
                received_at=received_text,
                replacement_reason_code=replacement_reason_code,
                replacement_note=replacement_note,
                supersedes_version_number=live_doc.current_version_number,
            )
            live_doc.current_version_number = next_number
            live_doc.status = "PENDING_REVIEW"
            live_doc.accepted_version_number = None
            live_doc.accepted_at = None
            live_doc.updated_at = now_text
            self._append_event(
                receipt_reference,
                next_number,
                "replaced",
                f"Version {next_number} attached ({replacement_reason_code}); {page_count} "
                f"pages, {size_bytes} bytes.",
            )
            return self._document_dict(self.config.documents[receipt_reference])

    @tool
    def void_receipt_document(
        self,
        receipt_reference: str,
        void_reason_code: str,
        note: str,
        superseded_by_receipt_reference: Optional[str] = None,
    ) -> dict:
        """Withdraw a whole document that must not be relied on, keeping its evidence readable.

        The reference still resolves, every version, checksum and page review stays readable, and
        nothing substantiates afterwards. A provider's corrected statement is registered as a new
        reference for the same claim and linked here with
        SUPERSEDED_BY_CORRECTED_STATEMENT.

        Args:
            receipt_reference: Document being voided, e.g. RCPT-2026-0041.
            void_reason_code: MISFILED_WRONG_CLAIM, WRONG_EMPLOYEE, DUPLICATE_DOCUMENT,
                SUPERSEDED_BY_CORRECTED_STATEMENT or WITHDRAWN_BY_EMPLOYEE.
            note: Explanation of the withdrawal.
            superseded_by_receipt_reference: For SUPERSEDED_BY_CORRECTED_STATEMENT, the already
                registered corrected statement for the same claim; ignored otherwise.

        Returns:
            The voided document readback with its void reason, note and instant, the successor
            link and every version now marked SUPERSEDED.
        """
        if not _is_text(receipt_reference) or _is_blank(receipt_reference):
            return _err(
                "DOCUMENT_NOT_FOUND",
                "receipt_reference must be a non-blank string.",
                "receipt_reference",
            )
        doc = self.config.documents.get(receipt_reference)
        if doc is None:
            return _err(
                "DOCUMENT_NOT_FOUND",
                f"No receipt document {receipt_reference!r} is registered.",
                "receipt_reference",
            )
        if doc.status == "VOID":
            return _err(
                "DOCUMENT_ALREADY_VOID",
                f"{receipt_reference} is already VOID as of {doc.voided_at}.",
                "receipt_reference",
            )
        if void_reason_code not in VOID_REASON_CODES:
            return _err(
                "INVALID_VOID_REASON",
                f"void_reason_code must be one of {', '.join(VOID_REASON_CODES)}.",
                "void_reason_code",
            )
        if not _is_text(note) or _is_blank(note):
            return _err(
                "VOID_NOTE_REQUIRED", "note must explain the withdrawal.", "note"
            )
        successor_reference = None
        if void_reason_code == "SUPERSEDED_BY_CORRECTED_STATEMENT":
            if superseded_by_receipt_reference is None:
                return _err(
                    "SUCCESSOR_REQUIRED",
                    "superseded_by_receipt_reference is required when voiding as "
                    "SUPERSEDED_BY_CORRECTED_STATEMENT; register the corrected statement first.",
                    "superseded_by_receipt_reference",
                )
            successor = self.config.documents.get(superseded_by_receipt_reference)
            if (
                successor is None
                or superseded_by_receipt_reference == receipt_reference
                or successor.claim_reference != doc.claim_reference
            ):
                return _err(
                    "INVALID_SUCCESSOR",
                    "superseded_by_receipt_reference must name a different registered document "
                    f"on claim {doc.claim_reference}.",
                    "superseded_by_receipt_reference",
                )
            successor_reference = superseded_by_receipt_reference

        with self._atomic():
            live_doc = self.config.documents[receipt_reference]
            now_text = self._now_text()
            previous_status = live_doc.status
            live_doc.status = "VOID"
            live_doc.void_reason_code = void_reason_code
            live_doc.void_note = note
            live_doc.voided_at = now_text
            if successor_reference is not None:
                live_doc.superseded_by_receipt_reference = successor_reference
            live_doc.updated_at = now_text
            for version in self._versions_of(receipt_reference):
                version.version_status = "SUPERSEDED"
            self._append_event(
                receipt_reference,
                None,
                "voided",
                f"Document voided: {void_reason_code}. {note}",
                field_name="status",
                previous_value=previous_status,
                new_value="VOID",
            )
            return self._document_dict(self.config.documents[receipt_reference])


DATABASE_SCHEMA = [
    LastRejection,
    ElementFinding,
    ReceiptDocument,
    DocumentVersion,
    PageReview,
    ReceiptEvent,
    MainModel,
]

TOOL_CLASS = ReceiptVault

