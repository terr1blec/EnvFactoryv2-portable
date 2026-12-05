"""CopyDesk: the Arden Falls assigning editor's review and publication desk."""

from copy import deepcopy
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo ships with supported runtimes
    from zoneinfo import ZoneInfo

    _NY_ZONE = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NY_ZONE = None


EDITIONS = [
    {"code": "en", "label": "English", "language_tag": "en-US", "primary": True},
    {"code": "es", "label": "Spanish", "language_tag": "es-US", "primary": False},
]
LANGUAGE_TAGS = {"en": "en-US", "es": "es-US"}
PRIMARY_EDITION = "en"
DECISION_CODES = ["returned", "approved"]
RETURN_REASON_CODES = [
    "STALE_SOURCE",
    "UNCITED_ATTRIBUTION",
    "TRANSLATION_BASIS_MISSING",
    "CITATION_SET_MISMATCH",
    "QUOTE_WORDING_MISMATCH",
    "FIGURE_ERROR",
    "FACTUAL_ERROR",
    "STYLE",
    "HEADLINE",
    "BYLINE",
    "LATE_FILING",
]
APPROVAL_REASON_CODES = ["SOURCES_CURRENT", "TRANSLATION_CURRENT"]
QUOTE_CHECK_STANDINGS = ["citable", "stale", "withdrawn", "superseded"]
ORDER_STATUSES = ["ordered", "withdrawn", "superseded"]
ORDER_WITHDRAWAL_REASON_CODES = [
    "STALE_SOURCE",
    "SCHEDULE_ERROR",
    "EDITOR_HOLD",
    "STORY_KILLED",
    "SUPERSEDED_BY_APPROVAL",
]
ORDER_CORRECTION_REASON_CODES = ["SCHEDULE_ERROR", "EDITION_ERROR"]
CORRECTION_KINDS = ["correction", "clarification"]
CORRECTION_REASON_CODES = [
    "SOURCE_REISSUED",
    "FIGURE_ERROR",
    "ATTRIBUTION_ERROR",
    "TRANSLATION_ERROR",
    "FACTUAL_ERROR",
]
CORRECTION_WITHDRAWAL_REASON_CODES = ["WRONG_EDITION", "WRONG_POST", "WORDING_ERROR"]
POST_EDITION_STATES = ["scheduled", "published"]
EDITION_PLAN_STATUSES = ["required", "revision_approved", "ordered", "published"]
TIME_ZONE_INFO = {
    "name": "America/New_York",
    "july_2026_offset": "-04:00",
    "example_local": "2026-07-21T06:00:00-04:00",
    "example_utc": "2026-07-21T10:00:00Z",
}
REFERENCE_DATA = {
    "editions": EDITIONS,
    "decision_codes": DECISION_CODES,
    "return_reason_codes": RETURN_REASON_CODES,
    "approval_reason_codes": APPROVAL_REASON_CODES,
    "quote_check_standings": QUOTE_CHECK_STANDINGS,
    "order_statuses": ORDER_STATUSES,
    "order_withdrawal_reason_codes": ORDER_WITHDRAWAL_REASON_CODES,
    "order_correction_reason_codes": ORDER_CORRECTION_REASON_CODES,
    "correction_kinds": CORRECTION_KINDS,
    "correction_reason_codes": CORRECTION_REASON_CODES,
    "correction_withdrawal_reason_codes": CORRECTION_WITHDRAWAL_REASON_CODES,
    "post_edition_states": POST_EDITION_STATES,
    "edition_plan_statuses": EDITION_PLAN_STATUSES,
    "time_zone": TIME_ZONE_INFO,
}
ACTOR = "assigning editor"

EditionCode = Literal["en", "es"]
StandingCode = Literal["citable", "stale", "withdrawn", "superseded"]
OrderStatusCode = Literal["ordered", "withdrawn", "superseded"]
SubmissionStatusCode = Literal["submitted", "returned", "approved"]
PostStateCode = Literal["scheduled", "published"]
CorrectionStatusCode = Literal["approved", "withdrawn"]
CorrectionKindCode = Literal["correction", "clarification"]

NestedValue = Union[str, int, float, bool, None, Dict[str, Union[str, int, None]]]
CitationInput = Dict[str, NestedValue]


class CitationPageAnchor(BaseModel):
    page: int = Field(description="Page number of the opened source document.")
    line_start: int = Field(description="First line of the checked passage on that page.")
    line_end: int = Field(description="Last line of the checked passage on that page.")


class CitationTimecodeRange(BaseModel):
    start: str = Field(description="Start timecode of the checked transcript segment.")
    end: str = Field(description="End timecode of the checked transcript segment.")


class Citation(BaseModel):
    quote_check_reference: str = Field(description="SourceIndex quote-check reference cited.")
    source_reference: str = Field(description="SourceIndex result reference the check was recorded against.")
    source_revision_id: str = Field(description="Revision of the source the check was recorded against.")
    anchor_type: Literal["page", "timecode"] = Field(description="page or timecode anchor kind.")
    page_anchor: Optional[CitationPageAnchor] = Field(default=None, description="Page anchor when anchor_type is page.")
    timecode_range: Optional[CitationTimecodeRange] = Field(
        default=None, description="Transcript timecode range when anchor_type is timecode."
    )
    checked_wording: str = Field(description="Exact wording verified against the source.")
    check_language: str = Field(description="Language of the checked wording.")
    quoted_wording: str = Field(description="This edition's own wording of the quotation.")
    claim_summary: str = Field(default="", description="Short description of the attributed claim.")
    standing_at_submission: str = Field(default="citable", description="Governing standing frozen at submission.")


class ReviewSubmission(BaseModel):
    revision_reference: str = Field(description="StoryDesk revision identity; unique, immutable.")
    story_reference: str = Field(description="StoryDesk story case reference.")
    assignment_reference: str = Field(description="TipLine assignment the story case was opened from.")
    slug: str = Field(description="Story slug inherited from the assignment.")
    revision_number: int = Field(ge=1, description="Numbered revision within the story.")
    edition: EditionCode = Field(description="en (English) or es (Spanish).")
    language_tag: str = Field(description="en-US or es-US, derived from edition.")
    byline: str = Field(description="Reporter byline as submitted.")
    headline: str = Field(description="Headline frozen at submission.")
    body: str = Field(description="Body text frozen at submission.")
    translated_by: Optional[str] = Field(default=None, description="Translator identity; null for en.")
    derived_from_revision_reference: Optional[str] = Field(
        default=None, description="Approved English revision an es submission was translated from."
    )
    submitted_at: str = Field(description="RFC 3339 instant StoryDesk submitted the revision.")
    filing_due_at: str = Field(description="RFC 3339 filing deadline inherited from the assignment.")
    late_submission: bool = Field(description="Lateness as asserted by StoryDesk; stored unchanged.")
    verification_questions: List[str] = Field(default_factory=list, description="Frozen open questions; never citations.")
    citations: List[Citation] = Field(default_factory=list, description="One entry per attributed claim.")
    status: SubmissionStatusCode = Field(default="submitted", description="submitted, returned or approved.")


class QuoteCheckStanding(BaseModel):
    quote_check_reference: str = Field(description="SourceIndex quote-check reference.")
    status: StandingCode = Field(description="citable, stale, withdrawn or superseded.")
    source_revision_id: str = Field(description="Source revision the standing refers to.")
    effective_at: str = Field(description="RFC 3339 instant the standing takes effect.")
    recorded_at: str = Field(description="RFC 3339 instant CopyDesk mirrored the row.")
    note: Optional[str] = Field(default=None, description="SourceIndex short reason.")
    governing: bool = Field(default=True, description="True only for the latest effective row per check.")


class ReviewDecision(BaseModel):
    decision_reference: str = Field(description="CopyDesk-minted decision identity.")
    revision_reference: str = Field(description="Submission decided.")
    edition: EditionCode = Field(description="Edition of the decided submission.")
    decision: Literal["returned", "approved"] = Field(description="returned or approved.")
    reason_code: str = Field(description="Decision reason code from the closed catalog.")
    note: Optional[str] = Field(default=None, description="Editor reasoning; required for a return.")
    required_fixes: List[str] = Field(default_factory=list, description="Return only: fixes the reporter must make.")
    decided_at: str = Field(description="RFC 3339 instant of the decision.")
    decided_by: str = Field(description="The signed-in assigning editor.")


class EditionPlanEntry(BaseModel):
    edition: EditionCode = Field(description="Edition label.")
    language_tag: str = Field(description="en-US or es-US.")
    translation_required: bool = Field(default=False, description="Whether a translation is required for this edition.")
    status: Literal["required", "revision_approved", "ordered", "published"] = Field(
        default="required", description="Derived plan status for this edition."
    )
    approved_revision_reference: Optional[str] = Field(default=None, description="Approved revision for this edition.")
    translation_basis_revision_reference: Optional[str] = Field(
        default=None, description="Approved English revision a translation must derive from."
    )
    updated_at: str = Field(description="RFC 3339 instant of the last change to this entry.")


class EditionPlan(BaseModel):
    story_reference: str = Field(description="Story the plan belongs to; one plan per story.")
    primary_edition: EditionCode = Field(default=PRIMARY_EDITION, description="Always en; English is primary.")
    required_editions: List[EditionPlanEntry] = Field(default_factory=list, description="Per-edition plan entries.")
    updated_at: str = Field(description="RFC 3339 instant of the last plan change.")


class OrderCorrection(BaseModel):
    reason_code: str = Field(description="SCHEDULE_ERROR or EDITION_ERROR.")
    previous_scheduled_publish_local: str = Field(description="Scheduled local time before the correction.")
    previous_edition: EditionCode = Field(description="Edition label before the correction.")
    corrected_at: str = Field(description="RFC 3339 instant of the correction.")


class PublicationOrder(BaseModel):
    order_reference: str = Field(description="CopyDesk-minted order identity.")
    story_reference: str = Field(description="Story being published.")
    edition: EditionCode = Field(description="Edition ordered.")
    language_tag: str = Field(description="en-US or es-US.")
    approved_revision_reference: str = Field(description="Revision this edition was approved from.")
    decision_reference: str = Field(description="The approval decision authorizing this order.")
    scheduled_publish_local: str = Field(description="Scheduled publication in Arden Falls local time with offset.")
    scheduled_publish_utc: str = Field(description="The same instant in UTC.")
    status: OrderStatusCode = Field(default="ordered", description="ordered, withdrawn or superseded.")
    carried_correction_reference: Optional[str] = Field(
        default=None, description="Approved correction carried by this still-scheduled edition."
    )
    issued_at: str = Field(description="RFC 3339 instant the order was issued.")
    issued_by: str = Field(description="The signed-in assigning editor.")
    withdrawn_at: Optional[str] = Field(default=None, description="RFC 3339 instant of withdrawal.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Withdrawal reason code.")
    note: Optional[str] = Field(default=None, description="Short note recorded with a withdrawal.")
    corrections: List[OrderCorrection] = Field(default_factory=list, description="Audited order corrections, oldest first.")


class PostStateHistory(BaseModel):
    state: PostStateCode = Field(description="scheduled or published.")
    order_reference: str = Field(description="Order this state answers.")
    approved_revision_reference: str = Field(description="Revision the edition came from.")
    published_at_local: Optional[str] = Field(default=None, description="Publication instant in local time.")
    published_at_utc: Optional[str] = Field(default=None, description="Publication instant in UTC.")
    recorded_at: str = Field(description="RFC 3339 instant CopyDesk mirrored the state.")


class PostEditionRecord(BaseModel):
    post_reference: str = Field(description="FrontPage public post identity.")
    story_reference: str = Field(description="Story the post carries.")
    edition: EditionCode = Field(description="Edition this record concerns.")
    language_tag: str = Field(description="en-US or es-US.")
    order_reference: str = Field(description="The CopyDesk order this record answers.")
    approved_revision_reference: str = Field(description="Revision the scheduled or published edition came from.")
    state: PostStateCode = Field(description="scheduled or published.")
    published_at_local: Optional[str] = Field(default=None, description="Publication instant in local time.")
    published_at_utc: Optional[str] = Field(default=None, description="Publication instant in UTC.")
    correction_applied_reference: Optional[str] = Field(
        default=None, description="Correction the published version already carries."
    )
    recorded_at: str = Field(description="RFC 3339 instant CopyDesk mirrored the state.")
    history: List[PostStateHistory] = Field(default_factory=list, description="Prior states, oldest first.")


class CorrectionApproval(BaseModel):
    correction_reference: str = Field(description="CopyDesk-minted correction identity.")
    post_reference: str = Field(description="The single public post corrected.")
    story_reference: str = Field(description="Story the post carries.")
    edition: EditionCode = Field(description="Edition the correction binds to.")
    language_tag: str = Field(description="en-US or es-US.")
    correction_kind: CorrectionKindCode = Field(description="correction or clarification.")
    approved_wording: str = Field(description="Exact text FrontPage attaches.")
    reason_code: str = Field(description="Correction reason code.")
    note: Optional[str] = Field(default=None, description="Editor explanation of what was wrong and what is right.")
    target_state_at_approval: PostStateCode = Field(description="Post state stamped at approval time.")
    approved_at: str = Field(description="RFC 3339 instant of approval.")
    approved_by: str = Field(description="The signed-in assigning editor.")
    attached_at: Optional[str] = Field(default=None, description="RFC 3339 instant FrontPage attached the wording.")
    status: CorrectionStatusCode = Field(default="approved", description="approved or withdrawn.")
    withdrawn_at: Optional[str] = Field(default=None, description="RFC 3339 instant of withdrawal.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Withdrawal reason code.")
    withdrawal_note: Optional[str] = Field(default=None, description="Short note recorded with the withdrawal.")
    superseded_by_correction_reference: Optional[str] = Field(
        default=None, description="Replacement correction approval."
    )


class ReviewEvent(BaseModel):
    event_reference: str = Field(description="Monotonic event identity.")
    occurred_at: str = Field(description="RFC 3339 instant from the environment clock.")
    actor: str = Field(default=ACTOR, description="The signed-in assigning editor.")
    event_type: Literal[
        "submission_recorded",
        "standing_recorded",
        "revision_returned",
        "revision_approved",
        "edition_plan_changed",
        "order_issued",
        "order_corrected",
        "order_withdrawn",
        "post_state_recorded",
        "correction_approved",
        "correction_withdrawn",
    ] = Field(description="Kind of mutation recorded.")
    subject_reference: str = Field(description="Revision, order, post+edition or correction the event concerns.")
    story_reference: Optional[str] = Field(default=None, description="Story the event belongs to, when known.")
    detail: str = Field(default="", description="Short human-readable detail.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Environment clock, RFC 3339.")
    decision_seq: int = Field(default=0, description="Last issued decision number.")
    order_seq: int = Field(default=0, description="Last issued order number.")
    correction_seq: int = Field(default=0, description="Last issued correction number.")
    event_seq: int = Field(default=0, description="Last issued event number.")
    review_submissions: Dict[str, ReviewSubmission] = Field(default_factory=dict)
    quote_check_standings: List[QuoteCheckStanding] = Field(default_factory=list)
    decisions: Dict[str, ReviewDecision] = Field(default_factory=dict)
    edition_plans: Dict[str, EditionPlan] = Field(default_factory=dict)
    publication_orders: Dict[str, PublicationOrder] = Field(default_factory=dict)
    post_edition_records: Dict[str, PostEditionRecord] = Field(default_factory=dict)
    corrections: Dict[str, CorrectionApproval] = Field(default_factory=dict)
    review_events: List[ReviewEvent] = Field(default_factory=list)


AUTHORING_POLICY = {
    "seed": [
        "/review_submissions",
        "/quote_check_standings",
        "/edition_plans",
        "/decisions",
        "/publication_orders",
        "/post_edition_records",
        "/corrections",
    ],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {
        "/review_submissions": {"key": "revision_reference"},
        "/edition_plans": {"key": "story_reference"},
        "/decisions": {
            "key": "decision_reference",
            "counter": "/decision_seq",
            "counter_prefix": "dec_",
            "counter_offset": 0,
        },
        "/publication_orders": {
            "key": "order_reference",
            "counter": "/order_seq",
            "counter_prefix": "ord_",
            "counter_offset": 0,
        },
        "/corrections": {
            "key": "correction_reference",
            "counter": "/correction_seq",
            "counter_prefix": "cor_",
            "counter_offset": 0,
        },
    },
}


def _nth_sunday(year: int, month: int, n: int) -> int:
    first = datetime(year, month, 1, tzinfo=timezone.utc)
    return 1 + ((6 - first.weekday()) % 7) + 7 * (n - 1)


def _ny_offset_seconds(instant: datetime) -> int:
    utc = instant.astimezone(timezone.utc)
    if _NY_ZONE is not None:
        return int(utc.astimezone(_NY_ZONE).utcoffset().total_seconds())
    year = utc.year
    start = datetime(year, 3, _nth_sunday(year, 3, 2), 7, tzinfo=timezone.utc)
    end = datetime(year, 11, _nth_sunday(year, 11, 1), 6, tzinfo=timezone.utc)
    return -4 * 3600 if start <= utc < end else -5 * 3600


def _parse_instant(value) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("must be an RFC 3339 date-time string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("must be an RFC 3339 date-time string") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("must include a UTC offset")
    return parsed


def _fmt_utc(instant: datetime) -> str:
    return instant.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _resolve_local(value):
    """Parse an Arden Falls local time, returning (parsed, utc_instant)."""
    parsed = _parse_instant(value)
    instant = parsed.astimezone(timezone.utc)
    if int(parsed.utcoffset().total_seconds()) != _ny_offset_seconds(instant):
        raise ValueError("offset does not match America/New_York at that instant")
    return parsed, instant


def _sort_instant(value) -> datetime:
    try:
        return _parse_instant(value)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field:
        error["field"] = field
    return {"error": error, "success": False}


def _require_text(value, field: str, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    if not allow_blank and not value.strip():
        raise ValueError(f"{field} must not be blank")
    return value


def _require_int(value, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    if value < minimum:
        raise ValueError(f"{field} must be at least {minimum}")
    return value


def _parse_citation(raw, index: int) -> Citation:
    prefix = f"citations[{index}]"
    if not isinstance(raw, dict):
        raise ValueError(f"{prefix} must be an object")
    anchor_type = raw.get("anchor_type")
    if anchor_type not in ("page", "timecode"):
        raise ValueError(f"{prefix}.anchor_type must be page or timecode")
    page_anchor = None
    timecode_range = None
    if anchor_type == "page":
        page_raw = raw.get("page_anchor")
        if not isinstance(page_raw, dict):
            raise ValueError(f"{prefix}.page_anchor is required for a page anchor")
        page_anchor = CitationPageAnchor(
            page=_require_int(page_raw.get("page"), f"{prefix}.page_anchor.page"),
            line_start=_require_int(page_raw.get("line_start"), f"{prefix}.page_anchor.line_start"),
            line_end=_require_int(page_raw.get("line_end"), f"{prefix}.page_anchor.line_end"),
        )
        if page_anchor.line_end < page_anchor.line_start:
            raise ValueError(f"{prefix}.page_anchor.line_end must not precede line_start")
    else:
        timecode_raw = raw.get("timecode_range")
        if not isinstance(timecode_raw, dict):
            raise ValueError(f"{prefix}.timecode_range is required for a timecode anchor")
        timecode_range = CitationTimecodeRange(
            start=_require_text(timecode_raw.get("start"), f"{prefix}.timecode_range.start"),
            end=_require_text(timecode_raw.get("end"), f"{prefix}.timecode_range.end"),
        )
    claim_summary = raw.get("claim_summary")
    if claim_summary is None:
        claim_summary = ""
    if not isinstance(claim_summary, str):
        raise ValueError(f"{prefix}.claim_summary must be a string")
    return Citation(
        quote_check_reference=_require_text(raw.get("quote_check_reference"), f"{prefix}.quote_check_reference"),
        source_reference=_require_text(raw.get("source_reference"), f"{prefix}.source_reference"),
        source_revision_id=_require_text(raw.get("source_revision_id"), f"{prefix}.source_revision_id"),
        anchor_type=anchor_type,
        page_anchor=page_anchor,
        timecode_range=timecode_range,
        checked_wording=_require_text(raw.get("checked_wording"), f"{prefix}.checked_wording"),
        check_language=_require_text(raw.get("check_language"), f"{prefix}.check_language"),
        quoted_wording=_require_text(raw.get("quoted_wording"), f"{prefix}.quoted_wording"),
        claim_summary=claim_summary,
    )


def _governing_standing(cfg, quote_check_reference: str) -> Optional[QuoteCheckStanding]:
    best = None
    for row in cfg.quote_check_standings:
        if row.quote_check_reference != quote_check_reference:
            continue
        if best is None or _sort_instant(row.effective_at) >= _sort_instant(best.effective_at):
            best = row
    return best


def _standing_status(cfg, quote_check_reference: str) -> str:
    row = _governing_standing(cfg, quote_check_reference)
    return row.status if row is not None else "citable"


def _stale_count(cfg, submission) -> int:
    return sum(1 for citation in submission.citations if _standing_status(cfg, citation.quote_check_reference) != "citable")


def _citation_set(cfg, submission) -> List[str]:
    return sorted({citation.quote_check_reference for citation in submission.citations})


def _approved_english_revision(cfg, story_reference: str) -> Optional[ReviewSubmission]:
    approved = [
        sub
        for sub in cfg.review_submissions.values()
        if sub.story_reference == story_reference
        and sub.edition == "en"
        and sub.status == "approved"
    ]
    if not approved:
        return None
    approved.sort(key=lambda sub: (sub.revision_number, sub.revision_reference))
    return approved[-1]


def _approval_decision(cfg, revision_reference: str) -> Optional[ReviewDecision]:
    matches = [
        decision
        for decision in cfg.decisions.values()
        if decision.revision_reference == revision_reference and decision.decision == "approved"
    ]
    if not matches:
        return None
    matches.sort(key=lambda decision: (_sort_instant(decision.decided_at), decision.decision_reference))
    return matches[-1]


def _post_key(post_reference: str, edition: str) -> str:
    return f"{post_reference}::{edition}"


def _plan_entry(plan, edition: str) -> Optional[EditionPlanEntry]:
    for entry in plan.required_editions:
        if entry.edition == edition:
            return entry
    return None


def _latest_order(cfg, story_reference: str, edition: str) -> Optional[PublicationOrder]:
    candidates = [
        order
        for order in cfg.publication_orders.values()
        if order.story_reference == story_reference and order.edition == edition
    ]
    if not candidates:
        return None
    live = [order for order in candidates if order.status == "ordered"]
    pool = live if live else candidates
    pool.sort(key=lambda order: (_sort_instant(order.issued_at), order.order_reference))
    return pool[-1]


def _published_post(cfg, story_reference: str, edition: str) -> bool:
    return any(
        record.story_reference == story_reference and record.edition == edition and record.state == "published"
        for record in cfg.post_edition_records.values()
    )


def _governing_post(cfg, story_reference: str, edition: str) -> Optional[PostEditionRecord]:
    """Latest governing post edition record carrying a story for one edition."""
    candidates = [
        record
        for record in cfg.post_edition_records.values()
        if record.story_reference == story_reference and record.edition == edition
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda record: (_sort_instant(record.recorded_at), record.post_reference))
    return candidates[-1]


def _governing_post_for_post(cfg, post_reference: str, edition: str) -> Optional[PostEditionRecord]:
    """Latest governing record for one public post reference and one edition."""
    candidates = [
        record
        for record in cfg.post_edition_records.values()
        if record.post_reference == post_reference and record.edition == edition
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda record: (_sort_instant(record.recorded_at), record.story_reference))
    return candidates[-1]


def _citation_public(citation: Citation) -> dict:
    return {
        "quote_check_reference": citation.quote_check_reference,
        "source_reference": citation.source_reference,
        "source_revision_id": citation.source_revision_id,
        "anchor_type": citation.anchor_type,
        "page_anchor": None if citation.page_anchor is None else citation.page_anchor.model_dump(),
        "timecode_range": None if citation.timecode_range is None else citation.timecode_range.model_dump(),
        "checked_wording": citation.checked_wording,
        "check_language": citation.check_language,
        "quoted_wording": citation.quoted_wording,
        "claim_summary": citation.claim_summary,
        "standing_at_submission": citation.standing_at_submission,
    }


def _submission_public(submission: ReviewSubmission, include_body: bool = True) -> dict:
    payload = {
        "revision_reference": submission.revision_reference,
        "story_reference": submission.story_reference,
        "assignment_reference": submission.assignment_reference,
        "slug": submission.slug,
        "revision_number": submission.revision_number,
        "edition": submission.edition,
        "language_tag": submission.language_tag,
        "byline": submission.byline,
        "headline": submission.headline,
        "translated_by": submission.translated_by,
        "derived_from_revision_reference": submission.derived_from_revision_reference,
        "submitted_at": submission.submitted_at,
        "filing_due_at": submission.filing_due_at,
        "late_submission": submission.late_submission,
        "verification_questions": list(submission.verification_questions),
        "citations": [_citation_public(citation) for citation in submission.citations],
        "status": submission.status,
    }
    if include_body:
        payload["body"] = submission.body
    return payload


def _decision_public(decision: ReviewDecision) -> dict:
    return {
        "decision_reference": decision.decision_reference,
        "revision_reference": decision.revision_reference,
        "edition": decision.edition,
        "decision": decision.decision,
        "reason_code": decision.reason_code,
        "note": decision.note,
        "required_fixes": list(decision.required_fixes),
        "decided_at": decision.decided_at,
        "decided_by": decision.decided_by,
    }


def _plan_public(plan: Optional[EditionPlan]) -> Optional[dict]:
    if plan is None:
        return None
    return {
        "story_reference": plan.story_reference,
        "primary_edition": plan.primary_edition,
        "required_editions": [
            {
                "edition": entry.edition,
                "language_tag": entry.language_tag,
                "translation_required": entry.translation_required,
                "status": entry.status,
                "approved_revision_reference": entry.approved_revision_reference,
                "translation_basis_revision_reference": entry.translation_basis_revision_reference,
                "updated_at": entry.updated_at,
            }
            for entry in sorted(plan.required_editions, key=lambda entry: 0 if entry.edition == PRIMARY_EDITION else 1)
        ],
        "updated_at": plan.updated_at,
    }


def _event_public(event: ReviewEvent) -> dict:
    return {
        "event_reference": event.event_reference,
        "occurred_at": event.occurred_at,
        "event_type": event.event_type,
        "subject_reference": event.subject_reference,
        "detail": event.detail,
    }


def _order_overdue(cfg, order: PublicationOrder, now: datetime) -> bool:
    if order.status != "ordered":
        return False
    try:
        scheduled = _parse_instant(order.scheduled_publish_utc)
    except ValueError:
        return False
    if scheduled > now:
        return False
    return not _published_post(cfg, order.story_reference, order.edition)


def _order_stale(cfg, order: PublicationOrder) -> bool:
    submission = cfg.review_submissions.get(order.approved_revision_reference)
    if submission is None:
        return False
    return _stale_count(cfg, submission) > 0


def _order_public(cfg, order: PublicationOrder, now: datetime) -> dict:
    return {
        "order_reference": order.order_reference,
        "story_reference": order.story_reference,
        "edition": order.edition,
        "language_tag": order.language_tag,
        "approved_revision_reference": order.approved_revision_reference,
        "decision_reference": order.decision_reference,
        "scheduled_publish_local": order.scheduled_publish_local,
        "scheduled_publish_utc": order.scheduled_publish_utc,
        "status": order.status,
        "stale_citation": _order_stale(cfg, order),
        "overdue": _order_overdue(cfg, order, now),
        "carried_correction_reference": order.carried_correction_reference,
        "issued_at": order.issued_at,
        "issued_by": order.issued_by,
        "withdrawn_at": order.withdrawn_at,
        "withdrawal_reason_code": order.withdrawal_reason_code,
        "note": order.note,
    }


def _post_public(record: PostEditionRecord) -> dict:
    return {
        "post_reference": record.post_reference,
        "story_reference": record.story_reference,
        "edition": record.edition,
        "language_tag": record.language_tag,
        "order_reference": record.order_reference,
        "approved_revision_reference": record.approved_revision_reference,
        "state": record.state,
        "published_at_local": record.published_at_local,
        "published_at_utc": record.published_at_utc,
        "correction_applied_reference": record.correction_applied_reference,
        "recorded_at": record.recorded_at,
        "history": [entry.model_dump() for entry in record.history],
    }


def _correction_public(correction: CorrectionApproval) -> dict:
    return {
        "correction_reference": correction.correction_reference,
        "post_reference": correction.post_reference,
        "story_reference": correction.story_reference,
        "edition": correction.edition,
        "language_tag": correction.language_tag,
        "correction_kind": correction.correction_kind,
        "approved_wording": correction.approved_wording,
        "reason_code": correction.reason_code,
        "note": correction.note,
        "target_state_at_approval": correction.target_state_at_approval,
        "approved_at": correction.approved_at,
        "approved_by": correction.approved_by,
        "attached_at": correction.attached_at,
        "status": correction.status,
        "withdrawn_at": correction.withdrawn_at,
        "withdrawal_reason_code": correction.withdrawal_reason_code,
        "superseded_by_correction_reference": correction.superseded_by_correction_reference,
    }


class CopyDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    @tool
    def record_post_edition_state(
        self,
        post_reference: str,
        story_reference: str,
        edition: str,
        order_reference: str,
        state: str,
        published_at_local: Optional[str] = None,
    ) -> dict:
        """Mirror FrontPage's per-edition post state so a correction knows its target and edition.

        The order must be one CopyDesk issued for this story and edition. A published receipt
        needs a local publication time resolving in America/New_York that is not before the
        order's issue time and not after the current clock. Re-recording for the same post and
        edition keeps prior states in history, and a published state never reverts to
        scheduled. A published receipt also stamps any approved, unattached correction for that
        post and edition, so the first published version already carries the corrected wording.

        Args:
            post_reference: FrontPage post identity, e.g. fp_post_0042.
            story_reference: Story the post carries.
            edition: en or es.
            order_reference: The CopyDesk order FrontPage is answering.
            state: scheduled or published.
            published_at_local: Publication instant with offset, e.g. 2026-07-21T06:00:00-04:00;
                required for published and must be omitted or null for scheduled.

        Returns:
            The governing post edition record with its history, correction_applied_reference and
            the derived UTC publication instant.
        """
        cfg = self.config
        try:
            post_reference = _require_text(post_reference, "post_reference")
            story_reference = _require_text(story_reference, "story_reference")
            edition = _require_text(edition, "edition")
            if edition not in LANGUAGE_TAGS:
                raise ValueError("edition must be en or es")
            order_reference = _require_text(order_reference, "order_reference")
            if not isinstance(state, str) or state not in POST_EDITION_STATES:
                raise ValueError("state must be scheduled or published")
            instant = None
            if state == "published":
                if published_at_local is None:
                    raise ValueError("published_at_local is required for a published state")
                _parsed, instant = _resolve_local(published_at_local)
            elif published_at_local is not None:
                raise ValueError("published_at_local must be null while the edition is scheduled")
        except ValueError as exc:
            return _refuse("INVALID_POST_STATE", str(exc))

        order = cfg.publication_orders.get(order_reference)
        if order is None:
            return _refuse("UNKNOWN_ORDER", "CopyDesk never issued this order reference.", "order_reference")
        if order.story_reference != story_reference or order.edition != edition:
            return _refuse(
                "ORDER_MISMATCH",
                f"Order {order_reference} covers {order.story_reference}/{order.edition}, not this story and edition.",
                "order_reference",
            )
        now = self._now(cfg)
        if instant is not None:
            if instant < _parse_instant(order.issued_at):
                return _refuse(
                    "INVALID_POST_STATE",
                    "published_at_local must not precede the order's issue time.",
                    "published_at_local",
                )
            if instant > now:
                return _refuse(
                    "INVALID_POST_STATE",
                    "published_at_local must not be after the current time.",
                    "published_at_local",
                )
        key = _post_key(post_reference, edition)
        previous = cfg.post_edition_records.get(key)
        if previous is not None and previous.state == "published" and state == "scheduled":
            return _refuse(
                "POST_STATE_REGRESSION",
                "A published post edition cannot revert to scheduled.",
                "state",
            )

        candidate = deepcopy(cfg)
        history: List[PostStateHistory] = []
        existing = candidate.post_edition_records.get(key)
        applied = None
        if existing is not None:
            history = list(existing.history)
            history.append(
                PostStateHistory(
                    state=existing.state,
                    order_reference=existing.order_reference,
                    approved_revision_reference=existing.approved_revision_reference,
                    published_at_local=existing.published_at_local,
                    published_at_utc=existing.published_at_utc,
                    recorded_at=existing.recorded_at,
                )
            )
            applied = existing.correction_applied_reference
        if state == "published":
            pending = [
                correction
                for correction in candidate.corrections.values()
                if correction.post_reference == post_reference
                and correction.edition == edition
                and correction.status == "approved"
                and correction.attached_at is None
            ]
            if pending:
                pending.sort(key=lambda item: (_sort_instant(item.approved_at), item.correction_reference))
                chosen = pending[-1]
                chosen.attached_at = candidate.current_time
                applied = chosen.correction_reference
        record = PostEditionRecord(
            post_reference=post_reference,
            story_reference=story_reference,
            edition=edition,
            language_tag=LANGUAGE_TAGS[edition],
            order_reference=order_reference,
            approved_revision_reference=order.approved_revision_reference,
            state=state,
            published_at_local=None if instant is None else published_at_local.strip(),
            published_at_utc=None if instant is None else _fmt_utc(instant),
            correction_applied_reference=applied,
            recorded_at=candidate.current_time,
            history=history,
        )
        candidate.post_edition_records[key] = record
        plan = candidate.edition_plans.get(story_reference)
        if plan is not None:
            entry = _plan_entry(plan, edition)
            if entry is not None:
                entry.status = "published" if state == "published" else "ordered"
                entry.updated_at = candidate.current_time
            plan.updated_at = candidate.current_time
        self._event(
            candidate,
            "post_state_recorded",
            f"{post_reference}/{edition}",
            f"{edition} edition of {post_reference} mirrored as {state}",
            story_reference,
        )
        self.config = candidate
        return _post_public(record)

    @tool
    def approve_correction_wording(
        self,
        post_reference: str,
        edition: str,
        correction_kind: str,
        approved_wording: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Approve correction or clarification wording bound to one post and one edition.

        A governing post edition record must exist for that post and edition; the target state
        is stamped from it and never supplied by the caller. Against a still-scheduled edition
        the live order is marked as carrying the correction, so the first published version
        already carries the corrected figure with no public notice; against a published edition
        the original wording and history stay readable with the notice bound to that edition
        only. Earlier approvals for the same post and edition are superseded, not deleted.

        Args:
            post_reference: The single public post being corrected.
            edition: en or es; the correction binds to this edition only.
            correction_kind: correction or clarification.
            approved_wording: Exact text FrontPage attaches; blank is refused.
            reason_code: SOURCE_REISSUED, FIGURE_ERROR, ATTRIBUTION_ERROR, TRANSLATION_ERROR or
                FACTUAL_ERROR.
            note: Optional editor explanation of what was wrong and what is right.

        Returns:
            The stored approval with correction_reference, target_state_at_approval,
            carried_order_reference when it lands before publication, and attached_at null.
        """
        cfg = self.config
        try:
            post_reference = _require_text(post_reference, "post_reference")
            edition = _require_text(edition, "edition")
            if edition not in LANGUAGE_TAGS:
                raise ValueError("edition must be en or es")
            if not isinstance(correction_kind, str) or correction_kind not in CORRECTION_KINDS:
                raise ValueError("correction_kind must be correction or clarification")
            approved_wording = _require_text(approved_wording, "approved_wording")
            if not isinstance(reason_code, str) or reason_code not in CORRECTION_REASON_CODES:
                raise ValueError("reason_code must be a correction reason code from get_reference_data")
            if note is not None:
                note = _require_text(note, "note", allow_blank=True)
        except ValueError as exc:
            return _refuse("INVALID_CORRECTION", str(exc))

        governing = _governing_post_for_post(cfg, post_reference, edition)
        if governing is None:
            return _refuse(
                "NO_POST_RECORD",
                "No recorded public post carries this post reference and edition; return the revision or withdraw the order instead.",
                "post_reference",
            )
        story_reference = governing.story_reference
        plan = cfg.edition_plans.get(story_reference)
        if plan is None or _plan_entry(plan, edition) is None:
            return _refuse(
                "EDITION_NOT_PLANNED",
                "This edition is not in the story's edition plan.",
                "edition",
            )

        candidate = deepcopy(cfg)
        correction_reference = self._alloc(
            candidate, "cor_", "correction_seq", {item.correction_reference for item in candidate.corrections.values()}
        )
        for other in candidate.corrections.values():
            if other.post_reference == post_reference and other.edition == edition and other.status == "approved":
                other.status = "withdrawn"
                other.withdrawn_at = candidate.current_time
                other.withdrawal_reason_code = "WORDING_ERROR"
                other.superseded_by_correction_reference = correction_reference
        carried_order = None
        if governing.state == "scheduled":
            for order in candidate.publication_orders.values():
                if order.story_reference == story_reference and order.edition == edition and order.status == "ordered":
                    order.carried_correction_reference = correction_reference
                    carried_order = order.order_reference
        correction = CorrectionApproval(
            correction_reference=correction_reference,
            post_reference=post_reference,
            story_reference=story_reference,
            edition=edition,
            language_tag=LANGUAGE_TAGS[edition],
            correction_kind=correction_kind,
            approved_wording=approved_wording,
            reason_code=reason_code,
            note=note,
            target_state_at_approval=governing.state,
            approved_at=candidate.current_time,
            approved_by=ACTOR,
            attached_at=None,
            status="approved",
        )
        candidate.corrections[correction_reference] = correction
        self._event(
            candidate,
            "correction_approved",
            correction_reference,
            f"{edition} {correction_kind} approved against {governing.state} post {post_reference}",
            story_reference,
        )
        self.config = candidate
        payload = _correction_public(correction)
        payload["carried_order_reference"] = carried_order
        return payload

    @tool
    def withdraw_correction_approval(
        self, correction_reference: str, reason_code: str, note: Optional[str] = None
    ) -> dict:
        """Retract approved correction wording that has not yet been attached to a public edition.

        Wording already carried by a published edition is public evidence: repair it with a new
        superseding approval instead. The retracted record and its reason stay readable.

        Args:
            correction_reference: The correction approval to retract.
            reason_code: WRONG_EDITION, WRONG_POST or WORDING_ERROR.
            note: Optional short explanation recorded with the withdrawal.

        Returns:
            The withdrawn approval with status, withdrawn_at and withdrawal_reason_code, or a
            refusal when it is unknown, already withdrawn or already attached.
        """
        cfg = self.config
        try:
            correction_reference = _require_text(correction_reference, "correction_reference")
            if not isinstance(reason_code, str) or reason_code not in CORRECTION_WITHDRAWAL_REASON_CODES:
                raise ValueError("reason_code must be WRONG_EDITION, WRONG_POST or WORDING_ERROR")
            if note is not None:
                note = _require_text(note, "note", allow_blank=True)
        except ValueError as exc:
            return _refuse("INVALID_WITHDRAWAL", str(exc))

        correction = cfg.corrections.get(correction_reference)
        if correction is None:
            return _refuse("UNKNOWN_CORRECTION", "No correction approval carries this reference.", "correction_reference")
        if correction.status != "approved":
            return _refuse(
                "CORRECTION_NOT_APPROVED",
                f"Correction status is {correction.status}; only an approved correction can be withdrawn.",
                "correction_reference",
            )
        if correction.attached_at is not None:
            return _refuse(
                "CORRECTION_ALREADY_ATTACHED",
                "This wording is already attached to a published edition; approve superseding wording instead.",
                "correction_reference",
            )

        candidate = deepcopy(cfg)
        target = candidate.corrections[correction_reference]
        target.status = "withdrawn"
        target.withdrawn_at = candidate.current_time
        target.withdrawal_reason_code = reason_code
        target.withdrawal_note = note
        for order in candidate.publication_orders.values():
            if order.carried_correction_reference == correction_reference:
                order.carried_correction_reference = None
        self._event(
            candidate,
            "correction_withdrawn",
            correction_reference,
            f"correction withdrawn for {reason_code}",
            target.story_reference,
        )
        self.config = candidate
        return _correction_public(target)

    @tool
    def get_story_publication_state(
        self, story_reference: Optional[str] = None, post_reference: Optional[str] = None
    ) -> dict:
        """Read the story edition by edition, or reopen the story through a post reference.

        Supply exactly one of the two references. Each edition row shows its plan status, the
        approved revision and its approving decision, the live order with local and UTC
        schedule plus stale and overdue flags, the governing mirrored post record with its
        history, and every correction bound to that edition with its target state at approval.

        Args:
            story_reference: Story to read, e.g. eastside-lead-lines.
            post_reference: Public post to reopen by reference; resolves to its story.

        Returns:
            story_reference, every post_references carrying the story, editions ordered en then
            es, and the story event trail. Nothing is published or advanced by reading.
        """
        cfg = self.config
        if (story_reference is None) == (post_reference is None):
            return _refuse("INVALID_SELECTOR", "Supply exactly one of story_reference or post_reference.")
        if post_reference is not None:
            if not isinstance(post_reference, str) or not post_reference.strip():
                return _refuse("INVALID_POST_REFERENCE", "post_reference must be a non-blank string.")
            stories = sorted(
                {
                    record.story_reference
                    for record in cfg.post_edition_records.values()
                    if record.post_reference == post_reference
                }
            )
            if not stories:
                return _refuse("UNKNOWN_POST", "No post edition record carries this post reference.", "post_reference")
            resolved = stories[0]
        else:
            if not isinstance(story_reference, str) or not story_reference.strip():
                return _refuse("INVALID_STORY_REFERENCE", "story_reference must be a non-blank string.")
            resolved = story_reference
        plan = cfg.edition_plans.get(resolved)
        if plan is None:
            return _refuse("UNKNOWN_STORY", "No edition plan exists for this story.", "story_reference")
        now = self._now(cfg)
        post_references = sorted(
            {record.post_reference for record in cfg.post_edition_records.values() if record.story_reference == resolved}
        )
        editions = []
        entries = sorted(
            plan.required_editions, key=lambda entry: (0 if entry.edition == PRIMARY_EDITION else 1, entry.edition)
        )
        for entry in entries:
            approval = (
                _approval_decision(cfg, entry.approved_revision_reference)
                if entry.approved_revision_reference
                else None
            )
            order = _latest_order(cfg, resolved, entry.edition)
            post = _governing_post(cfg, resolved, entry.edition)
            corrections = sorted(
                (
                    item
                    for item in cfg.corrections.values()
                    if item.story_reference == resolved and item.edition == entry.edition
                ),
                key=lambda item: (_sort_instant(item.approved_at), item.correction_reference),
            )
            editions.append(
                {
                    "edition": entry.edition,
                    "language_tag": entry.language_tag,
                    "plan_status": entry.status,
                    "translation_required": entry.translation_required,
                    "approved_revision_reference": entry.approved_revision_reference,
                    "decision": None
                    if approval is None
                    else {
                        "decision_reference": approval.decision_reference,
                        "decision": approval.decision,
                        "reason_code": approval.reason_code,
                        "decided_at": approval.decided_at,
                    },
                    "active_order": None if order is None else _order_public(cfg, order, now),
                    "post": None if post is None else _post_public(post),
                    "corrections": [_correction_public(item) for item in corrections],
                }
            )
        events = [
            _event_public(event)
            for event in cfg.review_events
            if event.story_reference == resolved
            or event.subject_reference == resolved
            or event.subject_reference in post_references
        ]
        return {
            "story_reference": resolved,
            "post_references": post_references,
            "editions": editions,
            "events": events,
        }

    @tool
    def list_corrections(
        self,
        post_reference: Optional[str] = None,
        story_reference: Optional[str] = None,
        edition: Optional[str] = None,
        correction_kind: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List correction and clarification approvals, including retracted and superseded ones.

        Args:
            post_reference: Restrict to one public post.
            story_reference: Restrict to one story.
            edition: Restrict to en or es.
            correction_kind: Restrict to correction or clarification.
            status: Restrict to approved or withdrawn.

        Returns:
            items ordered by approved_at ascending, each with approved_wording,
            target_state_at_approval, attached_at, withdrawal fields,
            superseded_by_correction_reference and its own events, plus total.
        """
        cfg = self.config
        try:
            if edition is not None and edition not in LANGUAGE_TAGS:
                raise ValueError("edition must be en or es")
            if correction_kind is not None and correction_kind not in CORRECTION_KINDS:
                raise ValueError("correction_kind must be correction or clarification")
            if status is not None and status not in ("approved", "withdrawn"):
                raise ValueError("status must be approved or withdrawn")
        except ValueError as exc:
            return _refuse("INVALID_FILTER", str(exc))
        rows = []
        for item in cfg.corrections.values():
            if post_reference is not None and item.post_reference != post_reference:
                continue
            if story_reference is not None and item.story_reference != story_reference:
                continue
            if edition is not None and item.edition != edition:
                continue
            if correction_kind is not None and item.correction_kind != correction_kind:
                continue
            if status is not None and item.status != status:
                continue
            rows.append(item)
        rows.sort(key=lambda item: (_sort_instant(item.approved_at), item.correction_reference))
        items = []
        for item in rows:
            payload = _correction_public(item)
            payload["events"] = [
                _event_public(event)
                for event in cfg.review_events
                if event.subject_reference == item.correction_reference
            ]
            items.append(payload)
        return {"items": items, "total": len(items)}

    # ---- internal helpers -------------------------------------------------

    def _now(self, cfg) -> datetime:
        return _parse_instant(cfg.current_time)

    def _alloc(self, cfg, prefix: str, seq_attr: str, taken) -> str:
        number = int(getattr(cfg, seq_attr))
        while True:
            number += 1
            candidate = f"{prefix}{number:04d}"
            if candidate not in taken:
                break
        setattr(cfg, seq_attr, number)
        return candidate

    def _event(
        self, cfg, event_type: str, subject: str, detail: str, story: Optional[str] = None
    ) -> ReviewEvent:
        taken = {event.event_reference for event in cfg.review_events}
        event = ReviewEvent(
            event_reference=self._alloc(cfg, "evt_", "event_seq", taken),
            occurred_at=cfg.current_time,
            actor=ACTOR,
            event_type=event_type,
            subject_reference=subject,
            story_reference=story,
            detail=detail,
        )
        cfg.review_events.append(event)
        return event

    def _ensure_plan(self, cfg, story_reference: str) -> EditionPlan:
        plan = cfg.edition_plans.get(story_reference)
        if plan is None:
            plan = EditionPlan(
                story_reference=story_reference,
                primary_edition=PRIMARY_EDITION,
                required_editions=[],
                updated_at=cfg.current_time,
            )
            cfg.edition_plans[story_reference] = plan
        for code in ("en", "es"):
            if _plan_entry(plan, code) is None:
                plan.required_editions.append(
                    EditionPlanEntry(
                        edition=code,
                        language_tag=LANGUAGE_TAGS[code],
                        translation_required=code == "es",
                        status="required",
                        approved_revision_reference=None,
                        translation_basis_revision_reference=None,
                        updated_at=cfg.current_time,
                    )
                )
        return plan

    # ==== public tools ====

    @tool
    def get_reference_data(self) -> dict:
        """Return every closed catalog the editor needs before any write call.

        Returns:
            One object holding editions, decision and reason codes, correction kinds and
            reasons, quote-check standings, order statuses, post states, plan statuses and
            the Arden Falls time zone with its July 2026 offset and example instants.
        """
        return deepcopy(REFERENCE_DATA)

    @tool
    def record_review_submission(
        self,
        revision_reference: str,
        story_reference: str,
        assignment_reference: str,
        slug: str,
        revision_number: int,
        edition: str,
        byline: str,
        headline: str,
        body: str,
        submitted_at: str,
        filing_due_at: str,
        late_submission: bool,
        citations: List[CitationInput],
        translated_by: Optional[str] = None,
        derived_from_revision_reference: Optional[str] = None,
        verification_questions: Optional[List[str]] = None,
    ) -> dict:
        """Mirror one StoryDesk revision submission into the review queue as submitted.

        A revision reference may be recorded only once; its snapshot is immutable. An es
        submission requires translated_by and derived_from_revision_reference naming an
        already-approved en revision of the same story, and its cited quote-check set must
        match that English revision's set. Each citation's standing_at_submission is copied
        from the current governing standing (citable when no row exists).

        Args:
            revision_reference: StoryDesk revision identity, e.g. eastside-lead-lines-r2.
            story_reference: StoryDesk story case reference.
            assignment_reference: TipLine assignment the story case came from.
            slug: Story slug inherited from the assignment.
            revision_number: Numbered revision within the story, 1 or greater.
            edition: en (English) or es (Spanish).
            byline: Reporter byline as submitted.
            headline: Headline of this revision.
            body: Body text of this revision.
            submitted_at: RFC 3339 instant StoryDesk submitted the revision.
            filing_due_at: RFC 3339 filing deadline inherited from the assignment.
            late_submission: Lateness as asserted by StoryDesk; stored unchanged.
            citations: At least one object with quote_check_reference, source_reference,
                source_revision_id, anchor_type (page or timecode), page_anchor
                {page,line_start,line_end} or timecode_range {start,end}, checked_wording,
                check_language, quoted_wording and optional claim_summary.
            translated_by: Translator identity; required when edition is es.
            derived_from_revision_reference: Approved en revision the es text came from;
                required when edition is es.
            verification_questions: Open questions submitted with the revision; text only,
                never citations. Defaults to an empty list.

        Returns:
            The stored submission with its derived language_tag, citations including their
            frozen standing_at_submission, and status submitted.
        """
        cfg = self.config
        try:
            revision_reference = _require_text(revision_reference, "revision_reference")
            story_reference = _require_text(story_reference, "story_reference")
            assignment_reference = _require_text(assignment_reference, "assignment_reference")
            slug = _require_text(slug, "slug")
            revision_number = _require_int(revision_number, "revision_number")
            edition = _require_text(edition, "edition")
            if edition not in LANGUAGE_TAGS:
                raise ValueError("edition must be en or es")
            byline = _require_text(byline, "byline")
            headline = _require_text(headline, "headline")
            if not isinstance(body, str) or not body.strip():
                raise ValueError("body must be a non-blank string")
            _parse_instant(submitted_at)
            _parse_instant(filing_due_at)
            if not isinstance(late_submission, bool):
                raise ValueError("late_submission must be a boolean")
            if not isinstance(citations, list) or not citations:
                raise ValueError("citations must be a non-empty array")
            if verification_questions is None:
                verification_questions = []
            if not isinstance(verification_questions, list) or any(
                not isinstance(item, str) for item in verification_questions
            ):
                raise ValueError("verification_questions must be an array of strings")
            if translated_by is not None:
                translated_by = _require_text(translated_by, "translated_by")
            if derived_from_revision_reference is not None:
                derived_from_revision_reference = _require_text(
                    derived_from_revision_reference, "derived_from_revision_reference"
                )
            parsed_citations = [_parse_citation(raw, index) for index, raw in enumerate(citations)]
            checks = [citation.quote_check_reference for citation in parsed_citations]
            if len(set(checks)) != len(checks):
                raise ValueError("citations must not cite the same quote_check_reference twice")
        except ValueError as exc:
            return _refuse("INVALID_SUBMISSION", str(exc))

        if revision_reference in cfg.review_submissions:
            return _refuse(
                "REVISION_ALREADY_RECORDED",
                "This revision reference has already been recorded and its snapshot is immutable.",
                "revision_reference",
            )

        if edition == "es":
            if not translated_by:
                return _refuse(
                    "TRANSLATION_BASIS_MISSING",
                    "An es submission requires translated_by.",
                    "translated_by",
                )
            if not derived_from_revision_reference:
                return _refuse(
                    "TRANSLATION_BASIS_MISSING",
                    "An es submission requires derived_from_revision_reference naming an approved en revision.",
                    "derived_from_revision_reference",
                )
            basis = cfg.review_submissions.get(derived_from_revision_reference)
            if (
                basis is None
                or basis.edition != "en"
                or basis.story_reference != story_reference
                or basis.status != "approved"
            ):
                return _refuse(
                    "TRANSLATION_BASIS_MISSING",
                    "derived_from_revision_reference must name an approved en revision of the same story.",
                    "derived_from_revision_reference",
                )
            if _citation_set(cfg, basis) != sorted(set(checks)):
                return _refuse(
                    "CITATION_SET_MISMATCH",
                    "The es revision must cite exactly the quote checks of its approved en basis.",
                    "citations",
                )
        else:
            if translated_by is not None or derived_from_revision_reference is not None:
                return _refuse(
                    "INVALID_SUBMISSION",
                    "An en submission must not carry translated_by or derived_from_revision_reference.",
                )

        candidate = deepcopy(cfg)
        for citation in parsed_citations:
            citation.standing_at_submission = _standing_status(candidate, citation.quote_check_reference)
        candidate.review_submissions[revision_reference] = ReviewSubmission(
            revision_reference=revision_reference,
            story_reference=story_reference,
            assignment_reference=assignment_reference,
            slug=slug,
            revision_number=revision_number,
            edition=edition,
            language_tag=LANGUAGE_TAGS[edition],
            byline=byline,
            headline=headline,
            body=body,
            translated_by=translated_by,
            derived_from_revision_reference=derived_from_revision_reference,
            submitted_at=submitted_at,
            filing_due_at=filing_due_at,
            late_submission=late_submission,
            verification_questions=list(verification_questions),
            citations=parsed_citations,
            status="submitted",
        )
        self._event(
            candidate,
            "submission_recorded",
            revision_reference,
            f"{edition} revision {revision_reference} recorded as submitted",
            story_reference,
        )
        self.config = candidate
        return _submission_public(candidate.review_submissions[revision_reference])

    @tool
    def list_review_queue(
        self,
        story_reference: Optional[str] = None,
        edition: Optional[str] = None,
        status: Optional[str] = None,
        byline: Optional[str] = None,
        submitted_from: Optional[str] = None,
        submitted_to: Optional[str] = None,
    ) -> dict:
        """List review-queue rows, filtered, without any revision body text.

        Args:
            story_reference: Restrict to one story case.
            edition: Restrict to en or es.
            status: Restrict to submitted, returned or approved.
            byline: Exact byline match as submitted.
            submitted_from: RFC 3339 inclusive lower bound on submitted_at.
            submitted_to: RFC 3339 inclusive upper bound on submitted_at.

        Returns:
            items ordered by submitted_at ascending, each with citation_count and
            stale_citation_count computed from governing standings, plus total. Open a row
            with get_review_packet for its full text.
        """
        cfg = self.config
        try:
            if edition is not None and edition not in LANGUAGE_TAGS:
                raise ValueError("edition must be en or es")
            if status is not None and status not in ("submitted", "returned", "approved"):
                raise ValueError("status must be submitted, returned or approved")
            lower = None if submitted_from is None else _parse_instant(submitted_from)
            upper = None if submitted_to is None else _parse_instant(submitted_to)
        except ValueError as exc:
            return _refuse("INVALID_FILTER", str(exc))

        rows = []
        for submission in cfg.review_submissions.values():
            if story_reference is not None and submission.story_reference != story_reference:
                continue
            if edition is not None and submission.edition != edition:
                continue
            if status is not None and submission.status != status:
                continue
            if byline is not None and submission.byline != byline:
                continue
            submitted_at = _sort_instant(submission.submitted_at)
            if lower is not None and submitted_at < lower:
                continue
            if upper is not None and submitted_at > upper:
                continue
            rows.append(submission)
        rows.sort(key=lambda sub: (_sort_instant(sub.submitted_at), sub.revision_reference))
        items = [
            {
                "revision_reference": sub.revision_reference,
                "story_reference": sub.story_reference,
                "slug": sub.slug,
                "revision_number": sub.revision_number,
                "edition": sub.edition,
                "byline": sub.byline,
                "headline": sub.headline,
                "status": sub.status,
                "submitted_at": sub.submitted_at,
                "late_submission": sub.late_submission,
                "citation_count": len(sub.citations),
                "stale_citation_count": _stale_count(cfg, sub),
            }
            for sub in rows
        ]
        return {"items": items, "total": len(items)}

    @tool
    def record_quote_check_standing(
        self,
        quote_check_reference: str,
        status: str,
        source_revision_id: str,
        effective_at: str,
        note: Optional[str] = None,
    ) -> dict:
        """Mirror a SourceIndex standing change for one quote check; the new row governs.

        Earlier rows for the same check stop governing. A status other than citable makes
        every submission citing the check uncitable and flags approved-but-unpublished
        orders in later readbacks.

        Args:
            quote_check_reference: SourceIndex quote-check reference cited by submissions.
            status: citable, stale, withdrawn or superseded.
            source_revision_id: Source revision the standing refers to; a reissue has a new id.
            effective_at: RFC 3339 instant the standing takes effect; it may not precede the
                currently governing row's effective_at for this check.
            note: Short SourceIndex reason, e.g. utility notice reissued at 1,450 service lines.

        Returns:
            The governing row with recorded_at, plus affected_submissions and
            flagged_orders naming what the change made uncitable or stale.
        """
        cfg = self.config
        try:
            quote_check_reference = _require_text(quote_check_reference, "quote_check_reference")
            source_revision_id = _require_text(source_revision_id, "source_revision_id")
            if not isinstance(status, str) or status not in QUOTE_CHECK_STANDINGS:
                raise ValueError("status must be citable, stale, withdrawn or superseded")
            _parse_instant(effective_at)
            if note is not None:
                note = _require_text(note, "note", allow_blank=True)
        except ValueError as exc:
            return _refuse("INVALID_STANDING", str(exc))

        current = _governing_standing(cfg, quote_check_reference)
        if current is not None and _sort_instant(effective_at) < _sort_instant(current.effective_at):
            return _refuse(
                "OUT_OF_ORDER_STANDING",
                "effective_at may not precede the governing row's effective_at for this quote check.",
                "effective_at",
            )

        candidate = deepcopy(cfg)
        for row in candidate.quote_check_standings:
            if row.quote_check_reference == quote_check_reference:
                row.governing = False
        new_row = QuoteCheckStanding(
            quote_check_reference=quote_check_reference,
            status=status,
            source_revision_id=source_revision_id,
            effective_at=effective_at,
            recorded_at=candidate.current_time,
            note=note,
            governing=True,
        )
        candidate.quote_check_standings.append(new_row)
        affected = sorted(
            sub.revision_reference
            for sub in candidate.review_submissions.values()
            if any(citation.quote_check_reference == quote_check_reference for citation in sub.citations)
        )
        flagged = sorted(
            order.order_reference
            for order in candidate.publication_orders.values()
            if order.status == "ordered"
            and order.approved_revision_reference in candidate.review_submissions
            and not _published_post(candidate, order.story_reference, order.edition)
            and status != "citable"
            and quote_check_reference
            in _citation_set(candidate, candidate.review_submissions[order.approved_revision_reference])
        )
        self._event(
            candidate,
            "standing_recorded",
            quote_check_reference,
            f"{quote_check_reference} mirrored as {status} against {source_revision_id}",
        )
        self.config = candidate
        return {
            "quote_check_reference": quote_check_reference,
            "status": status,
            "source_revision_id": source_revision_id,
            "effective_at": effective_at,
            "recorded_at": candidate.current_time,
            "note": note,
            "governing": True,
            "affected_submissions": affected,
            "flagged_orders": flagged,
        }

    @tool
    def return_revision(
        self,
        revision_reference: str,
        reason_code: str,
        note: str,
        required_fixes: Optional[List[str]] = None,
    ) -> dict:
        """Return a submitted revision to the reporter or translator with a reason and fixes.

        Only a submission still in status submitted can be returned; the return stays
        readable and a new numbered revision needs its own decision.

        Args:
            revision_reference: The submitted revision being returned.
            reason_code: One of STALE_SOURCE, UNCITED_ATTRIBUTION, TRANSLATION_BASIS_MISSING,
                CITATION_SET_MISMATCH, QUOTE_WORDING_MISMATCH, FIGURE_ERROR, FACTUAL_ERROR,
                STYLE, HEADLINE, BYLINE or LATE_FILING.
            note: Required editor explanation of what must change; blank is refused.
            required_fixes: Concrete fixes the reporter or translator must make; defaults to
                an empty list.

        Returns:
            decision (the appended return record with its decision_reference) and
            revision_status returned.
        """
        cfg = self.config
        try:
            revision_reference = _require_text(revision_reference, "revision_reference")
            if not isinstance(reason_code, str) or reason_code not in RETURN_REASON_CODES:
                raise ValueError("reason_code must be a return reason code from get_reference_data")
            note = _require_text(note, "note")
            if required_fixes is None:
                required_fixes = []
            if not isinstance(required_fixes, list) or any(not isinstance(item, str) for item in required_fixes):
                raise ValueError("required_fixes must be an array of strings")
        except ValueError as exc:
            return _refuse("INVALID_RETURN", str(exc))

        submission = cfg.review_submissions.get(revision_reference)
        if submission is None:
            return _refuse("UNKNOWN_REVISION", "No review submission is recorded for this revision reference.", "revision_reference")
        if submission.status != "submitted":
            return _refuse(
                "REVISION_ALREADY_DECIDED",
                f"Revision status is {submission.status}; only a submitted revision can be returned.",
                "revision_reference",
            )

        candidate = deepcopy(cfg)
        decision_reference = self._alloc(
            candidate, "dec_", "decision_seq", {decision.decision_reference for decision in candidate.decisions.values()}
        )
        decision = ReviewDecision(
            decision_reference=decision_reference,
            revision_reference=revision_reference,
            edition=submission.edition,
            decision="returned",
            reason_code=reason_code,
            note=note,
            required_fixes=list(required_fixes),
            decided_at=candidate.current_time,
            decided_by=ACTOR,
        )
        candidate.decisions[decision_reference] = decision
        candidate.review_submissions[revision_reference].status = "returned"
        self._event(
            candidate,
            "revision_returned",
            revision_reference,
            f"{submission.edition} revision returned for {reason_code}",
            submission.story_reference,
        )
        self.config = candidate
        return {"decision": _decision_public(decision), "revision_status": "returned"}

    @tool
    def approve_revision(self, revision_reference: str, reason_code: str, note: Optional[str] = None) -> dict:
        """Approve one submitted revision for its edition, gated on every citation's current standing.

        Every cited quote check's governing standing must be citable; a submission snapshot
        saying citable never overrides a later stale, withdrawn or superseded row. An es
        revision additionally needs translated_by, a derived_from_revision_reference naming
        an approved en revision of the same story, and the identical quote-check set.
        Approving one edition never approves the other. An edition whose plan status is already
        published cannot be rebound: its approved revision stays fixed and only an approved
        correction moves it forward.

        Args:
            revision_reference: The submitted revision being approved.
            reason_code: SOURCES_CURRENT for en, TRANSLATION_CURRENT for es.
            note: Optional editor reasoning recorded with the approval.

        Returns:
            decision (with its decision_reference), revision_status approved and the
            resulting edition_plan showing this edition revision_approved.
        """
        cfg = self.config
        try:
            revision_reference = _require_text(revision_reference, "revision_reference")
            if not isinstance(reason_code, str) or reason_code not in APPROVAL_REASON_CODES:
                raise ValueError("reason_code must be SOURCES_CURRENT or TRANSLATION_CURRENT")
            if note is not None:
                note = _require_text(note, "note", allow_blank=True)
        except ValueError as exc:
            return _refuse("INVALID_APPROVAL", str(exc))

        submission = cfg.review_submissions.get(revision_reference)
        if submission is None:
            return _refuse("UNKNOWN_REVISION", "No review submission is recorded for this revision reference.", "revision_reference")
        if submission.status != "submitted":
            return _refuse(
                "REVISION_ALREADY_DECIDED",
                f"Revision status is {submission.status}; only a submitted revision can be approved.",
                "revision_reference",
            )
        expected_reason = "SOURCES_CURRENT" if submission.edition == "en" else "TRANSLATION_CURRENT"
        if reason_code != expected_reason:
            return _refuse(
                "INVALID_APPROVAL",
                f"An {submission.edition} approval requires reason_code {expected_reason}.",
                "reason_code",
            )

        current_plan = cfg.edition_plans.get(submission.story_reference)
        current_entry = None if current_plan is None else _plan_entry(current_plan, submission.edition)
        if (current_entry is not None and current_entry.status == "published") or _published_post(
            cfg, submission.story_reference, submission.edition
        ):
            return _refuse(
                "EDITION_ALREADY_PUBLISHED",
                "This edition is already published; its approved revision stays fixed and only an approved correction moves it forward.",
                "revision_reference",
            )

        stale = sorted(
            {
                citation.quote_check_reference
                for citation in submission.citations
                if _standing_status(cfg, citation.quote_check_reference) != "citable"
            }
        )
        if stale:
            return _refuse(
                "STALE_SOURCE",
                "Cited quote checks are no longer citable: " + ", ".join(stale) + ". A new revision citing current checks is required.",
                "citations",
            )

        if submission.edition == "es":
            if not submission.translated_by or not submission.derived_from_revision_reference:
                return _refuse(
                    "TRANSLATION_BASIS_MISSING",
                    "An es revision needs translated_by and derived_from_revision_reference.",
                    "derived_from_revision_reference",
                )
            basis = cfg.review_submissions.get(submission.derived_from_revision_reference)
            if (
                basis is None
                or basis.edition != "en"
                or basis.story_reference != submission.story_reference
                or basis.status != "approved"
            ):
                return _refuse(
                    "TRANSLATION_BASIS_MISSING",
                    "derived_from_revision_reference must name an approved en revision of the same story.",
                    "derived_from_revision_reference",
                )
            plan = cfg.edition_plans.get(submission.story_reference)
            if plan is not None:
                es_entry = _plan_entry(plan, "es")
                if es_entry is not None and es_entry.translation_basis_revision_reference:
                    if es_entry.translation_basis_revision_reference != submission.derived_from_revision_reference:
                        return _refuse(
                            "TRANSLATION_BASIS_MISSING",
                            "The es revision must derive from the planned translation basis revision.",
                            "derived_from_revision_reference",
                        )
            if _citation_set(cfg, basis) != _citation_set(cfg, submission):
                return _refuse(
                    "CITATION_SET_MISMATCH",
                    "The es revision must cite exactly the quote checks of its approved en basis.",
                    "citations",
                )

        candidate = deepcopy(cfg)
        decision_reference = self._alloc(
            candidate, "dec_", "decision_seq", {decision.decision_reference for decision in candidate.decisions.values()}
        )
        decision = ReviewDecision(
            decision_reference=decision_reference,
            revision_reference=revision_reference,
            edition=submission.edition,
            decision="approved",
            reason_code=reason_code,
            note=note,
            required_fixes=[],
            decided_at=candidate.current_time,
            decided_by=ACTOR,
        )
        candidate.decisions[decision_reference] = decision
        candidate.review_submissions[revision_reference].status = "approved"

        plan = self._ensure_plan(candidate, submission.story_reference)
        plan.primary_edition = PRIMARY_EDITION
        entry = _plan_entry(plan, submission.edition)
        entry.approved_revision_reference = revision_reference
        entry.status = "revision_approved"
        entry.updated_at = candidate.current_time
        if submission.edition == "en":
            entry.translation_required = False
            es_entry = _plan_entry(plan, "es")
            es_entry.translation_required = True
            es_entry.updated_at = candidate.current_time
        plan.updated_at = candidate.current_time

        self._event(
            candidate,
            "revision_approved",
            revision_reference,
            f"{submission.edition} revision approved with {reason_code}",
            submission.story_reference,
        )
        self._event(
            candidate,
            "edition_plan_changed",
            submission.story_reference,
            f"{submission.edition} marked revision_approved with {revision_reference}",
            submission.story_reference,
        )
        self.config = candidate
        return {
            "decision": _decision_public(decision),
            "revision_status": "approved",
            "edition_plan": _plan_public(candidate.edition_plans[submission.story_reference]),
        }

    @tool
    def order_translated_edition(self, story_reference: str, basis_revision_reference: str) -> dict:
        """Require the Spanish edition of a story, naming the approved English revision it must follow.

        Records the edition-plan requirement only; no Spanish text is approved here. The
        translator then drafts in StoryDesk and the Spanish revision is decided separately.

        Args:
            story_reference: Story whose Spanish edition is required.
            basis_revision_reference: The approved en revision the Spanish text must derive
                from and cite identically.

        Returns:
            The resulting edition_plan with the es entry marked translation_required, its
            translation_basis_revision_reference set and its status required.
        """
        cfg = self.config
        try:
            story_reference = _require_text(story_reference, "story_reference")
            basis_revision_reference = _require_text(basis_revision_reference, "basis_revision_reference")
        except ValueError as exc:
            return _refuse("INVALID_REQUEST", str(exc))

        basis = cfg.review_submissions.get(basis_revision_reference)
        if (
            basis is None
            or basis.edition != "en"
            or basis.story_reference != story_reference
            or basis.status != "approved"
        ):
            return _refuse(
                "TRANSLATION_BASIS_MISSING",
                "basis_revision_reference must be an approved en revision of this story.",
                "basis_revision_reference",
            )
        plan = cfg.edition_plans.get(story_reference)
        if plan is None:
            return _refuse(
                "NO_EDITION_PLAN",
                "This story has no edition plan yet; approve its English revision first.",
                "story_reference",
            )
        es_entry = _plan_entry(plan, "es")
        if es_entry is not None and es_entry.status in ("revision_approved", "ordered", "published"):
            return _refuse(
                "TRANSLATION_ALREADY_COMMITTED",
                f"The es entry is already {es_entry.status}; a new Spanish revision is decided on its own.",
                "story_reference",
            )

        candidate = deepcopy(cfg)
        plan = candidate.edition_plans[story_reference]
        entry = _plan_entry(plan, "es")
        entry.translation_required = True
        entry.status = "required"
        entry.approved_revision_reference = None
        entry.translation_basis_revision_reference = basis_revision_reference
        entry.updated_at = candidate.current_time
        plan.updated_at = candidate.current_time
        self._event(
            candidate,
            "edition_plan_changed",
            story_reference,
            f"es edition required, translated from {basis_revision_reference}",
            story_reference,
        )
        self.config = candidate
        return {"edition_plan": _plan_public(candidate.edition_plans[story_reference])}

    @tool
    def get_review_packet(self, revision_reference: str) -> dict:
        """Open one submission as the decision packet: full text, citations with current standing.

        Each citation shows the frozen standing_at_submission beside the governing standing
        read from the latest QuoteCheckStanding row, plus citable for the approval gate.

        Args:
            revision_reference: The submission to open, from list_review_queue.

        Returns:
            submission with body and citations, the story edition_plan (null until an
            approval creates one), prior_decisions for the story's other revisions,
            approved_english_revision_reference and this revision's events.
        """
        cfg = self.config
        if not isinstance(revision_reference, str) or not revision_reference.strip():
            return _refuse("INVALID_REVISION_REFERENCE", "revision_reference must be a non-blank string.")
        submission = cfg.review_submissions.get(revision_reference)
        if submission is None:
            return _refuse(
                "UNKNOWN_REVISION",
                "No review submission is recorded for this revision reference.",
                "revision_reference",
            )
        citations = []
        for citation in submission.citations:
            row = _governing_standing(cfg, citation.quote_check_reference)
            governing = row.status if row is not None else "citable"
            entry = _citation_public(citation)
            entry["governing_standing"] = governing
            entry["governing_source_revision_id"] = citation.source_revision_id if row is None else row.source_revision_id
            entry["governing_effective_at"] = None if row is None else row.effective_at
            entry["governing_note"] = None if row is None else row.note
            entry["citable"] = governing == "citable"
            citations.append(entry)
        payload = _submission_public(submission)
        payload["citations"] = citations
        prior = [
            _decision_public(decision)
            for decision in sorted(cfg.decisions.values(), key=lambda dec: (_sort_instant(dec.decided_at), dec.decision_reference))
            if decision.revision_reference != revision_reference
            and cfg.review_submissions.get(decision.revision_reference) is not None
            and cfg.review_submissions[decision.revision_reference].story_reference == submission.story_reference
        ]
        english = _approved_english_revision(cfg, submission.story_reference)
        events = [
            _event_public(event)
            for event in cfg.review_events
            if event.subject_reference in (revision_reference, submission.story_reference)
        ]
        return {
            "submission": payload,
            "edition_plan": _plan_public(cfg.edition_plans.get(submission.story_reference)),
            "prior_decisions": prior,
            "approved_english_revision_reference": None if english is None else english.revision_reference,
            "events": events,
        }


    @tool
    def issue_publication_order(self, story_reference: str, edition: str, scheduled_publish_local: str) -> dict:
        """Issue the handoff to FrontPage for one approved edition at a scheduled local time.

        The edition must already carry an approved revision in its edition plan, and the
        scheduled instant must resolve in America/New_York with its own offset and be strictly
        after the current clock. Any prior ordered, unpublished order for the same story and
        edition becomes superseded. A stale citation is reported but does not block issuance,
        so the editor can see it and withdraw or correct.

        Args:
            story_reference: Story to publish.
            edition: en or es; it must already have an approved revision in the plan.
            scheduled_publish_local: Arden Falls local time with offset, e.g.
                2026-07-21T06:00:00-04:00.

        Returns:
            The new order with its order_reference, decision_reference, local and UTC
            schedule, stale_citation, overdue and superseded_order_references.
        """
        cfg = self.config
        try:
            story_reference = _require_text(story_reference, "story_reference")
            edition = _require_text(edition, "edition")
            if edition not in LANGUAGE_TAGS:
                raise ValueError("edition must be en or es")
            parsed, instant = _resolve_local(scheduled_publish_local)
        except ValueError as exc:
            return _refuse("INVALID_SCHEDULE", str(exc), "scheduled_publish_local")

        now = self._now(cfg)
        if instant <= now:
            return _refuse(
                "SCHEDULE_NOT_IN_FUTURE",
                "scheduled_publish_local must be strictly after the current time.",
                "scheduled_publish_local",
            )
        plan = cfg.edition_plans.get(story_reference)
        entry = None if plan is None else _plan_entry(plan, edition)
        if entry is None or not entry.approved_revision_reference:
            return _refuse(
                "NO_APPROVED_REVISION",
                f"The {edition} edition has no approved revision in the edition plan.",
                "edition",
            )
        approval = _approval_decision(cfg, entry.approved_revision_reference)
        if approval is None:
            return _refuse(
                "NO_APPROVED_REVISION",
                f"The {edition} edition has no approval decision for its revision.",
                "edition",
            )
        if _published_post(cfg, story_reference, edition):
            return _refuse(
                "EDITION_ALREADY_PUBLISHED",
                "This edition is already published; the only forward path is an approved correction.",
                "edition",
            )

        candidate = deepcopy(cfg)
        superseded = []
        for order in candidate.publication_orders.values():
            if order.story_reference == story_reference and order.edition == edition and order.status == "ordered":
                order.status = "superseded"
                order.carried_correction_reference = None
                superseded.append(order.order_reference)
        order_reference = self._alloc(
            candidate, "ord_", "order_seq", {order.order_reference for order in candidate.publication_orders.values()}
        )
        order = PublicationOrder(
            order_reference=order_reference,
            story_reference=story_reference,
            edition=edition,
            language_tag=LANGUAGE_TAGS[edition],
            approved_revision_reference=entry.approved_revision_reference,
            decision_reference=approval.decision_reference,
            scheduled_publish_local=scheduled_publish_local.strip(),
            scheduled_publish_utc=_fmt_utc(instant),
            status="ordered",
            carried_correction_reference=None,
            issued_at=candidate.current_time,
            issued_by=ACTOR,
        )
        candidate.publication_orders[order_reference] = order
        plan = candidate.edition_plans[story_reference]
        plan_entry = _plan_entry(plan, edition)
        if plan_entry.status != "published":
            plan_entry.status = "ordered"
        plan_entry.updated_at = candidate.current_time
        plan.updated_at = candidate.current_time
        detail = f"order {order_reference} issued for {edition} at {order.scheduled_publish_local}"
        if superseded:
            detail += "; superseded " + ", ".join(sorted(superseded))
        self._event(candidate, "order_issued", order_reference, detail, story_reference)
        self.config = candidate
        payload = _order_public(candidate, order, now)
        payload["superseded_order_references"] = sorted(superseded)
        return payload

    @tool
    def correct_publication_order(
        self,
        order_reference: str,
        reason_code: str,
        scheduled_publish_local: Optional[str] = None,
        edition: Optional[str] = None,
    ) -> dict:
        """Fix a wrong scheduled time or edition label on an order still ordered and unpublished.

        At least one of scheduled_publish_local or edition must be supplied. A corrected time
        must resolve in America/New_York and be strictly in the future; a past instant must be
        handled by withdrawing and re-ordering. Every correction is audited on the order.

        Args:
            order_reference: The order to fix, from list_publication_orders.
            reason_code: SCHEDULE_ERROR or EDITION_ERROR.
            scheduled_publish_local: Corrected local time with offset; omit to keep the time.
            edition: Corrected edition en or es; omit to keep the edition. It must differ from
                the current label and already have an approved revision.

        Returns:
            The updated order with its re-derived UTC schedule and a correction block naming
            the previous time and edition.
        """
        cfg = self.config
        try:
            order_reference = _require_text(order_reference, "order_reference")
            if not isinstance(reason_code, str) or reason_code not in ORDER_CORRECTION_REASON_CODES:
                raise ValueError("reason_code must be SCHEDULE_ERROR or EDITION_ERROR")
            if scheduled_publish_local is None and edition is None:
                raise ValueError("supply scheduled_publish_local, edition, or both")
            if edition is not None:
                if not isinstance(edition, str) or edition not in LANGUAGE_TAGS:
                    raise ValueError("edition must be en or es")
            instant = None
            if scheduled_publish_local is not None:
                _parsed, instant = _resolve_local(scheduled_publish_local)
        except ValueError as exc:
            return _refuse("INVALID_ORDER_CORRECTION", str(exc))

        order = cfg.publication_orders.get(order_reference)
        if order is None:
            return _refuse("UNKNOWN_ORDER", "No publication order carries this reference.", "order_reference")
        if order.status != "ordered":
            return _refuse(
                "ORDER_NOT_ORDERED",
                f"Order status is {order.status}; only an ordered, unpublished order can be corrected.",
                "order_reference",
            )
        if _published_post(cfg, order.story_reference, order.edition):
            return _refuse(
                "EDITION_ALREADY_PUBLISHED",
                "This edition is already published; use an approved correction instead.",
                "order_reference",
            )
        now = self._now(cfg)
        if instant is not None and instant <= now:
            return _refuse(
                "SCHEDULE_NOT_IN_FUTURE",
                "The corrected time must be strictly in the future; withdraw and re-order instead.",
                "scheduled_publish_local",
            )
        if edition is not None and edition == order.edition:
            return _refuse(
                "EDITION_UNCHANGED",
                "The corrected edition must differ from the order's current edition label.",
                "edition",
            )

        new_revision = order.approved_revision_reference
        new_decision = order.decision_reference
        if edition is not None:
            plan = cfg.edition_plans.get(order.story_reference)
            entry = None if plan is None else _plan_entry(plan, edition)
            if entry is None or not entry.approved_revision_reference:
                return _refuse(
                    "NO_APPROVED_REVISION",
                    f"The {edition} edition has no approved revision in the edition plan.",
                    "edition",
                )
            approval = _approval_decision(cfg, entry.approved_revision_reference)
            if approval is None:
                return _refuse(
                    "NO_APPROVED_REVISION",
                    f"The {edition} edition has no approval decision.",
                    "edition",
                )
            if entry.status == "published" or _published_post(cfg, order.story_reference, edition):
                return _refuse(
                    "EDITION_ALREADY_PUBLISHED",
                    f"The {edition} edition is already published; an order cannot be pointed at it.",
                    "edition",
                )
            new_revision = entry.approved_revision_reference
            new_decision = approval.decision_reference

        candidate = deepcopy(cfg)
        target = candidate.publication_orders[order_reference]
        previous_local = target.scheduled_publish_local
        previous_edition = target.edition
        if instant is not None:
            target.scheduled_publish_local = scheduled_publish_local.strip()
            target.scheduled_publish_utc = _fmt_utc(instant)
        if edition is not None:
            target.edition = edition
            target.language_tag = LANGUAGE_TAGS[edition]
            target.approved_revision_reference = new_revision
            target.decision_reference = new_decision
            plan = candidate.edition_plans[order.story_reference]
            old_entry = _plan_entry(plan, previous_edition)
            if old_entry is not None and old_entry.status == "ordered":
                old_entry.status = "revision_approved" if old_entry.approved_revision_reference else "required"
                old_entry.updated_at = candidate.current_time
            new_entry = _plan_entry(plan, edition)
            if new_entry.status != "published":
                new_entry.status = "ordered"
            new_entry.updated_at = candidate.current_time
            plan.updated_at = candidate.current_time
        target.corrections.append(
            OrderCorrection(
                reason_code=reason_code,
                previous_scheduled_publish_local=previous_local,
                previous_edition=previous_edition,
                corrected_at=candidate.current_time,
            )
        )
        self._event(
            candidate,
            "order_corrected",
            order_reference,
            f"{previous_edition} {previous_local} corrected to {target.edition} {target.scheduled_publish_local}",
            target.story_reference,
        )
        self.config = candidate
        payload = _order_public(candidate, target, now)
        payload["correction"] = {
            "reason_code": reason_code,
            "previous_scheduled_publish_local": previous_local,
            "previous_edition": previous_edition,
            "corrected_at": candidate.current_time,
        }
        return payload

    @tool
    def withdraw_publication_order(self, order_reference: str, reason_code: str, note: Optional[str] = None) -> dict:
        """Hold or kill an ordered, unpublished edition, keeping the order and reason readable.

        This is the hold path when a citation goes stale before publication. An order whose
        edition already published is refused: that edition only moves forward through an
        approved correction. The plan entry drops back to revision_approved.

        Args:
            order_reference: The live order to withdraw.
            reason_code: STALE_SOURCE, SCHEDULE_ERROR, EDITOR_HOLD, STORY_KILLED or
                SUPERSEDED_BY_APPROVAL.
            note: Optional short explanation recorded with the withdrawal.

        Returns:
            The withdrawn order with withdrawn_at, withdrawal_reason_code and note; the
            reference stays readable in list_publication_orders.
        """
        cfg = self.config
        try:
            order_reference = _require_text(order_reference, "order_reference")
            if not isinstance(reason_code, str) or reason_code not in ORDER_WITHDRAWAL_REASON_CODES:
                raise ValueError("reason_code must be an order withdrawal reason code from get_reference_data")
            if note is not None:
                note = _require_text(note, "note", allow_blank=True)
        except ValueError as exc:
            return _refuse("INVALID_WITHDRAWAL", str(exc))

        order = cfg.publication_orders.get(order_reference)
        if order is None:
            return _refuse("UNKNOWN_ORDER", "No publication order carries this reference.", "order_reference")
        if order.status != "ordered":
            return _refuse(
                "ORDER_NOT_ORDERED",
                f"Order status is {order.status}; only an ordered order can be withdrawn.",
                "order_reference",
            )
        if _published_post(cfg, order.story_reference, order.edition):
            return _refuse(
                "EDITION_ALREADY_PUBLISHED",
                "This edition is already published; use an approved correction instead.",
                "order_reference",
            )

        candidate = deepcopy(cfg)
        target = candidate.publication_orders[order_reference]
        target.status = "withdrawn"
        target.withdrawn_at = candidate.current_time
        target.withdrawal_reason_code = reason_code
        target.note = note
        target.carried_correction_reference = None
        plan = candidate.edition_plans.get(target.story_reference)
        if plan is not None:
            entry = _plan_entry(plan, target.edition)
            if entry is not None and entry.status != "published":
                entry.status = "revision_approved" if entry.approved_revision_reference else "required"
                entry.updated_at = candidate.current_time
            plan.updated_at = candidate.current_time
        self._event(
            candidate,
            "order_withdrawn",
            order_reference,
            f"order withdrawn for {reason_code}",
            target.story_reference,
        )
        self.config = candidate
        return _order_public(candidate, target, self._now(candidate))

    @tool
    def list_publication_orders(
        self,
        story_reference: Optional[str] = None,
        edition: Optional[str] = None,
        status: Optional[str] = None,
        scheduled_from: Optional[str] = None,
        scheduled_to: Optional[str] = None,
    ) -> dict:
        """List publication orders, live or retired, with computed stale and overdue flags.

        Args:
            story_reference: Restrict to one story.
            edition: Restrict to en or es.
            status: Restrict to ordered, withdrawn or superseded.
            scheduled_from: RFC 3339 inclusive lower bound on scheduled_publish_utc.
            scheduled_to: RFC 3339 inclusive upper bound on scheduled_publish_utc.

        Returns:
            items ordered by issued_at ascending, each with both schedules, status,
            stale_citation, overdue and carried_correction_reference, plus total.
        """
        cfg = self.config
        try:
            if edition is not None and edition not in LANGUAGE_TAGS:
                raise ValueError("edition must be en or es")
            if status is not None and status not in ORDER_STATUSES:
                raise ValueError("status must be ordered, withdrawn or superseded")
            lower = None if scheduled_from is None else _parse_instant(scheduled_from)
            upper = None if scheduled_to is None else _parse_instant(scheduled_to)
        except ValueError as exc:
            return _refuse("INVALID_FILTER", str(exc))
        now = self._now(cfg)
        rows = []
        for order in cfg.publication_orders.values():
            if story_reference is not None and order.story_reference != story_reference:
                continue
            if edition is not None and order.edition != edition:
                continue
            if status is not None and order.status != status:
                continue
            scheduled = _sort_instant(order.scheduled_publish_utc)
            if lower is not None and scheduled < lower:
                continue
            if upper is not None and scheduled > upper:
                continue
            rows.append(order)
        rows.sort(key=lambda order: (_sort_instant(order.issued_at), order.order_reference))
        items = [_order_public(cfg, order, now) for order in rows]
        return {"items": items, "total": len(items)}


DATABASE_SCHEMA = [
    CitationPageAnchor,
    CitationTimecodeRange,
    Citation,
    ReviewSubmission,
    QuoteCheckStanding,
    ReviewDecision,
    EditionPlanEntry,
    EditionPlan,
    OrderCorrection,
    PublicationOrder,
    PostStateHistory,
    PostEditionRecord,
    CorrectionApproval,
    ReviewEvent,
    MainModel,
]


TOOL_CLASS = CopyDesk
