"""SourceIndex: the Arden Falls newsroom librarian's research library.

Search an indexed corpus of agency documents, public records, meeting transcripts and
prior coverage, open a specific result at a page/line or timecode anchor, record
verbatim quote checks, and supersede a reissued source so checks built on the old
revision become uncitable.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

try:  # pragma: no cover - tz database presence
    from zoneinfo import ZoneInfo

    LOCAL_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    LOCAL_TZ = timezone(timedelta(hours=-4))

DocumentKind = Literal[
    "utility_notice",
    "agency_report",
    "public_record",
    "meeting_transcript",
    "prior_coverage",
    "press_release",
]
Language = Literal["en", "es"]
TopicCode = Literal["eastside_water", "lead_service_lines", "public_health", "city_council"]
DocStatus = Literal["active", "retired"]
RevisionStatus = Literal["current", "superseded", "retired"]
CheckStatus = Literal["current", "stale", "replaced", "withdrawn", "retired"]
AnchorType = Literal["page_anchor", "timecode_range"]
SupersessionReason = Literal[
    "source_reissued", "source_corrected", "source_withdrawn_by_issuer", "wrong_file_indexed"
]
WithdrawalReason = Literal[
    "wording_mismatch",
    "wrong_anchor",
    "wrong_document",
    "duplicate_check",
    "source_no_longer_supports_claim",
]
CorrectionReason = Literal[
    "mis_keyed_anchor", "mis_keyed_wording", "wrong_peer_key", "claim_summary_clarified"
]
RetirementReason = Literal["wrong_file_indexed", "withdrawn_by_issuer", "not_a_public_record"]

DOCUMENT_KINDS = [
    "utility_notice",
    "agency_report",
    "public_record",
    "meeting_transcript",
    "prior_coverage",
    "press_release",
]
TOPIC_CODES = ["eastside_water", "lead_service_lines", "public_health", "city_council"]
SUPERSESSION_REASONS = [
    "source_reissued",
    "source_corrected",
    "source_withdrawn_by_issuer",
    "wrong_file_indexed",
]
WITHDRAWAL_REASONS = [
    "wording_mismatch",
    "wrong_anchor",
    "wrong_document",
    "duplicate_check",
    "source_no_longer_supports_claim",
]
CORRECTION_REASONS = [
    "mis_keyed_anchor",
    "mis_keyed_wording",
    "wrong_peer_key",
    "claim_summary_clarified",
]
RETIREMENT_REASONS = ["wrong_file_indexed", "withdrawn_by_issuer", "not_a_public_record"]
CHECK_STATUSES = ["current", "stale", "replaced", "withdrawn", "retired"]
CITABLE_BY_STATUS = {
    "current": True,
    "stale": False,
    "replaced": False,
    "withdrawn": False,
    "retired": False,
}
ANCHOR_TYPE_BY_KIND = {
    "utility_notice": "page_anchor",
    "agency_report": "page_anchor",
    "public_record": "page_anchor",
    "meeting_transcript": "timecode_range",
    "prior_coverage": "page_anchor",
    "press_release": "page_anchor",
}

REFERENCE_DATA = {
    "document_kind": DOCUMENT_KINDS,
    "anchor_type": ["page_anchor", "timecode_range"],
    "anchor_type_by_document_kind": ANCHOR_TYPE_BY_KIND,
    "document_status": ["active", "retired"],
    "revision_status": ["current", "superseded", "retired"],
    "check_status": CHECK_STATUSES,
    "citable_by_check_status": CITABLE_BY_STATUS,
    "supersession_reason_code": SUPERSESSION_REASONS,
    "withdrawal_reason_code": WITHDRAWAL_REASONS,
    "correction_reason_code": CORRECTION_REASONS,
    "retirement_reason_code": RETIREMENT_REASONS,
    "language": ["en", "es"],
    "topic_code": TOPIC_CODES,
}

AUTHORING_POLICY = {
    "seed": ["/documents", "/revisions", "/passages"],
    "advance": [],
    "protected": [
        "/open_events",
        "/documents/*/source_reference",
        "/revisions/*/revision_id",
        "/checks/*/quote_check_reference",
    ],
    "collections": {
        "/documents": {
            "key": "source_reference",
            "counter": "/source_seq",
            "counter_prefix": "SRC-",
        },
        "/revisions": {"key": "revision_id"},
        "/passages": {"key": "passage_key"},
        "/checks": {
            "key": "quote_check_reference",
            "counter": "/check_seq",
            "counter_prefix": "QC-",
        },
        "/open_events": {
            "key": "open_id",
            "counter": "/open_seq",
            "counter_prefix": "OPEN-",
        },
    },
}


class _Refusal(Exception):
    """Carries a public refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        payload: Dict[str, str] = {"code": code, "message": message}
        if field:
            payload["field"] = field
        self.payload = {"error": payload}


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return _Refusal(code, message, field).payload


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


_TIMECODE_RE = re.compile(r"^(\d{2}):([0-5]\d):([0-5]\d)\.(\d{3})$")
_QUOTE_TRANSLATION = {
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u2010": "-",
    "\u2011": "-",
}
_WHITESPACE_RE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    translated = text.translate(str.maketrans(_QUOTE_TRANSLATION))
    return _WHITESPACE_RE.sub(" ", translated).strip()


def _parse_timecode(value: object, field: str) -> int:
    if not isinstance(value, str):
        raise _Refusal("invalid_parameter", f"{field} must be a timecode string HH:MM:SS.mmm", field)
    match = _TIMECODE_RE.match(value)
    if not match:
        raise _Refusal("invalid_parameter", f"{field} must be HH:MM:SS.mmm", field)
    hours, minutes, seconds, millis = (int(part) for part in match.groups())
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


def _parse_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("invalid_parameter", f"{field} must be a calendar date YYYY-MM-DD", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal("invalid_parameter", f"{field} must be a calendar date YYYY-MM-DD", field)
    if parsed.isoformat() != value:
        raise _Refusal("invalid_parameter", f"{field} must be a calendar date YYYY-MM-DD", field)
    return parsed


def _parse_instant(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _paginate(items: List[dict], page: object, per_page: object) -> tuple:
    if not _is_int(page) or page < 1:
        raise _Refusal("invalid_parameter", "page must be an integer >= 1", "page")
    if not _is_int(per_page) or per_page < 1 or per_page > 50:
        raise _Refusal("invalid_parameter", "per_page must be between 1 and 50", "per_page")
    total = len(items)
    total_pages = (total + per_page - 1) // per_page if total else 0
    start = (page - 1) * per_page
    return items[start : start + per_page], {
        "page": page,
        "per_page": per_page,
        "total": total,
        "total_pages": total_pages,
    }


class PageAnchor(BaseModel):
    page: int = Field(..., ge=1, description="1-based page number.")
    line_start: int = Field(..., ge=1, description="First line of the anchor on that page.")
    line_end: int = Field(..., ge=1, description="Last line of the anchor on that page.")


class TimecodeRange(BaseModel):
    start: str = Field(..., description="Start offset HH:MM:SS.mmm.")
    end: str = Field(..., description="End offset HH:MM:SS.mmm.")


class SourceDocument(BaseModel):
    source_reference: str = Field(..., description="Stable library reference, e.g. SRC-0001.")
    title: str
    document_kind: DocumentKind
    originator: str
    published_date: str = Field(..., description="Calendar date YYYY-MM-DD, no time component.")
    language: Language
    topic_codes: List[TopicCode] = Field(default_factory=list)
    external_url: Optional[str] = None
    status: DocStatus = "active"
    current_revision_id: Optional[str] = None
    revision_count: int = 0
    indexed_at: str
    retired_at: Optional[str] = None
    retirement_reason_code: Optional[RetirementReason] = None
    retirement_note: Optional[str] = None


class SourceRevision(BaseModel):
    revision_id: str
    source_reference: str
    revision_number: int = Field(..., ge=1)
    source_published_date: str
    indexed_at: str
    file_hash: Optional[str] = None
    page_count: Optional[int] = None
    duration_seconds: Optional[int] = None
    passage_count: int = 0
    change_summary: str
    status: RevisionStatus = "current"
    superseded_at: Optional[str] = None
    superseded_by_revision_id: Optional[str] = None
    supersession_reason_code: Optional[SupersessionReason] = None


class Passage(BaseModel):
    passage_key: str
    revision_id: str
    source_reference: str
    page: Optional[int] = None
    line_start: Optional[int] = None
    line_end: Optional[int] = None
    line_count: Optional[int] = None
    cue_index: Optional[int] = None
    timecode_start: Optional[str] = None
    timecode_end: Optional[str] = None
    speaker: Optional[str] = None
    text: str


class CheckEvent(BaseModel):
    event: str
    at: str


class CorrectionChange(BaseModel):
    page_anchor: Optional[PageAnchor] = None
    timecode_range: Optional[TimecodeRange] = None
    checked_wording: Optional[str] = None
    claim_summary: Optional[str] = None
    assignment_reference: Optional[str] = None
    story_reference: Optional[str] = None


class CheckCorrection(BaseModel):
    corrected_at: str
    reason_code: CorrectionReason
    note: str
    before: CorrectionChange
    after: CorrectionChange


class QuoteCheck(BaseModel):
    quote_check_reference: str
    assignment_reference: str
    story_reference: Optional[str] = None
    source_reference: str
    revision_id: str
    anchor_type: AnchorType
    page_anchor: Optional[PageAnchor] = None
    timecode_range: Optional[TimecodeRange] = None
    checked_wording: str
    document_language: Language
    claim_summary: str
    checked_at: str
    opened_at: str
    status: CheckStatus = "current"
    citable: bool = True
    status_reason_code: Optional[str] = None
    status_changed_at: Optional[str] = None
    status_note: Optional[str] = None
    replaces_check_reference: Optional[str] = None
    replaced_by_check_reference: Optional[str] = None
    corrections: List[CheckCorrection] = Field(default_factory=list)
    events: List[CheckEvent] = Field(default_factory=list)

    @model_validator(mode="after")
    def _sync_citable(self) -> "QuoteCheck":
        # G1: only a current check is citable; the flag is never stored inconsistently.
        self.citable = self.status == "current"
        return self


class SourceOpenEvent(BaseModel):
    open_id: str
    revision_id: str
    source_reference: str
    page_from: Optional[int] = None
    page_to: Optional[int] = None
    timecode_from: Optional[str] = None
    timecode_to: Optional[str] = None
    opened_at: str


# --- Opening corpus -------------------------------------------------------

_NOTICE_PAGE_1 = "\n".join(
    [
        "Arden Falls Water Works \u2014 Notice to Eastside residents",
        "July 10, 2026",
        "Lead service lines serve approximately 1,200 Eastside service lines.",
        "Testing has confirmed elevated lead levels at several Eastside sampling points.",
        "Residents should run cold water for two minutes before drinking.",
        "Call the utility hotline for a free water test kit.",
    ]
)
_NOTICE_PAGE_2 = "\n".join(
    [
        "What you can do",
        "Use cold water for drinking, cooking and mixing formula.",
        "Boil-water notices are not required for lead.",
        "Service line replacement is scheduled block by block through 2027.",
    ]
)
_REPORT_PAGE_1 = "\n".join(
    [
        "State Environmental Protection Agency",
        "Lead Service Line Assessment: Eastside District",
        "Prepared for the Arden Falls Water Works",
        "July 15, 2026",
    ]
)
_REPORT_PAGE_2 = "\n".join(
    [
        "Findings",
        "The utility inventory identifies lead service lines across the Eastside district.",
        "The federal lead action level is 0.015 mg/L (15 ppb).",
        "Sampling results exceed the action level at four of twelve tested sites.",
    ]
)
_REPORT_PAGE_3 = "\n".join(
    [
        "Recommendations",
        "Replace lead service lines on a published block schedule.",
        "Expand corrosion control treatment while replacement continues.",
        "Report progress to the city council quarterly.",
    ]
)
_COVERAGE_PAGE_1 = "\n".join(
    [
        "Eastside residents press city on water testing",
        "By Marla Okafor, Arden Falls Ledger, July 8, 2026",
        "Residents told the council that lead service lines are still in the ground.",
        "The utility said its inventory would be complete by the end of July.",
    ]
)
_TRANSCRIPT_CUES = [
    ("00:00:00.000", "00:00:06.500", "Clerk", "The public works committee will come to order."),
    ("00:11:52.000", "00:12:03.500", "Resident", "How will residents know when our block is scheduled?"),
    (
        "00:12:04.000",
        "00:12:11.500",
        "Chair Delgado",
        "We will publish the sampling schedule before the committee meets again.",
    ),
    (
        "00:12:12.000",
        "00:12:20.000",
        "Chair Delgado",
        "Every Eastside block will appear on that schedule.",
    ),
    ("00:18:30.000", "00:18:44.250", "Clerk", "The committee stands adjourned."),
]


def _fixture_page_passages(source_reference: str, revision_id: str, pages: List[tuple]) -> Dict[str, Passage]:
    out: Dict[str, Passage] = {}
    for page, text in pages:
        lines = text.split("\n")
        key = f"{revision_id}:P{page:04d}"
        out[key] = Passage(
            passage_key=key,
            revision_id=revision_id,
            source_reference=source_reference,
            page=page,
            line_start=1,
            line_end=len(lines),
            line_count=len(lines),
            text=text,
        )
    return out


def _fixture_cue_passages(source_reference: str, revision_id: str, cues: List[tuple]) -> Dict[str, Passage]:
    out: Dict[str, Passage] = {}
    for index, (start, end, speaker, text) in enumerate(cues, start=1):
        key = f"{revision_id}:C{index:03d}"
        out[key] = Passage(
            passage_key=key,
            revision_id=revision_id,
            source_reference=source_reference,
            cue_index=index,
            timecode_start=start,
            timecode_end=end,
            speaker=speaker,
            text=text,
        )
    return out


def _fixture_documents() -> Dict[str, SourceDocument]:
    docs = [
        SourceDocument(
            source_reference="SRC-0001",
            title="Notice to Eastside residents: lead service lines",
            document_kind="utility_notice",
            originator="Arden Falls Water Works",
            published_date="2026-07-10",
            language="en",
            topic_codes=["eastside_water", "lead_service_lines", "public_health"],
            status="active",
            current_revision_id="SRC-0001-R1",
            revision_count=1,
            indexed_at="2026-07-20T09:40:00-04:00",
        ),
        SourceDocument(
            source_reference="SRC-0002",
            title="Lead Service Line Assessment: Eastside District",
            document_kind="agency_report",
            originator="State Environmental Protection Agency",
            published_date="2026-07-15",
            language="en",
            topic_codes=["eastside_water", "lead_service_lines", "public_health"],
            status="active",
            current_revision_id="SRC-0002-R1",
            revision_count=1,
            indexed_at="2026-07-20T09:42:00-04:00",
        ),
        SourceDocument(
            source_reference="SRC-0003",
            title="Public Works Committee meeting transcript, July 14, 2026",
            document_kind="meeting_transcript",
            originator="Arden Falls City Council",
            published_date="2026-07-14",
            language="en",
            topic_codes=["city_council", "eastside_water", "lead_service_lines"],
            status="active",
            current_revision_id="SRC-0003-R1",
            revision_count=1,
            indexed_at="2026-07-20T09:44:00-04:00",
        ),
        SourceDocument(
            source_reference="SRC-0004",
            title="Eastside residents press city on water testing",
            document_kind="prior_coverage",
            originator="Arden Falls Ledger",
            published_date="2026-07-08",
            language="en",
            topic_codes=["eastside_water", "public_health"],
            status="active",
            current_revision_id="SRC-0004-R1",
            revision_count=1,
            indexed_at="2026-07-20T09:46:00-04:00",
        ),
    ]
    return {doc.source_reference: doc for doc in docs}


def _fixture_revisions() -> Dict[str, SourceRevision]:
    specs = [
        ("SRC-0001-R1", "SRC-0001", 1, "2026-07-10", 2, None, 2, "initial indexing", "2026-07-20T09:40:00-04:00"),
        ("SRC-0002-R1", "SRC-0002", 1, "2026-07-15", 3, None, 3, "initial indexing", "2026-07-20T09:42:00-04:00"),
        ("SRC-0003-R1", "SRC-0003", 1, "2026-07-14", None, 1125, 5, "initial indexing", "2026-07-20T09:44:00-04:00"),
        ("SRC-0004-R1", "SRC-0004", 1, "2026-07-08", 1, None, 1, "initial indexing", "2026-07-20T09:46:00-04:00"),
    ]
    out: Dict[str, SourceRevision] = {}
    for rid, ref, number, published, pages, duration, count, summary, indexed in specs:
        out[rid] = SourceRevision(
            revision_id=rid,
            source_reference=ref,
            revision_number=number,
            source_published_date=published,
            indexed_at=indexed,
            page_count=pages,
            duration_seconds=duration,
            passage_count=count,
            change_summary=summary,
            status="current",
        )
    return out


def _fixture_passages() -> Dict[str, Passage]:
    out: Dict[str, Passage] = {}
    out.update(_fixture_page_passages("SRC-0001", "SRC-0001-R1", [(1, _NOTICE_PAGE_1), (2, _NOTICE_PAGE_2)]))
    out.update(
        _fixture_page_passages(
            "SRC-0002",
            "SRC-0002-R1",
            [(1, _REPORT_PAGE_1), (2, _REPORT_PAGE_2), (3, _REPORT_PAGE_3)],
        )
    )
    out.update(_fixture_cue_passages("SRC-0003", "SRC-0003-R1", _TRANSCRIPT_CUES))
    out.update(_fixture_page_passages("SRC-0004", "SRC-0004-R1", [(1, _COVERAGE_PAGE_1)]))
    return out


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    source_seq: int = 4
    check_seq: int = 0
    open_seq: int = 0
    documents: Dict[str, SourceDocument] = Field(default_factory=_fixture_documents)
    revisions: Dict[str, SourceRevision] = Field(default_factory=_fixture_revisions)
    passages: Dict[str, Passage] = Field(default_factory=_fixture_passages)
    checks: Dict[str, QuoteCheck] = Field(default_factory=dict)
    open_events: Dict[str, SourceOpenEvent] = Field(default_factory=dict)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the SourceIndex library."""
    documents = after.get("documents") or {}
    revisions = after.get("revisions") or {}
    passages = after.get("passages") or {}
    checks = after.get("checks") or {}
    opens = after.get("open_events") or {}

    for ref, doc in documents.items():
        if doc.get("source_reference") != ref:
            raise ValueError(
                f"document {ref}: source_reference field is {doc.get('source_reference')!r}; "
                f"it must equal the collection key {ref!r}"
            )
        own = [r for r in revisions.values() if r.get("source_reference") == ref]
        if doc.get("revision_count") != len(own):
            raise ValueError(
                f"document {ref}: revision_count {doc.get('revision_count')!r} does not match "
                f"{len(own)} stored revisions; set revision_count to the number of revisions"
            )
        current = [r for r in own if r.get("status") == "current"]
        if doc.get("status") == "active":
            if len(current) != 1:
                raise ValueError(
                    f"document {ref}: an active document needs exactly one current revision, "
                    f"found {len(current)}"
                )
            if doc.get("current_revision_id") != current[0].get("revision_id"):
                raise ValueError(
                    f"document {ref}: current_revision_id must be "
                    f"{current[0].get('revision_id')!r} while that revision is current"
                )
        else:
            if current:
                raise ValueError(
                    f"document {ref}: a retired document cannot keep a current revision; "
                    f"retire revision {current[0].get('revision_id')!r}"
                )
            if doc.get("current_revision_id") is not None:
                raise ValueError(
                    f"document {ref}: current_revision_id must be null once the document is retired"
                )

    for rid, rev in revisions.items():
        if rev.get("revision_id") != rid:
            raise ValueError(f"revision {rid}: revision_id field must equal the collection key")
        owner = rev.get("source_reference")
        if owner not in documents:
            raise ValueError(
                f"revision {rid}: source_reference {owner!r} is not in documents; "
                f"index the document first"
            )
        if not any(p.get("revision_id") == rid for p in passages.values()):
            raise ValueError(
                f"revision {rid}: has no passages; supply at least one passage with "
                f"revision_id {rid!r}"
            )
        if rev.get("status") == "current" and documents[owner].get("status") != "active":
            raise ValueError(
                f"revision {rid}: revision of retired document {owner} cannot be current"
            )

    for key, passage in passages.items():
        if passage.get("passage_key") != key:
            raise ValueError(f"passage {key}: passage_key field must equal the collection key")
        rid = passage.get("revision_id")
        if rid not in revisions:
            raise ValueError(f"passage {key}: revision_id {rid!r} is not in revisions")
        if passage.get("source_reference") != revisions[rid].get("source_reference"):
            raise ValueError(
                f"passage {key}: source_reference {passage.get('source_reference')!r} does not "
                f"match revision {rid} owner {revisions[rid].get('source_reference')!r}"
            )

    for ref, check in checks.items():
        if check.get("quote_check_reference") != ref:
            raise ValueError(f"quote check {ref}: quote_check_reference must equal the collection key")
        rid = check.get("revision_id")
        rev = revisions.get(rid)
        if rev is None:
            raise ValueError(f"quote check {ref}: revision_id {rid!r} is not in revisions")
        if rev.get("source_reference") != check.get("source_reference"):
            raise ValueError(
                f"quote check {ref}: source_reference {check.get('source_reference')!r} does not "
                f"match revision {rid} owner {rev.get('source_reference')!r}"
            )
        if check.get("status") == "current":
            doc = documents.get(check.get("source_reference")) or {}
            if rev.get("status") != "current" or doc.get("status") != "active":
                raise ValueError(
                    f"quote check {ref}: a current check requires an active document and its "
                    f"current revision; revision {rid} is {rev.get('status')!r}"
                )
            if doc.get("current_revision_id") != rid:
                raise ValueError(
                    f"quote check {ref}: a current check must cite the document's current "
                    f"revision {doc.get('current_revision_id')!r}, not {rid!r}"
                )
        if check.get("citable") is not (check.get("status") == "current"):
            raise ValueError(
                f"quote check {ref}: citable must be true only while status is current; "
                f"status {check.get('status')!r} with citable {check.get('citable')!r} is invalid"
            )
        if check.get("status") == "replaced" and not check.get("replaced_by_check_reference"):
            raise ValueError(
                f"quote check {ref}: a replaced check needs replaced_by_check_reference"
            )

    for oid, event in opens.items():
        if event.get("open_id") != oid:
            raise ValueError(f"open event {oid}: open_id must equal the collection key")
        if event.get("revision_id") not in revisions:
            raise ValueError(
                f"open event {oid}: revision_id {event.get('revision_id')!r} is not in revisions"
            )


class SourceIndex:
    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # --- clock ---------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time).astimezone(LOCAL_TZ)

    def _now_iso(self) -> str:
        return self._now().isoformat(timespec="seconds")

    def _today(self) -> date:
        return self._now().date()

    # --- lookups -------------------------------------------------------
    def _document(self, source_reference: object) -> SourceDocument:
        if not isinstance(source_reference, str):
            raise _Refusal(
                "invalid_parameter", "source_reference must be a string", "source_reference"
            )
        doc = self.config.documents.get(source_reference)
        if doc is None:
            raise _Refusal(
                "source_not_found",
                f"No document {source_reference} in the library",
                "source_reference",
            )
        return doc

    def _check(self, reference: object) -> QuoteCheck:
        if not isinstance(reference, str):
            raise _Refusal(
                "invalid_parameter", "quote_check_reference must be a string", "quote_check_reference"
            )
        check = self.config.checks.get(reference)
        if check is None:
            raise _Refusal(
                "check_not_found",
                f"No quote check {reference} in the library",
                "quote_check_reference",
            )
        return check

    def _revision_of(self, doc: SourceDocument, revision_id: object) -> SourceRevision:
        if not isinstance(revision_id, str):
            raise _Refusal("invalid_parameter", "revision_id must be a string", "revision_id")
        revision = self.config.revisions.get(revision_id)
        if revision is None or revision.source_reference != doc.source_reference:
            raise _Refusal(
                "revision_not_found",
                f"No revision {revision_id} exists for document {doc.source_reference}",
                "revision_id",
            )
        return revision

    def _latest_revision(self, source_reference: str) -> Optional[SourceRevision]:
        owned = [
            r for r in self.config.revisions.values() if r.source_reference == source_reference
        ]
        if not owned:
            return None
        return max(owned, key=lambda r: r.revision_number)

    def _revision_passages(self, revision_id: str) -> List[Passage]:
        owned = [p for p in self.config.passages.values() if p.revision_id == revision_id]
        return sorted(
            owned,
            key=lambda p: (
                p.page if p.page is not None else 0,
                p.cue_index if p.cue_index is not None else 0,
            ),
        )

    def _page_passage(self, revision_id: str, page: int) -> Optional[Passage]:
        for passage in self._revision_passages(revision_id):
            if passage.page == page:
                return passage
        return None

    # --- serializers ---------------------------------------------------
    @staticmethod
    def _serialize_passage(passage: Passage) -> dict:
        return {
            "page": passage.page,
            "line_start": passage.line_start,
            "line_end": passage.line_end,
            "line_count": passage.line_count,
            "cue_index": passage.cue_index,
            "timecode_start": passage.timecode_start,
            "timecode_end": passage.timecode_end,
            "speaker": passage.speaker,
            "text": passage.text,
        }

    @staticmethod
    def _serialize_revision(revision: SourceRevision) -> dict:
        return {
            "revision_id": revision.revision_id,
            "revision_number": revision.revision_number,
            "source_published_date": revision.source_published_date,
            "status": revision.status,
            "page_count": revision.page_count,
            "duration_seconds": revision.duration_seconds,
            "passage_count": revision.passage_count,
            "change_summary": revision.change_summary,
            "indexed_at": revision.indexed_at,
            "superseded_at": revision.superseded_at,
            "superseded_by_revision_id": revision.superseded_by_revision_id,
            "supersession_reason_code": revision.supersession_reason_code,
        }

    def _check_counts(self, revision_id: Optional[str]) -> Dict[str, int]:
        counts = {status: 0 for status in CHECK_STATUSES}
        for check in self.config.checks.values():
            if revision_id is not None and check.revision_id != revision_id:
                continue
            counts[check.status] += 1
        return counts

    def _document_check_counts(self, source_reference: str) -> Dict[str, int]:
        counts = {status: 0 for status in CHECK_STATUSES}
        for check in self.config.checks.values():
            if check.source_reference == source_reference:
                counts[check.status] += 1
        return counts

    def _document_row(self, doc: SourceDocument) -> dict:
        revision = self._latest_revision(doc.source_reference)
        current = (
            self.config.revisions.get(doc.current_revision_id)
            if doc.current_revision_id is not None
            else None
        )
        return {
            "source_reference": doc.source_reference,
            "title": doc.title,
            "document_kind": doc.document_kind,
            "originator": doc.originator,
            "published_date": doc.published_date,
            "language": doc.language,
            "topic_codes": list(doc.topic_codes),
            "status": doc.status,
            "current_revision_id": doc.current_revision_id,
            "current_revision_number": current.revision_number if current else None,
            "revision_count": doc.revision_count,
            "page_count": revision.page_count if revision else None,
            "duration_seconds": revision.duration_seconds if revision else None,
            "passage_count": revision.passage_count if revision else None,
            "check_counts": self._document_check_counts(doc.source_reference),
        }

    @staticmethod
    def _serialize_check_row(check: QuoteCheck) -> dict:
        return {
            "quote_check_reference": check.quote_check_reference,
            "assignment_reference": check.assignment_reference,
            "story_reference": check.story_reference,
            "source_reference": check.source_reference,
            "revision_id": check.revision_id,
            "anchor_type": check.anchor_type,
            "page_anchor": check.page_anchor.model_dump() if check.page_anchor else None,
            "timecode_range": check.timecode_range.model_dump() if check.timecode_range else None,
            "checked_wording": check.checked_wording,
            "claim_summary": check.claim_summary,
            "checked_at": check.checked_at,
            "status": check.status,
            "citable": CITABLE_BY_STATUS.get(check.status, False),
            "replaces_check_reference": check.replaces_check_reference,
            "replaced_by_check_reference": check.replaced_by_check_reference,
        }

    def _serialize_check(self, check: QuoteCheck) -> dict:
        payload = self._serialize_check_row(check)
        payload.update(
            {
                "document_language": check.document_language,
                "opened_at": check.opened_at,
                "status_reason_code": check.status_reason_code,
                "status_changed_at": check.status_changed_at,
                "status_note": check.status_note,
                "corrections": [c.model_dump() for c in check.corrections],
                "events": [e.model_dump() for e in check.events],
            }
        )
        return payload

    # --- allocation ----------------------------------------------------
    def _next_source_reference(self) -> tuple:
        seq = self.config.source_seq
        while True:
            seq += 1
            reference = f"SRC-{seq:04d}"
            if reference not in self.config.documents:
                return seq, reference

    def _next_check_reference(self) -> tuple:
        seq = self.config.check_seq
        while True:
            seq += 1
            reference = f"QC-{seq:04d}"
            if reference not in self.config.checks:
                return seq, reference

    def _next_open_id(self) -> tuple:
        seq = self.config.open_seq
        while True:
            seq += 1
            reference = f"OPEN-{seq:04d}"
            if reference not in self.config.open_events:
                return seq, reference

    # --- anchor handling -----------------------------------------------
    def _validate_anchor(
        self,
        revision: SourceRevision,
        anchor_type: object,
        page_anchor: object,
        timecode_range: object,
    ) -> tuple:
        if anchor_type not in ("page_anchor", "timecode_range"):
            raise _Refusal(
                "invalid_parameter",
                "anchor_type must be page_anchor or timecode_range",
                "anchor_type",
            )
        transcript = revision.duration_seconds is not None
        if transcript and anchor_type != "timecode_range":
            raise _Refusal(
                "anchor_type_mismatch",
                f"revision {revision.revision_id} is a transcript and requires anchor_type timecode_range",
                "anchor_type",
            )
        if not transcript and anchor_type != "page_anchor":
            raise _Refusal(
                "anchor_type_mismatch",
                f"revision {revision.revision_id} is page-based and requires anchor_type page_anchor",
                "anchor_type",
            )
        if anchor_type == "page_anchor":
            if timecode_range is not None:
                raise _Refusal(
                    "invalid_parameter",
                    "timecode_range must not be supplied with anchor_type page_anchor",
                    "timecode_range",
                )
            if not isinstance(page_anchor, dict):
                raise _Refusal(
                    "invalid_parameter",
                    "page_anchor is required when anchor_type is page_anchor",
                    "page_anchor",
                )
            if set(page_anchor.keys()) != {"page", "line_start", "line_end"}:
                raise _Refusal(
                    "invalid_parameter",
                    "page_anchor must contain exactly page, line_start and line_end",
                    "page_anchor",
                )
            page = page_anchor.get("page")
            line_start = page_anchor.get("line_start")
            line_end = page_anchor.get("line_end")
            for name, value in (("page", page), ("line_start", line_start), ("line_end", line_end)):
                if not _is_int(value) or value < 1:
                    raise _Refusal(
                        "invalid_parameter",
                        f"page_anchor.{name} must be an integer >= 1",
                        "page_anchor",
                    )
            if line_start > line_end:
                raise _Refusal(
                    "invalid_parameter",
                    "page_anchor.line_start must not be after page_anchor.line_end",
                    "page_anchor",
                )
            return PageAnchor(page=page, line_start=line_start, line_end=line_end), None
        if page_anchor is not None:
            raise _Refusal(
                "invalid_parameter",
                "page_anchor must not be supplied with anchor_type timecode_range",
                "page_anchor",
            )
        if not isinstance(timecode_range, dict):
            raise _Refusal(
                "invalid_parameter",
                "timecode_range is required when anchor_type is timecode_range",
                "timecode_range",
            )
        if set(timecode_range.keys()) != {"start", "end"}:
            raise _Refusal(
                "invalid_parameter",
                "timecode_range must contain exactly start and end",
                "timecode_range",
            )
        start = timecode_range.get("start")
        end = timecode_range.get("end")
        start_ms = _parse_timecode(start, "timecode_range.start")
        end_ms = _parse_timecode(end, "timecode_range.end")
        if end_ms <= start_ms:
            raise _Refusal(
                "invalid_parameter",
                "timecode_range.end must be after timecode_range.start",
                "timecode_range",
            )
        return None, TimecodeRange(start=start, end=end)

    def _anchor_text(
        self,
        revision: SourceRevision,
        page_anchor: Optional[PageAnchor],
        timecode_range: Optional[TimecodeRange],
    ) -> str:
        if page_anchor is not None:
            passage = self._page_passage(revision.revision_id, page_anchor.page)
            if passage is None:
                raise _Refusal(
                    "anchor_out_of_range",
                    f"revision {revision.revision_id} has no page {page_anchor.page}",
                    "page_anchor",
                )
            lines = passage.text.split("\n")
            # A page anchor carries the page-absolute line numbers that open_source_result
            # publishes for the stored passage, so the passage's own page line span
            # (line_start..line_end, or line_start plus line_count) is the bound the anchor must
            # lie inside. The passage text is sliced by offsets measured from the start of that
            # span rather than by the absolute line numbers, so page 9 lines 3-4 of a two-line
            # passage resolves to both stored lines instead of being compared with the number of
            # lines in the text.
            span_start = passage.line_start if passage.line_start is not None else 1
            if passage.line_end is not None:
                span_end = passage.line_end
            elif passage.line_count is not None:
                span_end = span_start + passage.line_count - 1
            else:
                span_end = span_start + len(lines) - 1
            span_label = (
                f"page {page_anchor.page} of {revision.revision_id} covers lines "
                f"{span_start} to {span_end}"
            )
            offset_start = page_anchor.line_start - span_start
            offset_end = page_anchor.line_end - span_start + 1
            if (
                offset_start < 0
                or offset_end <= offset_start
                or offset_end > span_end - span_start + 1
            ):
                raise _Refusal(
                    "anchor_out_of_range",
                    f"{span_label}; an anchor outside that span cannot be recorded",
                    "page_anchor",
                )
            selected = lines[offset_start:offset_end]
            if not selected:
                raise _Refusal(
                    "anchor_out_of_range",
                    f"{span_label}; an anchor outside that span cannot be recorded",
                    "page_anchor",
                )
            return "\n".join(selected)
        start_ms = _parse_timecode(timecode_range.start, "timecode_range.start")
        end_ms = _parse_timecode(timecode_range.end, "timecode_range.end")
        for passage in self._revision_passages(revision.revision_id):
            if passage.cue_index is None:
                continue
            cue_start = _parse_timecode(passage.timecode_start, "timecode_start")
            cue_end = _parse_timecode(passage.timecode_end, "timecode_end")
            if cue_start <= start_ms and end_ms <= cue_end:
                return passage.text
        raise _Refusal(
            "anchor_out_of_range",
            f"timecode range {timecode_range.start}-{timecode_range.end} is not inside a single "
            f"cue of {revision.revision_id}",
            "timecode_range",
        )

    def _require_wording(
        self,
        revision: SourceRevision,
        page_anchor: Optional[PageAnchor],
        timecode_range: Optional[TimecodeRange],
        wording: object,
    ) -> str:
        if not isinstance(wording, str):
            raise _Refusal(
                "invalid_parameter", "checked_wording must be a string", "checked_wording"
            )
        if not _normalize(wording):
            raise _Refusal(
                "invalid_parameter",
                "checked_wording must contain the verified wording",
                "checked_wording",
            )
        anchor_text = self._anchor_text(revision, page_anchor, timecode_range)
        if _normalize(wording) not in _normalize(anchor_text):
            if page_anchor is not None:
                where = (
                    f"page {page_anchor.page} lines {page_anchor.line_start}-{page_anchor.line_end} "
                    f"of {revision.revision_id}"
                )
            else:
                where = (
                    f"timecode {timecode_range.start}-{timecode_range.end} of {revision.revision_id}"
                )
            raise _Refusal(
                "wording_mismatch",
                f"checked_wording was not found contiguously in {where}",
                "checked_wording",
            )
        return wording

    def _covering_open(
        self,
        revision_id: str,
        page_anchor: Optional[PageAnchor],
        timecode_range: Optional[TimecodeRange],
    ) -> SourceOpenEvent:
        candidates = [
            event for event in self.config.open_events.values() if event.revision_id == revision_id
        ]
        if page_anchor is not None:
            covering = [
                event
                for event in candidates
                if event.page_from is not None
                and event.page_to is not None
                and event.page_from <= page_anchor.page <= event.page_to
            ]
        else:
            start_ms = _parse_timecode(timecode_range.start, "timecode_range.start")
            end_ms = _parse_timecode(timecode_range.end, "timecode_range.end")
            covering = []
            for event in candidates:
                if event.timecode_from is None or event.timecode_to is None:
                    continue
                if (
                    _parse_timecode(event.timecode_from, "timecode_from") <= start_ms
                    and end_ms <= _parse_timecode(event.timecode_to, "timecode_to")
                ):
                    covering.append(event)
        if not covering:
            raise _Refusal(
                "passage_not_opened",
                f"Open {revision_id} at a range covering the anchor with open_source_result "
                f"before recording a check against it",
                "revision_id",
            )
        return max(covering, key=lambda event: (event.opened_at, event.open_id))

    # --- passage building ----------------------------------------------
    def _build_passages(
        self, source_reference: str, revision_id: str, document_kind: str, raw: object
    ) -> Dict[str, Passage]:
        if not isinstance(raw, list) or not raw:
            raise _Refusal(
                "invalid_parameter", "passages must be a non-empty array", "passages"
            )
        built: Dict[str, Passage] = {}
        if document_kind == "meeting_transcript":
            previous_end: Optional[int] = None
            for index, item in enumerate(raw, start=1):
                label = f"passages[{index - 1}]"
                if not isinstance(item, dict):
                    raise _Refusal(
                        "invalid_parameter", f"{label} must be an object", "passages"
                    )
                text = item.get("text")
                if not isinstance(text, str):
                    raise _Refusal(
                        "invalid_parameter", f"{label}.text must be a string", "passages"
                    )
                start = item.get("timecode_start")
                end = item.get("timecode_end")
                start_ms = _parse_timecode(start, f"{label}.timecode_start")
                end_ms = _parse_timecode(end, f"{label}.timecode_end")
                if end_ms <= start_ms:
                    raise _Refusal(
                        "invalid_parameter",
                        f"{label}.timecode_end must be after timecode_start",
                        "passages",
                    )
                if previous_end is not None and start_ms < previous_end:
                    raise _Refusal(
                        "invalid_parameter",
                        "cue timecodes must be ordered and non-overlapping",
                        "passages",
                    )
                previous_end = end_ms
                speaker = item.get("speaker")
                if speaker is not None and not isinstance(speaker, str):
                    raise _Refusal(
                        "invalid_parameter", f"{label}.speaker must be a string or null", "passages"
                    )
                key = f"{revision_id}:C{index:03d}"
                built[key] = Passage(
                    passage_key=key,
                    revision_id=revision_id,
                    source_reference=source_reference,
                    cue_index=index,
                    timecode_start=start,
                    timecode_end=end,
                    speaker=speaker,
                    text=text,
                )
            return built
        for index, item in enumerate(raw, start=1):
            label = f"passages[{index - 1}]"
            if not isinstance(item, dict):
                raise _Refusal("invalid_parameter", f"{label} must be an object", "passages")
            page = item.get("page")
            if not _is_int(page) or page != index:
                raise _Refusal(
                    "invalid_parameter",
                    f"{label}.page must be {index}; pages must be numbered 1..n in order",
                    "passages",
                )
            text = item.get("text")
            if not isinstance(text, str):
                raise _Refusal("invalid_parameter", f"{label}.text must be a string", "passages")
            lines = text.split("\n")
            key = f"{revision_id}:P{page:04d}"
            built[key] = Passage(
                passage_key=key,
                revision_id=revision_id,
                source_reference=source_reference,
                page=page,
                line_start=1,
                line_end=len(lines),
                line_count=len(lines),
                text=text,
            )
        return built

    @staticmethod
    def _duration_of(passages: Dict[str, Passage]) -> Optional[int]:
        ends = [
            _parse_timecode(p.timecode_end, "timecode_end")
            for p in passages.values()
            if p.timecode_end is not None
        ]
        if not ends:
            return None
        return (max(ends) + 999) // 1000

    # --- tools ---------------------------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Return every closed catalogue used by the library.

        Returns:
            A dict of catalogues: document_kind, anchor_type, anchor_type_by_document_kind,
            document_status, revision_status, check_status, citable_by_check_status,
            supersession_reason_code, withdrawal_reason_code, correction_reason_code,
            retirement_reason_code, language and topic_code, each a list of accepted codes.
        """
        return {name: list(values) if isinstance(values, list) else dict(values) for name, values in REFERENCE_DATA.items()}

    @tool
    def search_library(
        self,
        query: str,
        document_kind: Optional[List[str]] = None,
        originator: Optional[str] = None,
        published_from: Optional[str] = None,
        published_to: Optional[str] = None,
        language: Optional[str] = None,
        topic_code: Optional[str] = None,
        include_retired: Optional[bool] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Find candidate sources without reading them; result rows carry no page text.

        Args:
            query: Case-insensitive text matched against titles and indexed passage text.
            document_kind: Optional kinds to include; any of utility_notice, agency_report,
                public_record, meeting_transcript, prior_coverage, press_release.
            originator: Optional exact issuing-body filter, e.g. "Arden Falls Water Works".
            published_from: Optional inclusive lower bound on published_date, YYYY-MM-DD.
            published_to: Optional inclusive upper bound on published_date, YYYY-MM-DD.
            language: Optional source-language filter, en or es.
            topic_code: Optional topic filter from get_reference_data.
            include_retired: Include retired documents; defaults to false.
            page: 1-based result page; defaults to 1.
            per_page: Results per page, 1-50; defaults to 20.

        Returns:
            A dict with results (source_reference, title, document_kind, originator,
            published_date, language, counts and status, never passage text) and meta
            (page, per_page, total, total_pages). Call open_source_result to read one.
        """
        try:
            if not isinstance(query, str):
                raise _Refusal("invalid_parameter", "query must be a string", "query")
            kinds = self._kind_filter(document_kind)
            if originator is not None and not isinstance(originator, str):
                raise _Refusal(
                    "invalid_parameter", "originator must be a string", "originator"
                )
            if language is not None and language not in ("en", "es"):
                raise _Refusal("invalid_parameter", "language must be en or es", "language")
            if topic_code is not None and topic_code not in TOPIC_CODES:
                raise _Refusal(
                    "invalid_parameter", "topic_code is not in the topic catalogue", "topic_code"
                )
            if include_retired is not None and not isinstance(include_retired, bool):
                raise _Refusal(
                    "invalid_parameter", "include_retired must be a boolean", "include_retired"
                )
            lower_bound = (
                _parse_date(published_from, "published_from") if published_from is not None else None
            )
            upper_bound = (
                _parse_date(published_to, "published_to") if published_to is not None else None
            )
            if lower_bound and upper_bound and lower_bound > upper_bound:
                raise _Refusal(
                    "invalid_parameter",
                    "published_from must not be after published_to",
                    "published_from",
                )
            needle = query.lower()
            rows: List[dict] = []
            for doc in self.config.documents.values():
                if doc.status == "retired" and not include_retired:
                    continue
                if kinds and doc.document_kind not in kinds:
                    continue
                if originator is not None and doc.originator != originator:
                    continue
                if language is not None and doc.language != language:
                    continue
                if topic_code is not None and topic_code not in doc.topic_codes:
                    continue
                published = _parse_date(doc.published_date, "published_date")
                if lower_bound and published < lower_bound:
                    continue
                if upper_bound and published > upper_bound:
                    continue
                haystacks = [doc.title]
                for revision in self.config.revisions.values():
                    if revision.source_reference != doc.source_reference:
                        continue
                    haystacks.extend(
                        p.text for p in self._revision_passages(revision.revision_id)
                    )
                if not any(needle in haystack.lower() for haystack in haystacks):
                    continue
                rows.append(self._document_row(doc))
            rows.sort(key=lambda row: row["source_reference"])
            rows.sort(key=lambda row: row["published_date"], reverse=True)
            results, meta = _paginate(
                rows,
                page if page is not None else 1,
                per_page if per_page is not None else 20,
            )
            return {"results": results, "meta": meta}
        except _Refusal as refusal:
            return refusal.payload

    @staticmethod
    def _kind_filter(document_kind: object) -> List[str]:
        if document_kind is None:
            return []
        if isinstance(document_kind, str) or not isinstance(document_kind, list):
            raise _Refusal(
                "invalid_parameter", "document_kind must be an array of kind codes", "document_kind"
            )
        for kind in document_kind:
            if not isinstance(kind, str) or kind not in DOCUMENT_KINDS:
                raise _Refusal(
                    "invalid_parameter",
                    f"document_kind {kind!r} is not in the document_kind catalogue",
                    "document_kind",
                )
        return list(document_kind)


    @staticmethod
    def _format_timecode(milliseconds: int) -> str:
        seconds, millis = divmod(int(milliseconds), 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"

    @tool
    def open_source_result(
        self,
        source_reference: str,
        revision_id: Optional[str] = None,
        page_from: Optional[int] = None,
        page_to: Optional[int] = None,
        timecode_from: Optional[str] = None,
        timecode_to: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Read the underlying text of one result at a revision and range; opening precedes citing.

        Every open records an open event for the covered range. A quote check can only be
        recorded against a revision opened at a range covering the anchor. Superseded and
        retired revisions may be opened for audit; opening never changes citable state.

        Args:
            source_reference: Document reference from search_library or list_source_documents.
            revision_id: Revision to open, e.g. SRC-0001-R1; defaults to the current revision.
            page_from: Optional first page of the range on a page-based revision; defaults to 1.
            page_to: Optional last page of the range; defaults to page_count.
            timecode_from: Optional start of a transcript range, HH:MM:SS.mmm.
            timecode_to: Optional end of a transcript range, HH:MM:SS.mmm.
            page: 1-based passage page; defaults to 1.
            per_page: Passages per page, 1-50; defaults to 20.

        Returns:
            A dict with the document header, the revision header (number, date, status,
            supersession links, counts, change_summary), the ordered passages in the range
            with anchors and text, opened_at, and meta pagination for the passages.
        """
        try:
            doc = self._document(source_reference)
            if revision_id is None:
                if doc.status != "active" or doc.current_revision_id is None:
                    raise _Refusal(
                        "document_retired",
                        f"Document {doc.source_reference} is retired; supply revision_id to read a "
                        f"retired revision for audit",
                        "revision_id",
                    )
                revision = self._revision_of(doc, doc.current_revision_id)
            else:
                revision = self._revision_of(doc, revision_id)
            opened_at = self._now_iso()
            transcript = revision.duration_seconds is not None
            if transcript:
                if page_from is not None or page_to is not None:
                    raise _Refusal(
                        "invalid_parameter",
                        f"revision {revision.revision_id} is a transcript; use timecode_from and "
                        f"timecode_to instead of page narrowing",
                        "page_from",
                    )
                window_from = (
                    "00:00:00.000" if timecode_from is None else timecode_from
                )
                window_to = (
                    self._format_timecode((revision.duration_seconds or 0) * 1000)
                    if timecode_to is None
                    else timecode_to
                )
                start_ms = _parse_timecode(window_from, "timecode_from")
                end_ms = _parse_timecode(window_to, "timecode_to")
                duration_ms = (revision.duration_seconds or 0) * 1000
                if end_ms <= start_ms:
                    raise _Refusal(
                        "invalid_parameter",
                        "timecode_to must be after timecode_from",
                        "timecode_to",
                    )
                if start_ms < 0 or end_ms > duration_ms:
                    raise _Refusal(
                        "range_out_of_bounds",
                        f"revision {revision.revision_id} runs 00:00:00.000 to "
                        f"{self._format_timecode(duration_ms)}",
                        "timecode_from",
                    )
                covered = [
                    p
                    for p in self._revision_passages(revision.revision_id)
                    if _parse_timecode(p.timecode_start, "timecode_start") >= start_ms
                    and _parse_timecode(p.timecode_end, "timecode_end") <= end_ms
                ]
                event = SourceOpenEvent(
                    open_id="",
                    revision_id=revision.revision_id,
                    source_reference=doc.source_reference,
                    timecode_from=window_from,
                    timecode_to=window_to,
                    opened_at=opened_at,
                )
            else:
                if timecode_from is not None or timecode_to is not None:
                    raise _Refusal(
                        "invalid_parameter",
                        f"revision {revision.revision_id} is page-based; use page_from and page_to "
                        f"instead of timecode narrowing",
                        "timecode_from",
                    )
                first_page = 1 if page_from is None else page_from
                last_page = revision.page_count if page_to is None else page_to
                if not _is_int(first_page) or not _is_int(last_page):
                    raise _Refusal(
                        "invalid_parameter", "page_from and page_to must be integers", "page_from"
                    )
                if first_page < 1 or last_page > (revision.page_count or 0) or first_page > last_page:
                    raise _Refusal(
                        "range_out_of_bounds",
                        f"revision {revision.revision_id} has pages 1 to {revision.page_count}; "
                        f"supply a range inside it",
                        "page_from",
                    )
                covered = [
                    p
                    for p in self._revision_passages(revision.revision_id)
                    if p.page is not None and first_page <= p.page <= last_page
                ]
                event = SourceOpenEvent(
                    open_id="",
                    revision_id=revision.revision_id,
                    source_reference=doc.source_reference,
                    page_from=first_page,
                    page_to=last_page,
                    opened_at=opened_at,
                )
            passage_rows, meta = _paginate(
                [self._serialize_passage(p) for p in covered],
                page if page is not None else 1,
                per_page if per_page is not None else 20,
            )
            seq, open_id = self._next_open_id()
            event.open_id = open_id
            self.config.open_events[open_id] = event
            self.config.open_seq = seq
            return {
                "source_reference": doc.source_reference,
                "title": doc.title,
                "document_kind": doc.document_kind,
                "originator": doc.originator,
                "document_status": doc.status,
                "revision": self._serialize_revision(revision),
                "passages": passage_rows,
                "opened_at": opened_at,
                "meta": meta,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_source_documents(
        self,
        document_kind: Optional[List[str]] = None,
        originator: Optional[str] = None,
        topic_code: Optional[str] = None,
        status: Optional[str] = None,
        published_from: Optional[str] = None,
        published_to: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Browse the catalogue by kind, originator, topic, status or date; no passage text.

        Args:
            document_kind: Optional kinds to include; any of utility_notice, agency_report,
                public_record, meeting_transcript, prior_coverage, press_release.
            originator: Optional exact issuing-body filter.
            topic_code: Optional topic filter from get_reference_data.
            status: active or retired; defaults to active.
            published_from: Optional inclusive lower bound on published_date, YYYY-MM-DD.
            published_to: Optional inclusive upper bound on published_date, YYYY-MM-DD.
            page: 1-based result page; defaults to 1.
            per_page: Rows per page, 1-50; defaults to 20.

        Returns:
            A dict with results (document metadata, current revision id and number, revision
            count, page/duration/passage counts, and check_counts by check status) and meta
            (page, per_page, total, total_pages).
        """
        try:
            kinds = self._kind_filter(document_kind)
            wanted_status = "active" if status is None else status
            if wanted_status not in ("active", "retired"):
                raise _Refusal(
                    "invalid_parameter", "status must be active or retired", "status"
                )
            if originator is not None and not isinstance(originator, str):
                raise _Refusal("invalid_parameter", "originator must be a string", "originator")
            if topic_code is not None and topic_code not in TOPIC_CODES:
                raise _Refusal(
                    "invalid_parameter", "topic_code is not in the topic catalogue", "topic_code"
                )
            lower_bound = (
                _parse_date(published_from, "published_from") if published_from is not None else None
            )
            upper_bound = (
                _parse_date(published_to, "published_to") if published_to is not None else None
            )
            if lower_bound and upper_bound and lower_bound > upper_bound:
                raise _Refusal(
                    "invalid_parameter",
                    "published_from must not be after published_to",
                    "published_from",
                )
            rows: List[dict] = []
            for doc in self.config.documents.values():
                if doc.status != wanted_status:
                    continue
                if kinds and doc.document_kind not in kinds:
                    continue
                if originator is not None and doc.originator != originator:
                    continue
                if topic_code is not None and topic_code not in doc.topic_codes:
                    continue
                published = _parse_date(doc.published_date, "published_date")
                if lower_bound and published < lower_bound:
                    continue
                if upper_bound and published > upper_bound:
                    continue
                rows.append(self._document_row(doc))
            rows.sort(key=lambda row: row["source_reference"])
            rows.sort(key=lambda row: row["published_date"], reverse=True)
            results, meta = _paginate(
                rows,
                page if page is not None else 1,
                per_page if per_page is not None else 20,
            )
            return {"results": results, "meta": meta}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_source_document(self, source_reference: str) -> dict:
        """Read one document record: metadata, revision chain with supersession trail, check counts.

        Args:
            source_reference: Document reference from search_library or list_source_documents.

        Returns:
            A dict with the document metadata, current_revision_id, revision_count, indexed_at,
            revisions ordered by revision_number (each with supersession fields and
            check_counts by check status) and check_summary (citable, uncitable). No passage text.
        """
        try:
            doc = self._document(source_reference)
            revisions = sorted(
                (
                    r
                    for r in self.config.revisions.values()
                    if r.source_reference == doc.source_reference
                ),
                key=lambda r: r.revision_number,
            )
            revision_rows = []
            for revision in revisions:
                row = self._serialize_revision(revision)
                row["file_hash"] = revision.file_hash
                row["check_counts"] = self._check_counts(revision.revision_id)
                revision_rows.append(row)
            counts = self._document_check_counts(doc.source_reference)
            return {
                "source_reference": doc.source_reference,
                "title": doc.title,
                "document_kind": doc.document_kind,
                "originator": doc.originator,
                "published_date": doc.published_date,
                "language": doc.language,
                "topic_codes": list(doc.topic_codes),
                "external_url": doc.external_url,
                "status": doc.status,
                "current_revision_id": doc.current_revision_id,
                "revision_count": doc.revision_count,
                "indexed_at": doc.indexed_at,
                "retired_at": doc.retired_at,
                "retirement_reason_code": doc.retirement_reason_code,
                "retirement_note": doc.retirement_note,
                "revisions": revision_rows,
                "check_summary": {
                    "citable": counts["current"],
                    "uncitable": sum(
                        counts[status]
                        for status in ("stale", "replaced", "withdrawn", "retired")
                    ),
                },
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def index_source_document(
        self,
        title: str,
        document_kind: str,
        originator: str,
        source_published_date: str,
        language: str,
        topic_codes: List[str],
        passages: List[dict],
        external_url: Optional[str] = None,
        file_hash: Optional[str] = None,
        change_summary: Optional[str] = None,
    ) -> dict:
        """Register a previously unheld work with its extracted passages as revision 1, current.

        Args:
            title: Title of the work as it should appear in search results.
            document_kind: utility_notice, agency_report, public_record, meeting_transcript,
                prior_coverage or press_release; meeting_transcript takes timecode cues, all
                others take pages.
            originator: Issuing body, e.g. Arden Falls Water Works.
            source_published_date: Calendar date the issuer published the work, YYYY-MM-DD;
                not later than today in Arden Falls local time.
            language: Source language, en or es.
            topic_codes: Topic codes from get_reference_data, e.g. [eastside_water].
            passages: Ordered passage objects. Page kinds: {page, text} with pages 1..n;
                meeting_transcript: {timecode_start, timecode_end, speaker, text} with
                HH:MM:SS.mmm offsets, ordered and non-overlapping.
            external_url: Optional public URL of the original work; provenance only.
            file_hash: Optional SHA-256 hex of the indexed file, used for duplicate detection.
            change_summary: What this first indexed version is; defaults to initial indexing.

        Returns:
            A dict with source_reference, the document metadata, current_revision_id and the
            new revision header (revision_id, number, counts, change_summary, file_hash).
        """
        try:
            if not isinstance(title, str):
                raise _Refusal("invalid_parameter", "title must be a string", "title")
            if document_kind not in DOCUMENT_KINDS:
                raise _Refusal(
                    "invalid_parameter",
                    "document_kind is not in the document_kind catalogue",
                    "document_kind",
                )
            if not isinstance(originator, str):
                raise _Refusal(
                    "invalid_parameter", "originator must be a string", "originator"
                )
            if language not in ("en", "es"):
                raise _Refusal("invalid_parameter", "language must be en or es", "language")
            if not isinstance(topic_codes, list) or any(
                not isinstance(code, str) for code in topic_codes
            ):
                raise _Refusal(
                    "invalid_parameter", "topic_codes must be an array of topic codes", "topic_codes"
                )
            for code in topic_codes:
                if code not in TOPIC_CODES:
                    raise _Refusal(
                        "invalid_parameter",
                        f"topic_code {code!r} is not in the topic catalogue",
                        "topic_codes",
                    )
            published = _parse_date(source_published_date, "source_published_date")
            if published > self._today():
                raise _Refusal(
                    "future_dated_source",
                    f"source_published_date {source_published_date} is later than the library date "
                    f"{self._today().isoformat()}",
                    "source_published_date",
                )
            if external_url is not None and not isinstance(external_url, str):
                raise _Refusal(
                    "invalid_parameter", "external_url must be a string or null", "external_url"
                )
            if file_hash is not None and not isinstance(file_hash, str):
                raise _Refusal(
                    "invalid_parameter", "file_hash must be a string or null", "file_hash"
                )
            if change_summary is not None and not isinstance(change_summary, str):
                raise _Refusal(
                    "invalid_parameter", "change_summary must be a string", "change_summary"
                )
            if file_hash is not None:
                for revision in self.config.revisions.values():
                    if revision.file_hash != file_hash:
                        continue
                    other = self.config.documents.get(revision.source_reference)
                    if (
                        other is not None
                        and other.originator == originator
                        and other.document_kind == document_kind
                    ):
                        raise _Refusal(
                            "duplicate_content",
                            f"file_hash {file_hash} is already held as {other.source_reference}; "
                            f"record a revision on that document instead",
                            "file_hash",
                        )
            seq, source_reference = self._next_source_reference()
            revision_id = f"{source_reference}-R1"
            built = self._build_passages(source_reference, revision_id, document_kind, passages)
            now = self._now_iso()
            pages = [p.page for p in built.values() if p.page is not None]
            duration = self._duration_of(built) if document_kind == "meeting_transcript" else None
            document = SourceDocument(
                source_reference=source_reference,
                title=title,
                document_kind=document_kind,
                originator=originator,
                published_date=source_published_date,
                language=language,
                topic_codes=list(topic_codes),
                external_url=external_url,
                status="active",
                current_revision_id=revision_id,
                revision_count=1,
                indexed_at=now,
            )
            revision = SourceRevision(
                revision_id=revision_id,
                source_reference=source_reference,
                revision_number=1,
                source_published_date=source_published_date,
                indexed_at=now,
                file_hash=file_hash,
                page_count=max(pages) if pages else None,
                duration_seconds=duration,
                passage_count=len(built),
                change_summary=change_summary if change_summary is not None else "initial indexing",
                status="current",
            )
            self.config.source_seq = seq
            self.config.documents[source_reference] = document
            self.config.revisions[revision_id] = revision
            self.config.passages.update(built)
            return {
                "source_reference": source_reference,
                "title": document.title,
                "document_kind": document.document_kind,
                "originator": document.originator,
                "published_date": document.published_date,
                "language": document.language,
                "topic_codes": list(document.topic_codes),
                "external_url": document.external_url,
                "status": document.status,
                "current_revision_id": document.current_revision_id,
                "revision_count": document.revision_count,
                "indexed_at": document.indexed_at,
                "revision": {
                    "revision_id": revision.revision_id,
                    "revision_number": revision.revision_number,
                    "source_published_date": revision.source_published_date,
                    "status": revision.status,
                    "page_count": revision.page_count,
                    "duration_seconds": revision.duration_seconds,
                    "passage_count": revision.passage_count,
                    "change_summary": revision.change_summary,
                    "file_hash": revision.file_hash,
                },
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_source_revision(
        self,
        source_reference: str,
        source_published_date: str,
        change_summary: str,
        supersession_reason_code: str,
        passages: List[dict],
        file_hash: Optional[str] = None,
    ) -> dict:
        """Index a reissued version of a document, superseding the prior revision and staling its checks.

        The previous current revision becomes superseded with the timestamp, successor and reason,
        and every still-current quote check bound to it becomes stale and uncitable with reason
        source_revision_superseded. Already stale, replaced, withdrawn and retired checks are
        untouched.

        Args:
            source_reference: Document to revise, from list_source_documents or search_library.
            source_published_date: Calendar date this version was published, YYYY-MM-DD; not
                earlier than the current revision's date and not later than today local.
            change_summary: What changed, e.g. utility reissued notice; count restated as 1,450.
            supersession_reason_code: source_reissued, source_corrected,
                source_withdrawn_by_issuer or wrong_file_indexed.
            passages: Ordered passages for the new revision in the shape this document's kind uses.
            file_hash: Optional SHA-256 hex of the reissued file; must differ from the current hash.

        Returns:
            A dict with source_reference, current_revision_id, revision_count, the new revision
            header, the superseded_revision record and newly_stale_check_references to recheck
            or withdraw.
        """
        try:
            doc = self._document(source_reference)
            if doc.status != "active" or doc.current_revision_id is None:
                raise _Refusal(
                    "document_retired",
                    f"Document {doc.source_reference} is retired and accepts no new revisions; index "
                    f"a replacement document instead",
                    "source_reference",
                )
            current = self._revision_of(doc, doc.current_revision_id)
            if supersession_reason_code not in SUPERSESSION_REASONS:
                raise _Refusal(
                    "invalid_parameter",
                    "supersession_reason_code is not in the catalogue",
                    "supersession_reason_code",
                )
            if not isinstance(change_summary, str):
                raise _Refusal(
                    "invalid_parameter", "change_summary must be a string", "change_summary"
                )
            published = _parse_date(source_published_date, "source_published_date")
            if published > self._today():
                raise _Refusal(
                    "future_dated_source",
                    f"source_published_date {source_published_date} is later than the library date "
                    f"{self._today().isoformat()}",
                    "source_published_date",
                )
            if published < _parse_date(current.source_published_date, "source_published_date"):
                raise _Refusal(
                    "revision_out_of_order",
                    f"source_published_date {source_published_date} is earlier than current "
                    f"revision date {current.source_published_date}",
                    "source_published_date",
                )
            if file_hash is not None and not isinstance(file_hash, str):
                raise _Refusal(
                    "invalid_parameter", "file_hash must be a string or null", "file_hash"
                )
            if file_hash is not None and current.file_hash == file_hash:
                raise _Refusal(
                    "duplicate_content",
                    f"file_hash {file_hash} equals the current revision's hash and shows no change; "
                    f"correct the quote check instead of reissuing the source",
                    "file_hash",
                )
            number = current.revision_number + 1
            revision_id = f"{doc.source_reference}-R{number}"
            built = self._build_passages(
                doc.source_reference, revision_id, doc.document_kind, passages
            )
            now = self._now_iso()
            pages = [p.page for p in built.values() if p.page is not None]
            duration = self._duration_of(built) if doc.document_kind == "meeting_transcript" else None
            revision = SourceRevision(
                revision_id=revision_id,
                source_reference=doc.source_reference,
                revision_number=number,
                source_published_date=source_published_date,
                indexed_at=now,
                file_hash=file_hash,
                page_count=max(pages) if pages else None,
                duration_seconds=duration,
                passage_count=len(built),
                change_summary=change_summary,
                status="current",
            )
            stale_references: List[str] = []
            for check in sorted(self.config.checks.values(), key=lambda c: c.quote_check_reference):
                if check.revision_id != current.revision_id or check.status != "current":
                    continue
                check.status = "stale"
                check.citable = False
                check.status_reason_code = "source_revision_superseded"
                check.status_changed_at = now
                check.events.append(CheckEvent(event="marked_stale", at=now))
                stale_references.append(check.quote_check_reference)
            current.status = "superseded"
            current.superseded_at = now
            current.superseded_by_revision_id = revision_id
            current.supersession_reason_code = supersession_reason_code
            doc.current_revision_id = revision_id
            doc.revision_count = number
            self.config.revisions[revision_id] = revision
            self.config.passages.update(built)
            return {
                "source_reference": doc.source_reference,
                "current_revision_id": doc.current_revision_id,
                "revision_count": doc.revision_count,
                "revision": self._serialize_revision(revision),
                "superseded_revision": {
                    "revision_id": current.revision_id,
                    "status": current.status,
                    "superseded_at": current.superseded_at,
                    "superseded_by_revision_id": current.superseded_by_revision_id,
                    "supersession_reason_code": current.supersession_reason_code,
                },
                "newly_stale_check_references": stale_references,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def retire_source_document(
        self, source_reference: str, reason_code: str, note: str
    ) -> dict:
        """Terminally withdraw a document that should never be cited, keeping it readable.

        Sets the document retired, retires its current revision and every still-current check on
        it, and leaves passages, revisions and checks readable for audit. Recovery is a newly
        indexed replacement document plus fresh checks; nothing is deleted.

        Args:
            source_reference: Document to retire, from get_source_document or list_source_documents.
            reason_code: wrong_file_indexed, withdrawn_by_issuer or not_a_public_record.
            note: Librarian note explaining the retirement, stored on the document.

        Returns:
            A dict with source_reference, status retired, current_revision_id null, retired_at,
            reason_code, retired_revision_id and retired_check_references.
        """
        try:
            doc = self._document(source_reference)
            if doc.status == "retired":
                raise _Refusal(
                    "document_retired",
                    f"Document {doc.source_reference} is already retired",
                    "source_reference",
                )
            if reason_code not in RETIREMENT_REASONS:
                raise _Refusal(
                    "invalid_parameter",
                    "reason_code is not in the retirement catalogue",
                    "reason_code",
                )
            if not isinstance(note, str):
                raise _Refusal("invalid_parameter", "note must be a string", "note")
            current = self._revision_of(doc, doc.current_revision_id)
            now = self._now_iso()
            retired_checks: List[str] = []
            for check in sorted(self.config.checks.values(), key=lambda c: c.quote_check_reference):
                if check.revision_id != current.revision_id or check.status != "current":
                    continue
                check.status = "retired"
                check.citable = False
                check.status_reason_code = "document_retired"
                check.status_changed_at = now
                check.status_note = note
                check.events.append(CheckEvent(event="retired", at=now))
                retired_checks.append(check.quote_check_reference)
            current.status = "retired"
            doc.status = "retired"
            doc.current_revision_id = None
            doc.retired_at = now
            doc.retirement_reason_code = reason_code
            doc.retirement_note = note
            return {
                "source_reference": doc.source_reference,
                "status": doc.status,
                "current_revision_id": doc.current_revision_id,
                "retired_at": doc.retired_at,
                "reason_code": reason_code,
                "retired_revision_id": current.revision_id,
                "retired_check_references": retired_checks,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_quote_check(
        self,
        assignment_reference: str,
        source_reference: str,
        revision_id: str,
        anchor_type: str,
        checked_wording: str,
        claim_summary: str,
        page_anchor: Optional[dict] = None,
        timecode_range: Optional[dict] = None,
        story_reference: Optional[str] = None,
    ) -> dict:
        """Record one attributed claim verified verbatim at an anchor of the document's current revision.

        The revision must be the document's current revision and must already have been opened
        with open_source_result at a range covering the anchor; that open supplies opened_at.
        checked_wording must occur contiguously at the anchor after normalization (whitespace
        collapsed, straight/curly quotes and hyphen/en-dash/em-dash treated as equivalent).

        Args:
            assignment_reference: Opaque TipLine assignment key, e.g. eastside-lead-lines; stored
                as supplied and never resolved.
            source_reference: Document the claim is attributed to, from search_library.
            revision_id: The exact revision checked; must be the document's current revision.
            anchor_type: page_anchor for page-based documents, timecode_range for
                meeting_transcript.
            checked_wording: The exact source-language wording verified at the anchor.
            claim_summary: What the story attributes to this source at this anchor.
            page_anchor: Required for page_anchor: {page, line_start, line_end} integers within the
                opened page's line count.
            timecode_range: Required for timecode_range: {start, end} as HH:MM:SS.mmm offsets
                inside one cue.
            story_reference: Optional opaque StoryDesk story key; stored as supplied.

        Returns:
            A dict with quote_check_reference, revision identity, the anchor, checked_wording,
            document_language, claim_summary, checked_at, opened_at, status current and
            citable true; cite quote_check_reference downstream.
        """
        try:
            if not isinstance(assignment_reference, str):
                raise _Refusal(
                    "invalid_parameter",
                    "assignment_reference must be a string",
                    "assignment_reference",
                )
            if story_reference is not None and not isinstance(story_reference, str):
                raise _Refusal(
                    "invalid_parameter", "story_reference must be a string or null", "story_reference"
                )
            if not isinstance(claim_summary, str):
                raise _Refusal(
                    "invalid_parameter", "claim_summary must be a string", "claim_summary"
                )
            doc = self._document(source_reference)
            revision = self._revision_of(doc, revision_id)
            if doc.status != "active":
                raise _Refusal(
                    "document_retired",
                    f"Document {doc.source_reference} is retired; no new checks can be recorded on it",
                    "source_reference",
                )
            if revision.status != "current" or doc.current_revision_id != revision.revision_id:
                raise _Refusal(
                    "revision_not_current",
                    f"Revision {revision.revision_id} is {revision.status}; record the check against "
                    f"the current revision {doc.current_revision_id} or use recheck_quote_check",
                    "revision_id",
                )
            anchor, range_anchor = self._validate_anchor(
                revision, anchor_type, page_anchor, timecode_range
            )
            wording = self._require_wording(revision, anchor, range_anchor, checked_wording)
            event = self._covering_open(revision.revision_id, anchor, range_anchor)
            now = self._now_iso()
            seq, reference = self._next_check_reference()
            check = QuoteCheck(
                quote_check_reference=reference,
                assignment_reference=assignment_reference,
                story_reference=story_reference,
                source_reference=doc.source_reference,
                revision_id=revision.revision_id,
                anchor_type=anchor_type,
                page_anchor=anchor,
                timecode_range=range_anchor,
                checked_wording=wording,
                document_language=doc.language,
                claim_summary=claim_summary,
                checked_at=now,
                opened_at=event.opened_at,
                status="current",
                citable=True,
                events=[
                    CheckEvent(event="opened", at=event.opened_at),
                    CheckEvent(event="recorded", at=now),
                ],
            )
            self.config.check_seq = seq
            self.config.checks[reference] = check
            return self._serialize_check(check)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def correct_quote_check(
        self,
        quote_check_reference: str,
        reason_code: str,
        note: str,
        page_anchor: Optional[dict] = None,
        timecode_range: Optional[dict] = None,
        checked_wording: Optional[str] = None,
        claim_summary: Optional[str] = None,
        assignment_reference: Optional[str] = None,
        story_reference: Optional[str] = None,
    ) -> dict:
        """Append an audited correction to a current or stale check, keeping the original values readable.

        Changing the anchor or wording re-validates them against the same stored revision exactly
        as at recording. Status and citable are never changed: correcting a stale check leaves it
        uncitable until recheck_quote_check mints its replacement.

        Args:
            quote_check_reference: Check to repair, from record_quote_check or list_quote_checks.
            reason_code: mis_keyed_anchor, mis_keyed_wording, wrong_peer_key or
                claim_summary_clarified.
            note: What was wrong and what the corrected value is.
            page_anchor: Corrected {page, line_start, line_end}; omit to leave the anchor unchanged.
            timecode_range: Corrected {start, end} timecodes; omit to leave the anchor unchanged.
            checked_wording: Corrected exact wording, verbatim at the anchor of the same revision.
            claim_summary: Corrected statement of what the story attributes to this source.
            assignment_reference: Corrected opaque TipLine assignment key.
            story_reference: Corrected opaque StoryDesk story key.

        Returns:
            A dict with quote_check_reference, unchanged status and citable, the current anchor and
            wording, and the correction entry carrying corrected_at, reason_code, note, before and
            after.
        """
        try:
            check = self._check(quote_check_reference)
            if check.status not in ("current", "stale"):
                raise _Refusal(
                    "check_not_correctable",
                    f"Quote check {check.quote_check_reference} is {check.status} and cannot be "
                    f"corrected; record a fresh check instead",
                    "quote_check_reference",
                )
            if reason_code not in CORRECTION_REASONS:
                raise _Refusal(
                    "invalid_parameter",
                    "reason_code is not in the correction catalogue",
                    "reason_code",
                )
            if not isinstance(note, str):
                raise _Refusal("invalid_parameter", "note must be a string", "note")
            if page_anchor is not None and check.anchor_type != "page_anchor":
                raise _Refusal(
                    "anchor_type_mismatch",
                    f"Quote check {check.quote_check_reference} uses anchor_type "
                    f"{check.anchor_type}; correct it with timecode_range",
                    "page_anchor",
                )
            if timecode_range is not None and check.anchor_type != "timecode_range":
                raise _Refusal(
                    "anchor_type_mismatch",
                    f"Quote check {check.quote_check_reference} uses anchor_type "
                    f"{check.anchor_type}; correct it with page_anchor",
                    "timecode_range",
                )
            if page_anchor is not None and timecode_range is not None:
                raise _Refusal(
                    "invalid_parameter",
                    "supply only the anchor form this check uses",
                    "page_anchor",
                )
            for name, value in (
                ("checked_wording", checked_wording),
                ("claim_summary", claim_summary),
                ("assignment_reference", assignment_reference),
                ("story_reference", story_reference),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal(
                        "invalid_parameter", f"{name} must be a string or omitted", name
                    )
            if (
                page_anchor is None
                and timecode_range is None
                and checked_wording is None
                and claim_summary is None
                and assignment_reference is None
                and story_reference is None
            ):
                raise _Refusal(
                    "invalid_parameter",
                    "supply at least one corrected value",
                    "checked_wording",
                )
            revision = self.config.revisions.get(check.revision_id)
            if revision is None:
                raise _Refusal(
                    "revision_not_found",
                    f"Revision {check.revision_id} of quote check "
                    f"{check.quote_check_reference} is missing",
                    "quote_check_reference",
                )
            anchor = check.page_anchor
            range_anchor = check.timecode_range
            if page_anchor is not None or timecode_range is not None:
                anchor, range_anchor = self._validate_anchor(
                    revision, check.anchor_type, page_anchor, timecode_range
                )
            wording = check.checked_wording
            if checked_wording is not None:
                wording = self._require_wording(revision, anchor, range_anchor, checked_wording)
            before = CorrectionChange()
            after = CorrectionChange()
            if page_anchor is not None:
                before.page_anchor = check.page_anchor
                after.page_anchor = anchor
            if timecode_range is not None:
                before.timecode_range = check.timecode_range
                after.timecode_range = range_anchor
            if checked_wording is not None:
                before.checked_wording = check.checked_wording
                after.checked_wording = wording
            if claim_summary is not None:
                before.claim_summary = check.claim_summary
                after.claim_summary = claim_summary
            if assignment_reference is not None:
                before.assignment_reference = check.assignment_reference
                after.assignment_reference = assignment_reference
            if story_reference is not None:
                before.story_reference = check.story_reference
                after.story_reference = story_reference
            now = self._now_iso()
            check.page_anchor = anchor
            check.timecode_range = range_anchor
            check.checked_wording = wording
            if claim_summary is not None:
                check.claim_summary = claim_summary
            if assignment_reference is not None:
                check.assignment_reference = assignment_reference
            if story_reference is not None:
                check.story_reference = story_reference
            entry = CheckCorrection(
                corrected_at=now, reason_code=reason_code, note=note, before=before, after=after
            )
            check.corrections.append(entry)
            check.events.append(CheckEvent(event="corrected", at=now))
            return {
                "quote_check_reference": check.quote_check_reference,
                "status": check.status,
                "citable": CITABLE_BY_STATUS.get(check.status, False),
                "revision_id": check.revision_id,
                "anchor_type": check.anchor_type,
                "page_anchor": check.page_anchor.model_dump() if check.page_anchor else None,
                "timecode_range": check.timecode_range.model_dump()
                if check.timecode_range
                else None,
                "checked_wording": check.checked_wording,
                "claim_summary": check.claim_summary,
                "assignment_reference": check.assignment_reference,
                "story_reference": check.story_reference,
                "correction": entry.model_dump(),
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def withdraw_quote_check(
        self, quote_check_reference: str, reason_code: str, note: str
    ) -> dict:
        """Terminally retract a current or stale check so it stops being citable, keeping it readable.

        Args:
            quote_check_reference: Check to withdraw, from list_quote_checks or get_quote_check.
            reason_code: wording_mismatch, wrong_anchor, wrong_document, duplicate_check or
                source_no_longer_supports_claim.
            note: Explanation stored with the withdrawal.

        Returns:
            A dict with quote_check_reference, status withdrawn, citable false, status_reason_code,
            status_changed_at, revision_id, the retained checked_wording and the note.
        """
        try:
            check = self._check(quote_check_reference)
            if check.status not in ("current", "stale"):
                raise _Refusal(
                    "check_not_withdrawable",
                    f"Quote check {check.quote_check_reference} is already {check.status}",
                    "quote_check_reference",
                )
            if reason_code not in WITHDRAWAL_REASONS:
                raise _Refusal(
                    "invalid_parameter",
                    "reason_code is not in the withdrawal catalogue",
                    "reason_code",
                )
            if not isinstance(note, str):
                raise _Refusal("invalid_parameter", "note must be a string", "note")
            now = self._now_iso()
            check.status = "withdrawn"
            check.citable = False
            check.status_reason_code = reason_code
            check.status_changed_at = now
            check.status_note = note
            check.events.append(CheckEvent(event="withdrawn", at=now))
            return {
                "quote_check_reference": check.quote_check_reference,
                "status": check.status,
                "citable": CITABLE_BY_STATUS.get(check.status, False),
                "status_reason_code": check.status_reason_code,
                "status_changed_at": check.status_changed_at,
                "revision_id": check.revision_id,
                "checked_wording": check.checked_wording,
                "note": note,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def recheck_quote_check(
        self,
        quote_check_reference: str,
        revision_id: str,
        anchor_type: str,
        checked_wording: str,
        page_anchor: Optional[dict] = None,
        timecode_range: Optional[dict] = None,
        claim_summary: Optional[str] = None,
        story_reference: Optional[str] = None,
    ) -> dict:
        """Verify a stale claim against the current revision and mint its replacement check.

        The stale check becomes replaced and uncitable, keeping its original wording and anchor
        readable, and the new check carries replaces_check_reference. The replacement revision
        must be the document's current revision and must have been opened at a range covering the
        new anchor. If the reissued text no longer supports the claim, withdraw the old check
        instead with reason source_no_longer_supports_claim.

        Args:
            quote_check_reference: The stale check to recover, from list_quote_checks status stale.
            revision_id: Replacement revision; must be the document's current revision.
            anchor_type: page_anchor or timecode_range, matching the document kind.
            checked_wording: The wording as it now appears in the replacement revision.
            page_anchor: Required for page_anchor: {page, line_start, line_end}.
            timecode_range: Required for timecode_range: {start, end} inside one cue.
            claim_summary: Optional updated claim summary; defaults to the stale check's summary.
            story_reference: Optional updated StoryDesk story key; defaults to the stale value.

        Returns:
            A dict with the new quote_check_reference, replaces_check_reference, revision identity,
            anchor, wording, checked_at, opened_at, status current and citable true, plus
            replaced_check showing the stale check now replaced and uncitable.
        """
        try:
            old = self._check(quote_check_reference)
            if old.status != "stale":
                raise _Refusal(
                    "check_not_stale",
                    f"Quote check {old.quote_check_reference} is {old.status}; only a stale check can "
                    f"be rechecked",
                    "quote_check_reference",
                )
            doc = self._document(old.source_reference)
            revision = self._revision_of(doc, revision_id)
            if doc.status != "active" or revision.status != "current":
                raise _Refusal(
                    "revision_not_current",
                    f"Revision {revision.revision_id} is {revision.status}; recheck against the "
                    f"document's current revision",
                    "revision_id",
                )
            if doc.current_revision_id != revision.revision_id:
                raise _Refusal(
                    "revision_not_current",
                    f"Revision {revision.revision_id} is not the current revision of "
                    f"{doc.source_reference}; use {doc.current_revision_id}",
                    "revision_id",
                )
            if claim_summary is not None and not isinstance(claim_summary, str):
                raise _Refusal(
                    "invalid_parameter", "claim_summary must be a string", "claim_summary"
                )
            if story_reference is not None and not isinstance(story_reference, str):
                raise _Refusal(
                    "invalid_parameter", "story_reference must be a string or null", "story_reference"
                )
            anchor, range_anchor = self._validate_anchor(
                revision, anchor_type, page_anchor, timecode_range
            )
            wording = self._require_wording(revision, anchor, range_anchor, checked_wording)
            event = self._covering_open(revision.revision_id, anchor, range_anchor)
            now = self._now_iso()
            seq, reference = self._next_check_reference()
            replacement = QuoteCheck(
                quote_check_reference=reference,
                assignment_reference=old.assignment_reference,
                story_reference=story_reference if story_reference is not None else old.story_reference,
                source_reference=doc.source_reference,
                revision_id=revision.revision_id,
                anchor_type=anchor_type,
                page_anchor=anchor,
                timecode_range=range_anchor,
                checked_wording=wording,
                document_language=doc.language,
                claim_summary=claim_summary if claim_summary is not None else old.claim_summary,
                checked_at=now,
                opened_at=event.opened_at,
                status="current",
                citable=True,
                replaces_check_reference=old.quote_check_reference,
                events=[
                    CheckEvent(event="opened", at=event.opened_at),
                    CheckEvent(event="recorded", at=now),
                ],
            )
            old.status = "replaced"
            old.citable = False
            old.status_reason_code = "source_revision_superseded"
            old.status_changed_at = now
            old.replaced_by_check_reference = reference
            old.events.append(CheckEvent(event="replaced", at=now))
            self.config.check_seq = seq
            self.config.checks[reference] = replacement
            payload = self._serialize_check(replacement)
            payload["replaces_check_reference"] = old.quote_check_reference
            payload["replaced_check"] = {
                "quote_check_reference": old.quote_check_reference,
                "status": old.status,
                "citable": CITABLE_BY_STATUS.get(old.status, False),
                "revision_id": old.revision_id,
                "checked_wording": old.checked_wording,
                "page_anchor": old.page_anchor.model_dump() if old.page_anchor else None,
                "timecode_range": old.timecode_range.model_dump()
                if old.timecode_range
                else None,
                "replaced_by_check_reference": old.replaced_by_check_reference,
                "status_reason_code": old.status_reason_code,
                "status_changed_at": old.status_changed_at,
            }
            return payload
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_quote_check(self, quote_check_reference: str) -> dict:
        """Read one full quote check with its status, citable flag, links and audit trails.

        Args:
            quote_check_reference: Check reference such as QC-0001, from list_quote_checks or a
                story revision's citations.

        Returns:
            A dict with the assignment and story keys, source and revision identity with the
            revision's number and status, the anchor, exact checked_wording, document_language,
            claim_summary, checked_at, opened_at, status, citable, status_reason_code,
            status_changed_at, replacement links, corrections and events.
        """
        try:
            check = self._check(quote_check_reference)
            payload = self._serialize_check(check)
            revision = self.config.revisions.get(check.revision_id)
            payload["revision_number"] = revision.revision_number if revision else None
            payload["revision_status"] = revision.status if revision else None
            doc = self.config.documents.get(check.source_reference)
            payload["document_status"] = doc.status if doc else None
            return payload
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_quote_checks(
        self,
        assignment_reference: Optional[str] = None,
        story_reference: Optional[str] = None,
        source_reference: Optional[str] = None,
        status: Optional[str] = None,
        check_references: Optional[List[str]] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """List checks by assignment, story, source or status, each row carrying status and citable.

        Filters combine with AND. check_references accepts an explicit batch so a caller holding a
        story revision's citations can read them in one call. This is how an editor confirms that
        every cited quotation still cites a current check.

        Args:
            assignment_reference: Optional opaque TipLine assignment key filter.
            story_reference: Optional opaque StoryDesk story key filter.
            source_reference: Optional document reference filter, e.g. SRC-0001.
            status: Optional status filter: current, stale, replaced, withdrawn or retired.
            check_references: Optional explicit batch of quote_check_reference values to read.
            page: 1-based result page; defaults to 1.
            per_page: Rows per page, 1-50; defaults to 20.

        Returns:
            A dict with results (reference, assignment and story keys, source and revision identity,
            anchor, checked_wording, claim_summary, checked_at, status, citable and replacement
            link) and meta (page, per_page, total, total_pages).
        """
        try:
            for name, value in (
                ("assignment_reference", assignment_reference),
                ("story_reference", story_reference),
                ("source_reference", source_reference),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal(
                        "invalid_parameter", f"{name} must be a string", name
                    )
            if status is not None and status not in CHECK_STATUSES:
                raise _Refusal(
                    "invalid_parameter", "status is not in the check status catalogue", "status"
                )
            wanted: Optional[List[str]] = None
            if check_references is not None:
                if not isinstance(check_references, list) or any(
                    not isinstance(ref, str) for ref in check_references
                ):
                    raise _Refusal(
                        "invalid_parameter",
                        "check_references must be an array of quote check references",
                        "check_references",
                    )
                wanted = list(check_references)
            rows: List[dict] = []
            for check in self.config.checks.values():
                if wanted is not None and check.quote_check_reference not in wanted:
                    continue
                if (
                    assignment_reference is not None
                    and check.assignment_reference != assignment_reference
                ):
                    continue
                if story_reference is not None and check.story_reference != story_reference:
                    continue
                if source_reference is not None and check.source_reference != source_reference:
                    continue
                if status is not None and check.status != status:
                    continue
                rows.append(self._serialize_check_row(check))
            rows.sort(key=lambda row: row["quote_check_reference"], reverse=True)
            rows.sort(key=lambda row: row["checked_at"], reverse=True)
            results, meta = _paginate(
                rows,
                page if page is not None else 1,
                per_page if per_page is not None else 20,
            )
            return {"results": results, "meta": meta}
        except _Refusal as refusal:
            return refusal.payload


DATABASE_SCHEMA = [
    PageAnchor,
    TimecodeRange,
    SourceDocument,
    SourceRevision,
    Passage,
    CheckEvent,
    CorrectionChange,
    CheckCorrection,
    QuoteCheck,
    SourceOpenEvent,
    MainModel,
]

TOOL_CLASS = SourceIndex
