"""StoryDesk — the drafting desk of the Arden Falls city newsroom.

The assigned reporter (later the edition translator) opens a story case from a
TipLine assignment reference, drafts numbered revisions in English and Spanish
citing SourceIndex quote checks, records verification questions, submits for
review and reworks after a return.  It never publishes.
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Closed catalogues
# ---------------------------------------------------------------------------

EDITIONS: List[Dict[str, object]] = [
    {"edition": "en", "label": "English", "language_tag": "en", "primary": True},
    {"edition": "es", "label": "Spanish", "language_tag": "es", "primary": False},
]
EDITION_TAGS: Dict[str, str] = {"en": "en", "es": "es"}

REVISION_STATUSES = ["draft", "submitted", "returned", "approved", "discarded"]
REVIEW_DECISIONS = ["returned", "approved"]
RETURN_REASON_CODES = [
    "citations_stale",
    "attribution_unsupported",
    "wording_imprecise",
    "translation_mismatch",
    "missing_attribution",
    "legal_review",
    "other",
]
CITATION_STANDINGS = ["citable", "stale_superseded", "withdrawn", "unverified"]
QUESTION_STATUSES = ["open", "resolved", "withdrawn"]
RESOLUTION_KINDS = ["internal_answer", "quote_check", "editor_instruction"]
DISCARD_REASON_CODES = [
    "abandoned",
    "superseded_by_newer_draft",
    "wrong_edition",
    "wrong_citation",
    "duplicate",
]
CITATION_REMOVAL_REASON_CODES = [
    "mis_keyed_reference",
    "wrong_wording",
    "claim_dropped",
    "source_superseded",
]
HANDOFF_AMENDMENT_REASON_CODES = [
    "filing_window_moved",
    "reporter_reassigned",
    "brief_amended",
    "provenance_corrected",
    "assignment_withdrawn",
]
ANCHOR_TYPES = ["page_line", "timecode"]
PRIORITY_VALUES = ["low", "normal", "high"]
CLAIMED_DOCUMENT_KINDS = [
    "utility_notice",
    "agency_report",
    "council_transcript",
    "press_release",
    "other",
]
ASSIGNMENT_STATUSES = ["open", "withdrawn"]
EVENT_TYPES = [
    "case_opened",
    "handoff_amended",
    "revision_drafted",
    "revision_updated",
    "revision_discarded",
    "citation_added",
    "citation_removed",
    "standing_recorded",
    "question_raised",
    "question_resolved",
    "revision_submitted",
    "decision_recorded",
]

# The opening instant: Monday 20 July 2026, 10:00 EDT (14:00Z).
INITIAL_TIME = "2026-07-20T14:00:00+00:00"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_instant(value: str) -> datetime:
    """Parse an RFC 3339 instant.  Raises ValueError when it is not one."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("not an RFC 3339 instant")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("instant must carry a UTC offset")
    return parsed


def _local_instant(value: str) -> str:
    """Parse and re-render an instant in Arden Falls local time (-04:00)."""
    parsed = _parse_instant(value)
    return parsed.astimezone(timezone(timedelta(hours=-4))).isoformat()


def _is_date(value: str) -> bool:
    """True only for an exact YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return False
    return parsed.isoformat() == value


def _blank(value: Optional[str]) -> bool:
    return value is None or not isinstance(value, str) or not value.strip()


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class AssignmentHandoff(BaseModel):
    assignment_reference: str
    slug: str
    brief: str
    reporter_id: str
    reporter_display_name: str
    filing_due_at: str
    priority: str
    topic_codes: List[str] = Field(default_factory=list)
    claimed_document_kind: str
    claimed_document_title: str
    claimed_document_date: str
    assignment_opened_at: str
    assignment_status: str = "open"
    handoff_version: int = 1
    amended_at: Optional[str] = None
    amendment_reason_code: Optional[str] = None


class StoryCase(BaseModel):
    story_reference: str
    assignment_reference: str
    slug: str
    brief: str
    reporter_id: str
    reporter_display_name: str
    filing_due_at: str
    priority: str
    topic_codes: List[str] = Field(default_factory=list)
    claimed_document_kind: str
    claimed_document_title: str
    claimed_document_date: str
    inherited_handoff_version: int
    opened_at: str
    opened_by: str
    primary_edition: str = "en"
    status: str = "open"
    latest_revision_number: int = 0
    revision_count: int = 0
    open_question_count: int = 0


class SubmittedSnapshot(BaseModel):
    headline: str
    body: str
    byline: str
    edition: str
    citation_references: List[str] = Field(default_factory=list)
    citation_standings: Dict[str, str] = Field(default_factory=dict)
    open_questions: List[str] = Field(default_factory=list)
    effective_filing_due_at: str


class DecisionRecord(BaseModel):
    decision: str
    decision_reason_code: Optional[str] = None
    decision_note: Optional[str] = None
    decided_at: str
    decided_by: str


class StoryRevision(BaseModel):
    revision_reference: str
    story_reference: str
    revision_number: int
    edition: str
    language_tag: str
    headline: str
    body: str
    byline: str
    translated_by: Optional[str] = None
    derived_from_revision_reference: Optional[str] = None
    status: str = "draft"
    created_at: str
    updated_at: str
    submitted_at: Optional[str] = None
    late_submission: bool = False
    submitted_snapshot: Optional[SubmittedSnapshot] = None
    decision: Optional[str] = None
    decision_reason_code: Optional[str] = None
    decision_note: Optional[str] = None
    decided_at: Optional[str] = None
    decided_by: Optional[str] = None
    decision_history: List[DecisionRecord] = Field(default_factory=list)
    discarded_at: Optional[str] = None
    discard_reason_code: Optional[str] = None


class RevisionCitation(BaseModel):
    citation_id: str
    revision_reference: str
    quote_check_reference: str
    source_reference: str
    source_revision_id: str
    anchor_type: str
    page_anchor: Optional[str] = None
    timecode_range: Optional[str] = None
    checked_wording: str
    check_language: str
    quoted_wording: str
    claim_summary: str
    added_at: str
    removed_at: Optional[str] = None
    removal_reason_code: Optional[str] = None


class SourceQuoteCheck(BaseModel):
    quote_check_reference: str
    source_reference: str
    source_revision_id: str
    anchor_type: str
    page_anchor: Optional[str] = None
    timecode_range: Optional[str] = None
    checked_wording: str
    check_language: str
    checked_at: str
    recorded_at: str


class QuoteCheckStanding(BaseModel):
    quote_check_reference: str
    status: str
    source_revision_id: str
    effective_at: str
    recorded_at: str
    note: Optional[str] = None


class VerificationQuestion(BaseModel):
    question_reference: str
    story_reference: str
    raised_on_revision_number: Optional[int] = None
    question_text: str
    status: str = "open"
    raised_at: str
    raised_by: str
    resolution_note: Optional[str] = None
    resolution_kind: Optional[str] = None
    resolved_at: Optional[str] = None


class RevisionEvent(BaseModel):
    event_reference: str
    story_reference: Optional[str] = None
    revision_reference: Optional[str] = None
    event_type: str
    occurred_at: str
    actor: str
    details: Dict[str, str] = Field(default_factory=dict)


class MainModel(BaseModel):
    current_time: str = INITIAL_TIME
    story_seq: int = 0
    revision_seq: int = 0
    citation_seq: int = 0
    question_seq: int = 0
    event_seq: int = 0
    assignments: Dict[str, AssignmentHandoff] = Field(default_factory=dict)
    cases: Dict[str, StoryCase] = Field(default_factory=dict)
    revisions: Dict[str, StoryRevision] = Field(default_factory=dict)
    citations: Dict[str, RevisionCitation] = Field(default_factory=dict)
    quote_checks: Dict[str, SourceQuoteCheck] = Field(default_factory=dict)
    standings: List[QuoteCheckStanding] = Field(default_factory=list)
    questions: Dict[str, VerificationQuestion] = Field(default_factory=dict)
    events: List[RevisionEvent] = Field(default_factory=list)


DATABASE_SCHEMA = [
    AssignmentHandoff,
    StoryCase,
    SubmittedSnapshot,
    DecisionRecord,
    StoryRevision,
    RevisionCitation,
    SourceQuoteCheck,
    QuoteCheckStanding,
    VerificationQuestion,
    RevisionEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/assignments",
        "/quote_checks",
        "/standings",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/story_seq",
        "/revision_seq",
        "/citation_seq",
        "/question_seq",
        "/event_seq",
    ],
    "collections": {
        "/assignments": {"key": "assignment_reference"},
        "/quote_checks": {"key": "quote_check_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host's path permissions cannot express."""
    checks = after.get("quote_checks", {}) or {}
    for ref, row in checks.items():
        if row.get("quote_check_reference") != ref:
            raise ValueError(
                f"quote check {ref}: quote_check_reference must equal its key "
                f"({row.get('quote_check_reference')!r} given)"
            )
        anchor = row.get("anchor_type")
        if anchor not in ANCHOR_TYPES:
            raise ValueError(
                f"quote check {ref}: anchor_type {anchor!r} is not one of {ANCHOR_TYPES}"
            )
        if anchor == "page_line" and _blank(row.get("page_anchor")):
            raise ValueError(
                f"quote check {ref}: a page_line check needs page_anchor such as 'p.2 ln.14'"
            )
        if anchor == "timecode" and _blank(row.get("timecode_range")):
            raise ValueError(
                f"quote check {ref}: a timecode check needs timecode_range such as "
                f"'00:14:32-00:14:51'"
            )
        if _blank(row.get("checked_wording")):
            raise ValueError(f"quote check {ref}: checked_wording must not be empty")

    standings = after.get("standings", []) or []
    for row in standings:
        ref = row.get("quote_check_reference")
        if ref not in checks:
            raise ValueError(
                f"standing event for {ref!r}: no such quote check in quote_checks"
            )
        if row.get("status") not in CITATION_STANDINGS:
            raise ValueError(
                f"standing event for {ref}: status {row.get('status')!r} is not one of "
                f"{CITATION_STANDINGS}"
            )
        if row.get("source_revision_id") != checks[ref].get("source_revision_id"):
            raise ValueError(
                f"standing event for {ref}: source_revision_id "
                f"{row.get('source_revision_id')!r} must match the check's "
                f"{checks[ref].get('source_revision_id')!r}"
            )

    assignments = after.get("assignments", {}) or {}
    for ref, row in assignments.items():
        if row.get("assignment_reference") != ref:
            raise ValueError(
                f"assignment {ref}: assignment_reference must equal its key "
                f"({row.get('assignment_reference')!r} given)"
            )
        if _blank(row.get("slug")):
            raise ValueError(f"assignment {ref}: slug must not be empty")
        if _blank(row.get("reporter_id")):
            raise ValueError(f"assignment {ref}: reporter_id must not be empty")
        if row.get("priority") not in PRIORITY_VALUES:
            raise ValueError(
                f"assignment {ref}: priority {row.get('priority')!r} is not one of "
                f"{PRIORITY_VALUES}"
            )
        if row.get("assignment_status") not in ASSIGNMENT_STATUSES:
            raise ValueError(
                f"assignment {ref}: assignment_status {row.get('assignment_status')!r} is "
                f"not one of {ASSIGNMENT_STATUSES}"
            )
        if row.get("claimed_document_kind") not in CLAIMED_DOCUMENT_KINDS:
            raise ValueError(
                f"assignment {ref}: claimed_document_kind "
                f"{row.get('claimed_document_kind')!r} is not one of "
                f"{CLAIMED_DOCUMENT_KINDS}"
            )
        if not _is_date(row.get("claimed_document_date", "")):
            raise ValueError(
                f"assignment {ref}: claimed_document_date must be an exact YYYY-MM-DD date"
            )
        try:
            _parse_instant(row.get("filing_due_at", ""))
            _parse_instant(row.get("assignment_opened_at", ""))
        except ValueError as exc:
            raise ValueError(
                f"assignment {ref}: filing_due_at and assignment_opened_at must be "
                f"RFC 3339 instants with an offset ({exc})"
            ) from exc


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class StoryDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    @property
    def _now(self) -> str:
        return _local_instant(self.config.current_time)

    def _next_story(self) -> str:
        while True:
            self.config.story_seq += 1
            candidate = f"story-{self.config.story_seq:04d}"
            if candidate not in self.config.cases:
                return candidate

    def _next_revision(self) -> str:
        while True:
            self.config.revision_seq += 1
            candidate = f"rev-{self.config.revision_seq:04d}"
            if candidate not in self.config.revisions:
                return candidate

    def _next_citation(self) -> str:
        while True:
            self.config.citation_seq += 1
            candidate = f"cit-{self.config.citation_seq:04d}"
            if candidate not in self.config.citations:
                return candidate

    def _next_question(self) -> str:
        while True:
            self.config.question_seq += 1
            candidate = f"q-{self.config.question_seq:04d}"
            if candidate not in self.config.questions:
                return candidate

    def _next_event(self) -> str:
        self.config.event_seq += 1
        return f"evt-{self.config.event_seq:04d}"

    def _log(self, story: Optional[str], revision: Optional[str], event_type: str,
             actor: str, details: Optional[Dict[str, str]] = None) -> None:
        self.config.events.append(
            RevisionEvent(
                event_reference=self._next_event(),
                story_reference=story,
                revision_reference=revision,
                event_type=event_type,
                occurred_at=self._now,
                actor=actor,
                details={k: v for k, v in (details or {}).items() if v is not None},
            )
        )

    def _governing_standing(self, check_ref: str) -> Optional[QuoteCheckStanding]:
        now = _parse_instant(self.config.current_time)
        governing: Optional[QuoteCheckStanding] = None
        for event in self.config.standings:
            if event.quote_check_reference != check_ref:
                continue
            if _parse_instant(event.effective_at) > now:
                continue
            governing = event
        return governing

    def _standing_of(self, check_ref: str) -> str:
        event = self._governing_standing(check_ref)
        return event.status if event else "unverified"

    def _standing_as_of(self, check_ref: str) -> Optional[str]:
        event = self._governing_standing(check_ref)
        return event.effective_at if event else None

    def _case_of(self, story_reference: str) -> Optional[StoryCase]:
        return self.config.cases.get(story_reference)

    def _case_for_assignment(self, assignment_reference: str) -> Optional[StoryCase]:
        for case in self.config.cases.values():
            if case.assignment_reference == assignment_reference:
                return case
        return None

    def _current_handoff(self, assignment_reference: str) -> Optional[AssignmentHandoff]:
        return self.config.assignments.get(assignment_reference)

    def _effective_filing_due(self, case: StoryCase) -> str:
        handoff = self._current_handoff(case.assignment_reference)
        if handoff is not None:
            return handoff.filing_due_at
        return case.filing_due_at

    def _active_citations(self, revision_reference: str) -> List[RevisionCitation]:
        return [
            c for c in self.config.citations.values()
            if c.revision_reference == revision_reference and c.removed_at is None
        ]

    def _removed_citations(self, revision_reference: str) -> List[RevisionCitation]:
        return [
            c for c in self.config.citations.values()
            if c.revision_reference == revision_reference and c.removed_at is not None
        ]

    def _questions_for(self, story_reference: str,
                       revision_number: Optional[int] = None) -> List[VerificationQuestion]:
        rows = [q for q in self.config.questions.values()
                if q.story_reference == story_reference]
        if revision_number is not None:
            rows = [q for q in rows if q.raised_on_revision_number == revision_number]
        rows.sort(key=lambda q: q.question_reference)
        return rows

    def _citation_view(self, citation: RevisionCitation) -> dict:
        return {
            "citation_id": citation.citation_id,
            "revision_reference": citation.revision_reference,
            "quote_check_reference": citation.quote_check_reference,
            "source_reference": citation.source_reference,
            "source_revision_id": citation.source_revision_id,
            "anchor_type": citation.anchor_type,
            "page_anchor": citation.page_anchor,
            "timecode_range": citation.timecode_range,
            "checked_wording": citation.checked_wording,
            "check_language": citation.check_language,
            "quoted_wording": citation.quoted_wording,
            "claim_summary": citation.claim_summary,
            "standing": self._standing_of(citation.quote_check_reference),
            "standing_as_of": self._standing_as_of(citation.quote_check_reference),
            "added_at": citation.added_at,
            "removed_at": citation.removed_at,
            "removal_reason_code": citation.removal_reason_code,
        }

    def _revision_view(self, revision: StoryRevision) -> dict:
        active = sorted(self._active_citations(revision.revision_reference),
                        key=lambda c: c.citation_id)
        removed = sorted(self._removed_citations(revision.revision_reference),
                         key=lambda c: c.citation_id)
        questions = [
            {
                "question_reference": q.question_reference,
                "question_text": q.question_text,
                "status": q.status,
                "raised_on_revision_number": q.raised_on_revision_number,
                "resolution_kind": q.resolution_kind,
                "resolution_note": q.resolution_note,
            }
            for q in self._questions_for(revision.story_reference,
                                         revision.revision_number)
        ]
        return {
            "revision_reference": revision.revision_reference,
            "story_reference": revision.story_reference,
            "revision_number": revision.revision_number,
            "edition": revision.edition,
            "language_tag": revision.language_tag,
            "headline": revision.headline,
            "body": revision.body,
            "byline": revision.byline,
            "translated_by": revision.translated_by,
            "derived_from_revision_reference": revision.derived_from_revision_reference,
            "status": revision.status,
            "created_at": revision.created_at,
            "updated_at": revision.updated_at,
            "submitted_at": revision.submitted_at,
            "late_submission": revision.late_submission,
            "submitted_snapshot": (
                revision.submitted_snapshot.model_dump()
                if revision.submitted_snapshot is not None else None
            ),
            "citations": [self._citation_view(c) for c in active],
            "removed_citations": [self._citation_view(c) for c in removed],
            "questions": questions,
            "decision": revision.decision,
            "decision_reason_code": revision.decision_reason_code,
            "decision_note": revision.decision_note,
            "decided_at": revision.decided_at,
            "decided_by": revision.decided_by,
            "decision_history": [d.model_dump() for d in revision.decision_history],
            "discarded_at": revision.discarded_at,
            "discard_reason_code": revision.discard_reason_code,
        }

    # -- catalogues ---------------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Returns every closed catalogue needed to draft and read revisions.

        Use it to pick valid edition, decision, reason, standing, question and
        resolution values before calling a write tool. It is a pure read of
        static catalogues and changes nothing.

        Returns:
            A dict of closed sets: editions with language tags and the primary
            edition, revision statuses, review decisions, return reason codes,
            citation standings, question statuses, resolution kinds, discard
            and citation-removal reason codes, handoff amendment reasons,
            anchor types, priority values, and the edition coverage rule.
        """
        return {
            "editions": [dict(e) for e in EDITIONS],
            "revision_statuses": list(REVISION_STATUSES),
            "review_decisions": list(REVIEW_DECISIONS),
            "return_reason_codes": list(RETURN_REASON_CODES),
            "citation_standings": list(CITATION_STANDINGS),
            "question_statuses": list(QUESTION_STATUSES),
            "resolution_kinds": list(RESOLUTION_KINDS),
            "discard_reason_codes": list(DISCARD_REASON_CODES),
            "citation_removal_reason_codes": list(CITATION_REMOVAL_REASON_CODES),
            "handoff_amendment_reason_codes": list(HANDOFF_AMENDMENT_REASON_CODES),
            "anchor_types": list(ANCHOR_TYPES),
            "priority_values": list(PRIORITY_VALUES),
            "claimed_document_kinds": list(CLAIMED_DOCUMENT_KINDS),
            "edition_coverage_rule": (
                "an es revision must name the en revision it translates and cite "
                "every currently citable quote check that en revision cites"
            ),
        }

    # -- handoff inbox ------------------------------------------------------

    @tool
    def record_assignment_handoff(
        self,
        assignment_reference: str,
        slug: str,
        brief: str,
        reporter_id: str,
        reporter_display_name: str,
        filing_due_at: str,
        priority: str,
        topic_codes: List[str],
        claimed_document_kind: str,
        claimed_document_title: str,
        claimed_document_date: str,
        assignment_opened_at: str,
        assignment_status: str,
        amendment_reason_code: Optional[str] = None,
    ) -> dict:
        """Registers TipLine's assignment readback so a case can be opened.

        The first call for an assignment_reference stores handoff_version 1.
        Each later call must repeat the complete handoff as TipLine now holds
        it plus amendment_reason_code; it stores version + 1, stamps amended_at
        with the desk clock and never rewrites revisions already drafted. A
        withdrawal (assignment_status 'withdrawn' with reason
        'assignment_withdrawn') also withdraws the linked case.

        Args:
            assignment_reference: TipLine's opaque assignment key, e.g.
                'eastside-lead-lines'; immutable.
            slug: Story slug; immutable after the first receipt.
            brief: Assignment brief text as TipLine holds it.
            reporter_id: Assigned reporter's roster id.
            reporter_display_name: Reporter name, the default byline source.
            filing_due_at: Filing deadline as RFC 3339 with an offset, e.g.
                '2026-07-20T16:00:00-04:00'; advisory only.
            priority: 'low', 'normal' or 'high'.
            topic_codes: Topic codes, e.g. ['eastside-water'].
            claimed_document_kind: 'utility_notice', 'agency_report',
                'council_transcript', 'press_release' or 'other'.
            claimed_document_title: Document title as the sender claims it.
            claimed_document_date: Claimed document date, YYYY-MM-DD.
            assignment_opened_at: When TipLine opened it, RFC 3339 with offset;
                immutable.
            assignment_status: 'open' or 'withdrawn'.
            amendment_reason_code: Required from the second call on:
                'filing_window_moved', 'reporter_reassigned', 'brief_amended',
                'provenance_corrected' or 'assignment_withdrawn'.

        Returns:
            The stored handoff row with handoff_version, amended_at,
            amendment_reason_code and the linked case_opened/story_reference.
        """
        if _blank(assignment_reference):
            return _err("handoff_reference_required",
                        "assignment_reference must be a non-empty TipLine key",
                        "assignment_reference")
        if _blank(slug):
            return _err("handoff_slug_required", "slug must not be empty", "slug")
        if not isinstance(brief, str):
            return _err("handoff_brief_invalid", "brief must be a string", "brief")
        if _blank(reporter_id):
            return _err("handoff_reporter_required",
                        "reporter_id must not be empty", "reporter_id")
        if _blank(reporter_display_name):
            return _err("handoff_reporter_required",
                        "reporter_display_name must not be empty",
                        "reporter_display_name")
        if priority not in PRIORITY_VALUES:
            return _err("handoff_priority_invalid",
                        f"priority {priority!r} is not one of {PRIORITY_VALUES}",
                        "priority")
        if not isinstance(topic_codes, list) or any(
                not isinstance(t, str) for t in topic_codes):
            return _err("handoff_topics_invalid",
                        "topic_codes must be a list of strings", "topic_codes")
        if claimed_document_kind not in CLAIMED_DOCUMENT_KINDS:
            return _err("handoff_document_kind_invalid",
                        f"claimed_document_kind {claimed_document_kind!r} is not one of "
                        f"{CLAIMED_DOCUMENT_KINDS}", "claimed_document_kind")
        if not isinstance(claimed_document_title, str):
            return _err("handoff_document_title_invalid",
                        "claimed_document_title must be a string",
                        "claimed_document_title")
        if not _is_date(claimed_document_date):
            return _err("handoff_document_date_invalid",
                        "claimed_document_date must be an exact YYYY-MM-DD date",
                        "claimed_document_date")
        if assignment_status not in ASSIGNMENT_STATUSES:
            return _err("handoff_status_invalid",
                        f"assignment_status {assignment_status!r} is not one of "
                        f"{ASSIGNMENT_STATUSES}", "assignment_status")
        try:
            due = _parse_instant(filing_due_at)
        except (ValueError, TypeError):
            return _err("handoff_filing_window_invalid",
                        "filing_due_at must be an RFC 3339 instant carrying an offset, "
                        "e.g. 2026-07-20T16:00:00-04:00", "filing_due_at")
        try:
            opened = _parse_instant(assignment_opened_at)
        except (ValueError, TypeError):
            return _err("handoff_opened_at_invalid",
                        "assignment_opened_at must be an RFC 3339 instant carrying an "
                        "offset, e.g. 2026-07-20T10:05:00-04:00",
                        "assignment_opened_at")
        if amendment_reason_code is not None and (
                amendment_reason_code not in HANDOFF_AMENDMENT_REASON_CODES):
            return _err("handoff_reason_invalid",
                        f"amendment_reason_code {amendment_reason_code!r} is not one of "
                        f"{HANDOFF_AMENDMENT_REASON_CODES}",
                        "amendment_reason_code")

        existing = self.config.assignments.get(assignment_reference)
        now = self._now

        if existing is None:
            if amendment_reason_code is not None:
                return _err("handoff_reason_unexpected",
                            "the first handoff for an assignment is version 1 and takes "
                            "no amendment_reason_code", "amendment_reason_code")
            if assignment_status == "withdrawn":
                return _err("handoff_withdrawn_on_arrival",
                            "a withdrawal cannot be the first handoff for an assignment; "
                            "record the open assignment first", "assignment_status")
            row = AssignmentHandoff(
                assignment_reference=assignment_reference,
                slug=slug,
                brief=brief,
                reporter_id=reporter_id,
                reporter_display_name=reporter_display_name,
                filing_due_at=_local_instant(filing_due_at),
                priority=priority,
                topic_codes=list(topic_codes),
                claimed_document_kind=claimed_document_kind,
                claimed_document_title=claimed_document_title,
                claimed_document_date=claimed_document_date,
                assignment_opened_at=_local_instant(assignment_opened_at),
                assignment_status=assignment_status,
                handoff_version=1,
                amended_at=None,
                amendment_reason_code=None,
            )
            self.config.assignments[assignment_reference] = row
            return self._handoff_view(row)

        if existing.assignment_status == "withdrawn":
            return _err("handoff_withdrawn",
                        "this assignment was already withdrawn; the handoff is terminal",
                        "assignment_reference")
        if amendment_reason_code is None:
            return _err("handoff_reason_required",
                        "an amending handoff requires amendment_reason_code, e.g. "
                        "'brief_amended' or 'assignment_withdrawn'",
                        "amendment_reason_code")
        if slug != existing.slug:
            return _err("handoff_slug_immutable",
                        "slug cannot change after the first handoff receipt", "slug")
        if opened != _parse_instant(existing.assignment_opened_at):
            return _err("handoff_opened_at_immutable",
                        "assignment_opened_at cannot change after the first handoff "
                        "receipt", "assignment_opened_at")
        if due < _parse_instant(existing.filing_due_at):
            return _err("handoff_filing_window_backwards",
                        "filing_due_at must not be earlier than the previously recorded "
                        f"{existing.filing_due_at}", "filing_due_at")
        if assignment_status == "withdrawn" and amendment_reason_code != "assignment_withdrawn":
            return _err("handoff_withdrawal_reason_required",
                        "a withdrawal must carry amendment_reason_code "
                        "'assignment_withdrawn'", "amendment_reason_code")
        if amendment_reason_code == "assignment_withdrawn" and assignment_status != "withdrawn":
            return _err("handoff_withdrawal_status_required",
                        "amendment_reason_code 'assignment_withdrawn' requires "
                        "assignment_status 'withdrawn'", "assignment_status")

        updated = existing.model_copy(deep=True)
        updated.brief = brief
        updated.reporter_id = reporter_id
        updated.reporter_display_name = reporter_display_name
        updated.filing_due_at = _local_instant(filing_due_at)
        updated.priority = priority
        updated.topic_codes = list(topic_codes)
        updated.claimed_document_kind = claimed_document_kind
        updated.claimed_document_title = claimed_document_title
        updated.claimed_document_date = claimed_document_date
        updated.assignment_status = assignment_status
        updated.handoff_version = existing.handoff_version + 1
        updated.amended_at = now
        updated.amendment_reason_code = amendment_reason_code
        self.config.assignments[assignment_reference] = updated

        case = self._case_for_assignment(assignment_reference)
        if case is not None:
            if assignment_status == "withdrawn":
                updated_case = case.model_copy(deep=True)
                updated_case.status = "withdrawn"
                self.config.cases[updated_case.story_reference] = updated_case
            self._log(case.story_reference, None, "handoff_amended", "TipLine",
                      {"handoff_version": str(updated.handoff_version),
                       "amendment_reason_code": amendment_reason_code,
                       "assignment_status": assignment_status})
        return self._handoff_view(updated)

    @tool
    def list_assignments(
        self,
        assignment_status: Optional[str] = None,
        reporter_id: Optional[str] = None,
        slug: Optional[str] = None,
        topic_code: Optional[str] = None,
        filing_due_from: Optional[str] = None,
        filing_due_to: Optional[str] = None,
        case_opened: Optional[bool] = None,
    ) -> dict:
        """Lists the handoff inbox so the operator can find a reference to open.

        Pure read over received handoffs, newest received handoff version first.

        Args:
            assignment_status: Filter by 'open' or 'withdrawn'.
            reporter_id: Filter by assigned reporter roster id.
            slug: Filter by exact slug.
            topic_code: Filter to handoffs whose topic_codes contain this value.
            filing_due_from: Lower bound on filing_due_at, RFC 3339 with offset.
            filing_due_to: Upper bound on filing_due_at, RFC 3339 with offset.
            case_opened: true for assignments already opened as a case, false for
                unopened ones; omit for both.

        Returns:
            {'assignments': [...], 'count': n} with one row per assignment
            carrying its current handoff_version and linked story_reference.
        """
        if assignment_status is not None and assignment_status not in ASSIGNMENT_STATUSES:
            return _err("handoff_status_invalid",
                        f"assignment_status {assignment_status!r} is not one of "
                        f"{ASSIGNMENT_STATUSES}", "assignment_status")
        low = None
        high = None
        try:
            if filing_due_from is not None:
                low = _parse_instant(filing_due_from)
            if filing_due_to is not None:
                high = _parse_instant(filing_due_to)
        except (ValueError, TypeError):
            return _err("filing_window_filter_invalid",
                        "filing_due_from and filing_due_to must be RFC 3339 instants "
                        "carrying an offset", "filing_due_from")
        rows = list(self.config.assignments.values())
        rows.sort(key=lambda h: h.assignment_reference)
        rows.sort(key=lambda h: _parse_instant(h.assignment_opened_at), reverse=True)
        out: List[dict] = []
        for handoff in rows:
            case = self._case_for_assignment(handoff.assignment_reference)
            if assignment_status is not None and handoff.assignment_status != assignment_status:
                continue
            if reporter_id is not None and handoff.reporter_id != reporter_id:
                continue
            if slug is not None and handoff.slug != slug:
                continue
            if topic_code is not None and topic_code not in handoff.topic_codes:
                continue
            if low is not None and _parse_instant(handoff.filing_due_at) < low:
                continue
            if high is not None and _parse_instant(handoff.filing_due_at) > high:
                continue
            if case_opened is not None and (case is not None) != case_opened:
                continue
            out.append({
                "assignment_reference": handoff.assignment_reference,
                "slug": handoff.slug,
                "reporter_id": handoff.reporter_id,
                "reporter_display_name": handoff.reporter_display_name,
                "filing_due_at": handoff.filing_due_at,
                "priority": handoff.priority,
                "topic_codes": list(handoff.topic_codes),
                "assignment_status": handoff.assignment_status,
                "handoff_version": handoff.handoff_version,
                "amended_at": handoff.amended_at,
                "case_opened": case is not None,
                "story_reference": case.story_reference if case is not None else None,
            })
        return {"assignments": out, "count": len(out)}

    @tool
    def open_story_case(self, assignment_reference: str, opened_by: str) -> dict:
        """Opens the single drafting case for an assignment reference.

        Inherits the slug, brief, reporter, filing window, priority, topics and
        claimed document provenance from the current handoff version. The tip's
        raw text is never inherited. One case per assignment reference, ever.

        Args:
            assignment_reference: Assignment key from list_assignments, e.g.
                'eastside-lead-lines'.
            opened_by: Display name of the operator opening the case, e.g.
                'Marisol Vega'.

        Returns:
            The case header with story_reference (the key every later call
            needs), inherited_handoff_version, status, latest_revision_number
            0 and empty revisions/open_questions lists.
        """
        if _blank(assignment_reference):
            return _err("handoff_reference_required",
                        "assignment_reference must be a non-empty TipLine key",
                        "assignment_reference")
        if _blank(opened_by):
            return _err("opened_by_required",
                        "opened_by must name the operator opening the case",
                        "opened_by")
        handoff = self._current_handoff(assignment_reference)
        if handoff is None:
            return _err("handoff_not_found",
                        "no handoff received for that assignment reference; record it "
                        "with record_assignment_handoff first", "assignment_reference")
        if handoff.assignment_status != "open":
            return _err("handoff_withdrawn",
                        "the assignment was withdrawn; no case can be opened",
                        "assignment_reference")
        if self._case_for_assignment(assignment_reference) is not None:
            return _err("case_exists",
                        "a story case already exists for this assignment reference",
                        "assignment_reference")
        story_reference = self._next_story()
        case = StoryCase(
            story_reference=story_reference,
            assignment_reference=handoff.assignment_reference,
            slug=handoff.slug,
            brief=handoff.brief,
            reporter_id=handoff.reporter_id,
            reporter_display_name=handoff.reporter_display_name,
            filing_due_at=handoff.filing_due_at,
            priority=handoff.priority,
            topic_codes=list(handoff.topic_codes),
            claimed_document_kind=handoff.claimed_document_kind,
            claimed_document_title=handoff.claimed_document_title,
            claimed_document_date=handoff.claimed_document_date,
            inherited_handoff_version=handoff.handoff_version,
            opened_at=self._now,
            opened_by=opened_by,
            primary_edition="en",
            status="open",
            latest_revision_number=0,
            revision_count=0,
            open_question_count=0,
        )
        self.config.cases[story_reference] = case
        self._log(story_reference, None, "case_opened", opened_by,
                  {"assignment_reference": assignment_reference,
                   "handoff_version": str(handoff.handoff_version)})
        return self._case_header(case)

    def _case_header(self, case: StoryCase) -> dict:
        handoff = self._current_handoff(case.assignment_reference)
        current_version = handoff.handoff_version if handoff is not None else case.inherited_handoff_version
        revisions = sorted(
            [r for r in self.config.revisions.values()
             if r.story_reference == case.story_reference],
            key=lambda r: r.revision_number,
        )
        open_questions = [
            {
                "question_reference": q.question_reference,
                "raised_on_revision_number": q.raised_on_revision_number,
                "question_text": q.question_text,
                "status": q.status,
                "raised_at": q.raised_at,
                "raised_by": q.raised_by,
            }
            for q in self._questions_for(case.story_reference) if q.status == "open"
        ]
        return {
            "story_reference": case.story_reference,
            "assignment_reference": case.assignment_reference,
            "slug": case.slug,
            "brief": case.brief,
            "reporter_id": case.reporter_id,
            "reporter_display_name": case.reporter_display_name,
            "filing_due_at": case.filing_due_at,
            "effective_filing_due_at": self._effective_filing_due(case),
            "priority": case.priority,
            "topic_codes": list(case.topic_codes),
            "claimed_document_kind": case.claimed_document_kind,
            "claimed_document_title": case.claimed_document_title,
            "claimed_document_date": case.claimed_document_date,
            "inherited_handoff_version": case.inherited_handoff_version,
            "current_handoff_version": current_version,
            "handoff_amended": current_version != case.inherited_handoff_version,
            "current_handoff": (
                {
                    "brief": handoff.brief,
                    "reporter_id": handoff.reporter_id,
                    "reporter_display_name": handoff.reporter_display_name,
                    "filing_due_at": handoff.filing_due_at,
                    "priority": handoff.priority,
                    "topic_codes": list(handoff.topic_codes),
                    "assignment_status": handoff.assignment_status,
                    "handoff_version": handoff.handoff_version,
                    "amended_at": handoff.amended_at,
                    "amendment_reason_code": handoff.amendment_reason_code,
                }
                if handoff is not None else None
            ),
            "primary_edition": case.primary_edition,
            "status": case.status,
            "opened_at": case.opened_at,
            "opened_by": case.opened_by,
            "latest_revision_number": case.latest_revision_number,
            "revision_count": case.revision_count,
            "open_question_count": len(open_questions),
            "revisions": [
                {
                    "revision_reference": r.revision_reference,
                    "revision_number": r.revision_number,
                    "edition": r.edition,
                    "language_tag": r.language_tag,
                    "status": r.status,
                    "headline": r.headline,
                    "citation_count": len(self._active_citations(r.revision_reference)),
                    "stale_citation_count": len([
                        c for c in self._active_citations(r.revision_reference)
                        if self._standing_of(c.quote_check_reference) != "citable"]),
                    "open_question_count": len([
                        q for q in self._questions_for(case.story_reference,
                                                       r.revision_number)
                        if q.status == "open"]),
                }
                for r in revisions
            ],
            "open_questions": open_questions,
        }

    def _handoff_view(self, handoff: AssignmentHandoff) -> dict:
        case = self._case_for_assignment(handoff.assignment_reference)
        return {
            "assignment_reference": handoff.assignment_reference,
            "slug": handoff.slug,
            "brief": handoff.brief,
            "reporter_id": handoff.reporter_id,
            "reporter_display_name": handoff.reporter_display_name,
            "filing_due_at": handoff.filing_due_at,
            "priority": handoff.priority,
            "topic_codes": list(handoff.topic_codes),
            "claimed_document_kind": handoff.claimed_document_kind,
            "claimed_document_title": handoff.claimed_document_title,
            "claimed_document_date": handoff.claimed_document_date,
            "assignment_opened_at": handoff.assignment_opened_at,
            "assignment_status": handoff.assignment_status,
            "handoff_version": handoff.handoff_version,
            "amended_at": handoff.amended_at,
            "amendment_reason_code": handoff.amendment_reason_code,
            "case_opened": case is not None,
            "story_reference": case.story_reference if case is not None else None,
        }

    # -- source quote checks ------------------------------------------------

    @tool
    def record_source_quote_check(
        self,
        quote_check_reference: str,
        source_reference: str,
        source_revision_id: str,
        anchor_type: str,
        checked_wording: str,
        check_language: str,
        checked_at: str,
        page_anchor: Optional[str] = None,
        timecode_range: Optional[str] = None,
        status: Optional[str] = None,
        effective_at: Optional[str] = None,
    ) -> dict:
        """Mirrors a SourceIndex quote check so revisions can cite it.

        Stores one check per quote_check_reference and seeds its initial
        standing, which defaults to 'citable' and defaults to taking effect at
        the desk clock. The check record is never rewritten; a re-check after a
        source revision was superseded arrives as a new quote_check_reference.

        Args:
            quote_check_reference: SourceIndex's check key, e.g. 'qc-0001'.
            source_reference: SourceIndex result reference the passage was opened
                from, e.g. 'src-utility-notice-2026-07-17'.
            source_revision_id: Source document revision checked, e.g.
                'notice-rev-1'.
            anchor_type: 'page_line' or 'timecode'.
            checked_wording: Exact wording verified at the anchor.
            check_language: Language tag of the checked wording, e.g. 'en'.
            checked_at: When SourceIndex recorded the check, RFC 3339 with
                offset.
            page_anchor: Page and line anchor, required for page_line checks,
                e.g. 'p.2 ln.14'.
            timecode_range: Transcript segment, required for timecode checks,
                e.g. '00:14:32-00:14:51'.
            status: Initial standing: 'citable', 'stale_superseded',
                'withdrawn' or 'unverified'; defaults to 'citable'.
            effective_at: When that standing takes effect, RFC 3339 with offset;
                defaults to the desk clock and must not be in the future.

        Returns:
            The mirrored check with its governing standing and standing_as_of,
            whose quote_check_reference is what add_citation cites.
        """
        if _blank(quote_check_reference):
            return _err("check_reference_required",
                        "quote_check_reference must be a non-empty SourceIndex key",
                        "quote_check_reference")
        if quote_check_reference in self.config.quote_checks:
            return _err("check_already_recorded",
                        "this quote check was already mirrored; a re-check arrives as a "
                        "new quote_check_reference", "quote_check_reference")
        if _blank(source_reference):
            return _err("check_source_required",
                        "source_reference must not be empty", "source_reference")
        if _blank(source_revision_id):
            return _err("check_source_revision_required",
                        "source_revision_id must not be empty", "source_revision_id")
        if anchor_type not in ANCHOR_TYPES:
            return _err("check_anchor_type_invalid",
                        f"anchor_type {anchor_type!r} is not one of {ANCHOR_TYPES}",
                        "anchor_type")
        if anchor_type == "page_line" and _blank(page_anchor):
            return _err("check_page_anchor_required",
                        "a page_line check needs page_anchor such as 'p.2 ln.14'",
                        "page_anchor")
        if anchor_type == "timecode" and _blank(timecode_range):
            return _err("check_timecode_required",
                        "a timecode check needs timecode_range such as "
                        "'00:14:32-00:14:51'", "timecode_range")
        if _blank(checked_wording):
            return _err("check_wording_required",
                        "checked_wording must not be empty", "checked_wording")
        if _blank(check_language):
            return _err("check_language_required",
                        "check_language must not be empty", "check_language")
        try:
            _parse_instant(checked_at)
        except (ValueError, TypeError):
            return _err("check_checked_at_invalid",
                        "checked_at must be an RFC 3339 instant carrying an offset",
                        "checked_at")
        initial_status = "citable" if status is None else status
        if initial_status not in CITATION_STANDINGS:
            return _err("check_status_invalid",
                        f"status {initial_status!r} is not one of {CITATION_STANDINGS}",
                        "status")
        now = self._now
        effective = now if effective_at is None else effective_at
        try:
            effective_parsed = _parse_instant(effective)
        except (ValueError, TypeError):
            return _err("check_effective_at_invalid",
                        "effective_at must be an RFC 3339 instant carrying an offset",
                        "effective_at")
        if effective_parsed > _parse_instant(self.config.current_time):
            return _err("check_effective_at_future",
                        "a quote check cannot be verified in the future; effective_at "
                        "must not be later than the current clock", "effective_at")
        check = SourceQuoteCheck(
            quote_check_reference=quote_check_reference,
            source_reference=source_reference,
            source_revision_id=source_revision_id,
            anchor_type=anchor_type,
            page_anchor=page_anchor if anchor_type == "page_line" else None,
            timecode_range=timecode_range if anchor_type == "timecode" else None,
            checked_wording=checked_wording,
            check_language=check_language,
            checked_at=_local_instant(checked_at),
            recorded_at=now,
        )
        self.config.quote_checks[quote_check_reference] = check
        self.config.standings.append(QuoteCheckStanding(
            quote_check_reference=quote_check_reference,
            status=initial_status,
            source_revision_id=source_revision_id,
            effective_at=_local_instant(effective),
            recorded_at=now,
            note=None,
        ))
        self._log(None, None, "standing_recorded", "SourceIndex",
                  {"quote_check_reference": quote_check_reference,
                   "standing": initial_status})
        return self._check_view(check)

    def _check_view(self, check: SourceQuoteCheck) -> dict:
        return {
            "quote_check_reference": check.quote_check_reference,
            "source_reference": check.source_reference,
            "source_revision_id": check.source_revision_id,
            "anchor_type": check.anchor_type,
            "page_anchor": check.page_anchor,
            "timecode_range": check.timecode_range,
            "checked_wording": check.checked_wording,
            "check_language": check.check_language,
            "checked_at": check.checked_at,
            "recorded_at": check.recorded_at,
            "standing": self._standing_of(check.quote_check_reference),
            "standing_as_of": self._standing_as_of(check.quote_check_reference),
        }

    @tool
    def list_source_quote_checks(
        self,
        source_reference: Optional[str] = None,
        source_revision_id: Optional[str] = None,
        standing: Optional[str] = None,
    ) -> dict:
        """Lists mirrored quote checks with the standing governing right now.

        Pure read, newest mirrored check first, so the operator can find the
        check references to cite and see which went stale after a source
        revision was superseded.

        Args:
            source_reference: Filter by SourceIndex result reference.
            source_revision_id: Filter by the source document revision checked.
            standing: Filter by governing standing: 'citable',
                'stale_superseded', 'withdrawn' or 'unverified'.

        Returns:
            {'checks': [...], 'count': n}, each check carrying its anchor,
            checked wording and governing standing with standing_as_of.
        """
        if standing is not None and standing not in CITATION_STANDINGS:
            return _err("check_status_invalid",
                        f"standing {standing!r} is not one of {CITATION_STANDINGS}",
                        "standing")
        rows = sorted(self.config.quote_checks.values(),
                      key=lambda c: c.quote_check_reference, reverse=True)
        out: List[dict] = []
        for check in rows:
            if source_reference is not None and check.source_reference != source_reference:
                continue
            if source_revision_id is not None and check.source_revision_id != source_revision_id:
                continue
            view = self._check_view(check)
            if standing is not None and view["standing"] != standing:
                continue
            out.append(view)
        return {"checks": out, "count": len(out)}

    @tool
    def record_quote_check_standing(
        self,
        quote_check_reference: str,
        status: str,
        source_revision_id: str,
        effective_at: str,
        note: Optional[str] = None,
    ) -> dict:
        """Mirrors a SourceIndex citable-status change for one quote check.

        The event is appended, never applied in place: every revision citing the
        check, including submitted and approved ones whose frozen snapshot is
        untouched, immediately shows the new governing standing. An event dated
        after the desk clock is stored but does not govern until the clock
        reaches it.

        Args:
            quote_check_reference: The check whose standing changed, e.g.
                'qc-0001'.
            status: 'citable', 'stale_superseded', 'withdrawn' or 'unverified'.
            source_revision_id: The source document revision the check was
                recorded against; must equal the check's own.
            effective_at: When the change takes effect, RFC 3339 with offset;
                must not precede the check's latest standing event.
            note: Optional SourceIndex note, e.g. the reissued line count.

        Returns:
            The check's governing_status and governing_effective_at, any
            pending_events not yet effective, and affected_citations naming the
            revisions citing the check.
        """
        check = self.config.quote_checks.get(quote_check_reference)
        if check is None:
            return _err("check_not_found",
                        "no mirrored quote check with that reference; record it with "
                        "record_source_quote_check first", "quote_check_reference")
        if status not in CITATION_STANDINGS:
            return _err("check_status_invalid",
                        f"status {status!r} is not one of {CITATION_STANDINGS}",
                        "status")
        if source_revision_id != check.source_revision_id:
            return _err("standing_source_revision_mismatch",
                        f"source_revision_id {source_revision_id!r} does not match the "
                        f"check's {check.source_revision_id!r}; a re-check against a "
                        f"new revision is a new quote_check_reference",
                        "source_revision_id")
        try:
            effective_parsed = _parse_instant(effective_at)
        except (ValueError, TypeError):
            return _err("standing_effective_at_invalid",
                        "effective_at must be an RFC 3339 instant carrying an offset",
                        "effective_at")
        prior = [e for e in self.config.standings
                 if e.quote_check_reference == quote_check_reference]
        latest = max(prior, key=lambda e: _parse_instant(e.effective_at)) if prior else None
        if latest is not None and effective_parsed < _parse_instant(latest.effective_at):
            return _err("standing_effective_at_backwards",
                        "effective_at must not precede the check's latest standing event "
                        f"({latest.effective_at})", "effective_at")
        self.config.standings.append(QuoteCheckStanding(
            quote_check_reference=quote_check_reference,
            status=status,
            source_revision_id=source_revision_id,
            effective_at=_local_instant(effective_at),
            recorded_at=self._now,
            note=note,
        ))
        affected = sorted({
            c.revision_reference for c in self.config.citations.values()
            if c.quote_check_reference == quote_check_reference
        })
        self._log(None, None, "standing_recorded", "SourceIndex",
                  {"quote_check_reference": quote_check_reference,
                   "standing": status,
                   "effective_at": _local_instant(effective_at)})
        now = _parse_instant(self.config.current_time)
        pending = [
            {"status": e.status, "effective_at": e.effective_at}
            for e in self.config.standings
            if e.quote_check_reference == quote_check_reference
            and _parse_instant(e.effective_at) > now
        ]
        governing = self._governing_standing(quote_check_reference)
        return {
            "quote_check_reference": quote_check_reference,
            "source_revision_id": source_revision_id,
            "governing_status": governing.status if governing else "unverified",
            "governing_effective_at": governing.effective_at if governing else None,
            "pending_events": pending,
            "affected_citations": {"revisions": affected, "count": len(affected)},
        }

    # -- case reads ---------------------------------------------------------

    @tool
    def get_story_case(self, story_reference: str) -> dict:
        """Reads one case: inherited snapshot, handoff drift and its revisions.

        Pure read. Shows the values inherited when the case opened beside the
        current handoff version and a handoff_amended flag, the numbered
        revisions in number order with citation and open-question counts, and
        the open verification questions.

        Args:
            story_reference: Case key from open_story_case or list_story_cases,
                e.g. 'story-0001'.

        Returns:
            The case header including story_reference, inherited and current
            handoff versions, effective_filing_due_at, status, revisions[] and
            open_questions[].
        """
        if _blank(story_reference):
            return _err("story_reference_required",
                        "story_reference must not be empty", "story_reference")
        case = self._case_of(story_reference)
        if case is None:
            return _err("story_not_found", "no story case with that reference",
                        "story_reference")
        return self._case_header(case)

    @tool
    def list_story_cases(
        self,
        assignment_reference: Optional[str] = None,
        slug: Optional[str] = None,
        reporter_id: Optional[str] = None,
        status: Optional[str] = None,
        edition: Optional[str] = None,
        revision_status: Optional[str] = None,
    ) -> dict:
        """Finds drafting cases by assignment, slug, reporter or revision state.

        Pure read, newest case first, with per-status revision counts.

        Args:
            assignment_reference: Filter by the TipLine assignment key.
            slug: Filter by exact slug.
            reporter_id: Filter by reporter roster id.
            status: Filter by case status: 'open' or 'withdrawn'.
            edition: Only cases with at least one revision in this edition: 'en'
                or 'es'.
            revision_status: Only cases with at least one revision in this
                status: 'draft', 'submitted', 'returned', 'approved' or
                'discarded'.

        Returns:
            {'cases': [...], 'count': n}, each row with story_reference,
            latest_revision_number, revisions_by_status and open question count.
        """
        if status is not None and status not in ("open", "withdrawn"):
            return _err("case_status_invalid",
                        f"status {status!r} is not 'open' or 'withdrawn'", "status")
        if edition is not None and edition not in EDITION_TAGS:
            return _err("edition_invalid",
                        f"edition {edition!r} is not one of {list(EDITION_TAGS)}",
                        "edition")
        if revision_status is not None and revision_status not in REVISION_STATUSES:
            return _err("revision_status_invalid",
                        f"revision_status {revision_status!r} is not one of "
                        f"{REVISION_STATUSES}", "revision_status")
        cases = sorted(self.config.cases.values(),
                       key=lambda c: c.story_reference, reverse=True)
        out: List[dict] = []
        for case in cases:
            revisions = [r for r in self.config.revisions.values()
                         if r.story_reference == case.story_reference]
            if assignment_reference is not None and case.assignment_reference != assignment_reference:
                continue
            if slug is not None and case.slug != slug:
                continue
            if reporter_id is not None and case.reporter_id != reporter_id:
                continue
            if status is not None and case.status != status:
                continue
            if edition is not None and not any(r.edition == edition for r in revisions):
                continue
            if revision_status is not None and not any(
                    r.status == revision_status for r in revisions):
                continue
            by_status = {s: 0 for s in REVISION_STATUSES}
            for r in revisions:
                by_status[r.status] = by_status.get(r.status, 0) + 1
            out.append({
                "story_reference": case.story_reference,
                "assignment_reference": case.assignment_reference,
                "slug": case.slug,
                "reporter_display_name": case.reporter_display_name,
                "status": case.status,
                "latest_revision_number": case.latest_revision_number,
                "revision_count": len(revisions),
                "revisions_by_status": by_status,
                "open_question_count": len([
                    q for q in self._questions_for(case.story_reference)
                    if q.status == "open"]),
            })
        return {"cases": out, "count": len(out)}

    # -- revisions ----------------------------------------------------------

    def _derived_link_error(self, case: StoryCase, edition: str,
                            derived: Optional[str],
                            own_reference: Optional[str] = None) -> Optional[dict]:
        """Shared edition/translation-link rule for create and update."""
        if edition == "es":
            if _blank(derived):
                return _err(
                    "translation_source_required",
                    "an es revision must name the en revision of the same case it "
                    "translates in derived_from_revision_reference",
                    "derived_from_revision_reference")
            source = self.config.revisions.get(derived)
            if source is None:
                return _err("translation_source_invalid",
                            "derived_from_revision_reference names no revision",
                            "derived_from_revision_reference")
            if source.story_reference != case.story_reference:
                return _err("translation_source_invalid",
                            "the derived-from revision belongs to another story case",
                            "derived_from_revision_reference")
            if source.edition != "en":
                return _err("translation_source_invalid",
                            "an es revision must derive from an en revision, not "
                            f"{source.edition!r}", "derived_from_revision_reference")
            return None
        if derived is not None:
            source = self.config.revisions.get(derived)
            if source is None:
                return _err("derived_revision_invalid",
                            "derived_from_revision_reference names no revision",
                            "derived_from_revision_reference")
            if own_reference is not None and derived == own_reference:
                return _err("derived_revision_invalid",
                            "a revision cannot derive from itself",
                            "derived_from_revision_reference")
            if source.story_reference != case.story_reference:
                return _err("derived_revision_invalid",
                            "the derived-from revision belongs to another story case",
                            "derived_from_revision_reference")
            if source.edition != "en":
                return _err("derived_revision_invalid",
                            "an en revision can only derive from an earlier en "
                            "revision, not one in edition "
                            f"{source.edition!r}",
                            "derived_from_revision_reference")
        return None

    @tool
    def save_revision_draft(
        self,
        story_reference: str,
        edition: str,
        headline: str,
        body: str,
        byline: str,
        translated_by: Optional[str] = None,
        derived_from_revision_reference: Optional[str] = None,
    ) -> dict:
        """Creates the next numbered draft revision of a story case.

        The number is latest_revision_number + 1 and is shared across editions,
        so an English revision 2 and a Spanish revision 3 are normal. An es
        draft must name the en revision of the same case it translates; an en
        draft may name an earlier en revision it reworks. Nothing is reserved
        for publication here.

        Args:
            story_reference: Case key from open_story_case, e.g. 'story-0001'.
            edition: 'en' or 'es'; language_tag is derived from it.
            headline: Headline as it would run; must not be blank.
            body: Plain-text body paragraphs; must not be blank.
            byline: Credit line, e.g. 'By Marisol Vega'; must not be blank.
            translated_by: Translator credit; only on an es draft.
            derived_from_revision_reference: For es, the en revision this renders
                (required); for en, optionally the earlier en revision reworked.

        Returns:
            The new draft revision with revision_reference (the key for citations
            and submission), revision_number, edition, language_tag and status
            'draft'.
        """
        case = self._case_of(story_reference) if not _blank(story_reference) else None
        if case is None:
            return _err("story_not_found", "no story case with that reference",
                        "story_reference")
        if case.status != "open":
            return _err("story_withdrawn",
                        "the assignment was withdrawn; no new drafts are accepted",
                        "story_reference")
        if edition not in EDITION_TAGS:
            return _err("edition_invalid",
                        f"edition {edition!r} is not one of {list(EDITION_TAGS)}",
                        "edition")
        if _blank(headline):
            return _err("revision_headline_required",
                        "headline must not be empty", "headline")
        if _blank(body):
            return _err("revision_body_required", "body must not be empty", "body")
        if _blank(byline):
            return _err("revision_byline_required",
                        "byline must not be empty", "byline")
        if edition == "en" and translated_by is not None:
            return _err("translated_by_not_allowed",
                        "translated_by is only meaningful on an es revision; draft the "
                        "Spanish rendering as edition 'es'", "translated_by")
        link_error = self._derived_link_error(case, edition,
                                              derived_from_revision_reference)
        if link_error is not None:
            return link_error
        now = self._now
        revision_reference = self._next_revision()
        revision = StoryRevision(
            revision_reference=revision_reference,
            story_reference=case.story_reference,
            revision_number=case.latest_revision_number + 1,
            edition=edition,
            language_tag=EDITION_TAGS[edition],
            headline=headline,
            body=body,
            byline=byline,
            translated_by=translated_by if edition == "es" else None,
            derived_from_revision_reference=derived_from_revision_reference,
            status="draft",
            created_at=now,
            updated_at=now,
        )
        updated_case = case.model_copy(deep=True)
        updated_case.latest_revision_number = revision.revision_number
        updated_case.revision_count = case.revision_count + 1
        self.config.revisions[revision_reference] = revision
        self.config.cases[updated_case.story_reference] = updated_case
        self._log(case.story_reference, revision_reference, "revision_drafted",
                  case.reporter_display_name,
                  {"revision_number": str(revision.revision_number),
                   "edition": edition})
        return {
            "revision_reference": revision.revision_reference,
            "story_reference": revision.story_reference,
            "revision_number": revision.revision_number,
            "edition": revision.edition,
            "language_tag": revision.language_tag,
            "headline": revision.headline,
            "body": revision.body,
            "byline": revision.byline,
            "translated_by": revision.translated_by,
            "derived_from_revision_reference": revision.derived_from_revision_reference,
            "status": revision.status,
            "created_at": revision.created_at,
            "updated_at": revision.updated_at,
            "submitted_at": None,
            "late_submission": False,
            "submitted_snapshot": None,
            "citations": [],
            "decision": None,
            "discarded_at": None,
        }

    @tool
    def update_revision_draft(
        self,
        revision_reference: str,
        headline: Optional[str] = None,
        body: Optional[str] = None,
        byline: Optional[str] = None,
        edition: Optional[str] = None,
        translated_by: Optional[str] = None,
        derived_from_revision_reference: Optional[str] = None,
    ) -> dict:
        """Corrects a draft revision's text, byline, edition or translation link.

        Only a draft is editable: a submitted, returned, approved or discarded
        revision is immutable and rework means drafting the next number. Only
        the supplied fields change, and the edition rules are re-checked on the
        resulting revision before anything is written.

        Args:
            revision_reference: Draft revision key, e.g. 'rev-0001'.
            headline: Replacement headline; omit to keep the current one.
            body: Replacement body; omit to keep the current one.
            byline: Replacement credit line; omit to keep the current one.
            edition: Replacement edition, 'en' or 'es'; language_tag is
                re-derived.
            translated_by: Replacement translator credit.
            derived_from_revision_reference: Replacement translation or rework
                link; must be an en revision of the same case.

        Returns:
            The updated draft with revision_reference, revision_number, edition,
            status, updated_at and citation_count.
        """
        revision = self.config.revisions.get(revision_reference) \
            if not _blank(revision_reference) else None
        if revision is None:
            return _err("revision_not_found", "no revision with that reference",
                        "revision_reference")
        if revision.status != "draft":
            return _err("revision_immutable",
                        "only a draft revision can be edited; draft the next numbered "
                        "revision", "revision_reference")
        case = self._case_of(revision.story_reference)
        if case is None:
            return _err("story_not_found", "the owning story case is missing",
                        "revision_reference")
        for field_name, value in (("headline", headline), ("body", body),
                                  ("byline", byline)):
            if value is not None and _blank(value):
                return _err(f"revision_{field_name}_required",
                            f"{field_name} must not be empty when supplied", field_name)
        if edition is not None and edition not in EDITION_TAGS:
            return _err("edition_invalid",
                        f"edition {edition!r} is not one of {list(EDITION_TAGS)}",
                        "edition")
        candidate = revision.model_copy(deep=True)
        if headline is not None:
            candidate.headline = headline
        if body is not None:
            candidate.body = body
        if byline is not None:
            candidate.byline = byline
        if edition is not None:
            candidate.edition = edition
            candidate.language_tag = EDITION_TAGS[edition]
        if translated_by is not None:
            candidate.translated_by = translated_by
        if derived_from_revision_reference is not None:
            candidate.derived_from_revision_reference = derived_from_revision_reference
        if candidate.edition == "en":
            candidate.translated_by = None
        link_error = self._derived_link_error(
            case, candidate.edition, candidate.derived_from_revision_reference,
            own_reference=candidate.revision_reference)
        if link_error is not None:
            return link_error
        candidate.updated_at = self._now
        self.config.revisions[candidate.revision_reference] = candidate
        self._log(candidate.story_reference, candidate.revision_reference,
                  "revision_updated", case.reporter_display_name,
                  {"revision_number": str(candidate.revision_number),
                   "edition": candidate.edition})
        return {
            "revision_reference": candidate.revision_reference,
            "story_reference": candidate.story_reference,
            "revision_number": candidate.revision_number,
            "edition": candidate.edition,
            "language_tag": candidate.language_tag,
            "headline": candidate.headline,
            "body": candidate.body,
            "byline": candidate.byline,
            "translated_by": candidate.translated_by,
            "derived_from_revision_reference": candidate.derived_from_revision_reference,
            "status": candidate.status,
            "updated_at": candidate.updated_at,
            "citation_count": len(self._active_citations(candidate.revision_reference)),
            "submitted_at": candidate.submitted_at,
        }

    @tool
    def discard_revision_draft(self, revision_reference: str,
                               discard_reason_code: str) -> dict:
        """Terminates an unsent draft with a reason, keeping it readable.

        The revision, its number and its citations stay inspectable and the
        number is never reused, so the gap in the case's numbering is visible.

        Args:
            revision_reference: Draft revision key, e.g. 'rev-0001'.
            discard_reason_code: 'abandoned', 'superseded_by_newer_draft',
                'wrong_edition', 'wrong_citation' or 'duplicate'.

        Returns:
            The discarded revision with status 'discarded', discarded_at,
            discard_reason_code and citation_count.
        """
        revision = self.config.revisions.get(revision_reference) \
            if not _blank(revision_reference) else None
        if revision is None:
            return _err("revision_not_found", "no revision with that reference",
                        "revision_reference")
        if discard_reason_code not in DISCARD_REASON_CODES:
            return _err("discard_reason_invalid",
                        f"discard_reason_code {discard_reason_code!r} is not one of "
                        f"{DISCARD_REASON_CODES}", "discard_reason_code")
        if revision.status != "draft":
            return _err("revision_not_draft",
                        "only an unsent draft can be discarded", "revision_reference")
        candidate = revision.model_copy(deep=True)
        candidate.status = "discarded"
        candidate.discarded_at = self._now
        candidate.discard_reason_code = discard_reason_code
        candidate.updated_at = candidate.discarded_at
        self.config.revisions[candidate.revision_reference] = candidate
        discard_case = self._case_of(candidate.story_reference)
        self._log(candidate.story_reference, candidate.revision_reference,
                  "revision_discarded",
                  discard_case.reporter_display_name if discard_case else "desk",
                  {"revision_number": str(candidate.revision_number),
                   "edition": candidate.edition,
                   "discard_reason_code": discard_reason_code})
        return {
            "revision_reference": candidate.revision_reference,
            "story_reference": candidate.story_reference,
            "revision_number": candidate.revision_number,
            "edition": candidate.edition,
            "status": candidate.status,
            "discarded_at": candidate.discarded_at,
            "discard_reason_code": candidate.discard_reason_code,
            "citation_count": len(self._active_citations(candidate.revision_reference)),
        }

    @tool
    def get_story_revision(self, revision_reference: str) -> dict:
        """Reads one revision in full: text, snapshot, citations and decision.

        Pure read; this is the call a reviewer-style reader uses. Each active
        citation shows the checked source wording beside the edition's own
        quoted wording with the standing governing at the current clock, and
        removed citations stay listed separately.

        Args:
            revision_reference: Revision key, e.g. 'rev-0002'.

        Returns:
            The revision with language_tag, frozen submitted_snapshot, citations[],
            removed_citations[], questions[], decision fields and
            decision_history[].
        """
        revision = self.config.revisions.get(revision_reference) \
            if not _blank(revision_reference) else None
        if revision is None:
            return _err("revision_not_found", "no revision with that reference",
                        "revision_reference")
        return self._revision_view(revision)

    # -- citations ----------------------------------------------------------

    @tool
    def add_citation(
        self,
        revision_reference: str,
        quote_check_reference: str,
        quoted_wording: str,
        claim_summary: str,
    ) -> dict:
        """Attaches a mirrored SourceIndex quote check to a draft revision.

        The anchor, source reference, checked wording and language are copied
        from the mirrored check, never from the caller. On an en revision the
        quoted wording must be the checked wording verbatim; an es revision may
        carry the Spanish rendering while the checked wording stays visible
        beside it. StoryDesk never re-verifies wording or changes a standing.

        Args:
            revision_reference: Draft revision key, e.g. 'rev-0002'.
            quote_check_reference: Check key from list_source_quote_checks, e.g.
                'qc-0001'.
            quoted_wording: The edition's rendering of the quotation: verbatim
                for en, the Spanish rendering for es.
            claim_summary: The claim in the revision this quotation supports.

        Returns:
            The citation with citation_id, the mirrored anchor and checked
            wording, quoted_wording, claim_summary and its current standing.
        """
        revision = self.config.revisions.get(revision_reference) \
            if not _blank(revision_reference) else None
        if revision is None:
            return _err("revision_not_found", "no revision with that reference",
                        "revision_reference")
        if revision.status != "draft":
            return _err("citation_revision_immutable",
                        "citations can only be added to a draft revision; draft the next "
                        "numbered revision", "revision_reference")
        check = self.config.quote_checks.get(quote_check_reference) \
            if not _blank(quote_check_reference) else None
        if check is None:
            return _err("check_not_found",
                        "no mirrored quote check with that reference; record it with "
                        "record_source_quote_check first", "quote_check_reference")
        if any(c.quote_check_reference == quote_check_reference
               for c in self._active_citations(revision_reference)):
            return _err("citation_duplicate_check",
                        "this quote check is already cited on the revision",
                        "quote_check_reference")
        if _blank(quoted_wording):
            return _err("citation_wording_required",
                        "quoted_wording must not be empty", "quoted_wording")
        if _blank(claim_summary):
            return _err("citation_claim_required",
                        "claim_summary must not be empty", "claim_summary")
        if revision.edition == "en" and quoted_wording != check.checked_wording:
            return _err("citation_wording_mismatch",
                        "an en citation must quote the checked wording verbatim: "
                        f"{check.checked_wording!r}", "quoted_wording")
        citation = RevisionCitation(
            citation_id=self._next_citation(),
            revision_reference=revision.revision_reference,
            quote_check_reference=check.quote_check_reference,
            source_reference=check.source_reference,
            source_revision_id=check.source_revision_id,
            anchor_type=check.anchor_type,
            page_anchor=check.page_anchor,
            timecode_range=check.timecode_range,
            checked_wording=check.checked_wording,
            check_language=check.check_language,
            quoted_wording=quoted_wording,
            claim_summary=claim_summary,
            added_at=self._now,
        )
        self.config.citations[citation.citation_id] = citation
        citation_case = self._case_of(revision.story_reference)
        self._log(revision.story_reference, revision.revision_reference,
                  "citation_added",
                  citation_case.reporter_display_name if citation_case else "desk",
                  {"quote_check_reference": quote_check_reference,
                   "revision_number": str(revision.revision_number),
                   "edition": revision.edition})
        return self._citation_view(citation)

    @tool
    def remove_citation(self, citation_id: str, removal_reason_code: str) -> dict:
        """Detaches a citation from a draft, keeping the add/remove trail.

        The row stays readable as a removed citation and the revision's active
        citation count drops, which matters at submission. Only a draft's
        active citation can be removed.

        Args:
            citation_id: Citation key from get_story_revision, e.g. 'cit-0004'.
            removal_reason_code: 'mis_keyed_reference', 'wrong_wording',
                'claim_dropped' or 'source_superseded'.

        Returns:
            The detached citation with removed_at, removal_reason_code and the
            revision's active_citation_count.
        """
        citation = self.config.citations.get(citation_id) \
            if not _blank(citation_id) else None
        if citation is None:
            return _err("citation_not_found", "no citation with that reference",
                        "citation_id")
        if removal_reason_code not in CITATION_REMOVAL_REASON_CODES:
            return _err("citation_removal_reason_invalid",
                        f"removal_reason_code {removal_reason_code!r} is not one of "
                        f"{CITATION_REMOVAL_REASON_CODES}", "removal_reason_code")
        if citation.removed_at is not None:
            return _err("citation_already_removed",
                        "this citation was already detached", "citation_id")
        revision = self.config.revisions.get(citation.revision_reference)
        if revision is None or revision.status != "draft":
            return _err("citation_revision_immutable",
                        "citations can only be removed from a draft revision",
                        "citation_id")
        candidate = citation.model_copy(deep=True)
        candidate.removed_at = self._now
        candidate.removal_reason_code = removal_reason_code
        self.config.citations[candidate.citation_id] = candidate
        removal_case = self._case_of(revision.story_reference)
        self._log(revision.story_reference, revision.revision_reference,
                  "citation_removed",
                  removal_case.reporter_display_name if removal_case else "desk",
                  {"quote_check_reference": candidate.quote_check_reference,
                   "removal_reason_code": removal_reason_code,
                   "revision_number": str(revision.revision_number),
                   "edition": revision.edition})
        return {
            "citation_id": candidate.citation_id,
            "revision_reference": candidate.revision_reference,
            "quote_check_reference": candidate.quote_check_reference,
            "removed_at": candidate.removed_at,
            "removal_reason_code": candidate.removal_reason_code,
            "active_citation_count": len(
                self._active_citations(candidate.revision_reference)),
        }

    # -- verification questions ---------------------------------------------

    @tool
    def record_verification_question(
        self,
        story_reference: str,
        question_text: str,
        raised_on_revision_number: Optional[int] = None,
        raised_by: Optional[str] = None,
    ) -> dict:
        """Records an unresolved verification question on a case or revision.

        A question is never a citation and never grants citable standing; it is
        frozen into the submitted snapshot if still open at submission. Refused
        on a withdrawn case.

        Args:
            story_reference: Case key, e.g. 'story-0001'.
            question_text: The open question, e.g. 'Does 1,200 count households
                or service lines?'.
            raised_on_revision_number: Revision number the question concerns;
                omit for a case-level question.
            raised_by: Display name of the raiser; defaults to the case reporter.

        Returns:
            The question with question_reference, status 'open', raised_at,
            raised_by and the case's open_question_count.
        """
        case = self._case_of(story_reference) if not _blank(story_reference) else None
        if case is None:
            return _err("story_not_found", "no story case with that reference",
                        "story_reference")
        if case.status != "open":
            return _err("story_withdrawn",
                        "the assignment was withdrawn; no new questions are accepted",
                        "story_reference")
        if _blank(question_text):
            return _err("question_text_required",
                        "question_text must not be empty", "question_text")
        if raised_on_revision_number is not None:
            if isinstance(raised_on_revision_number, bool) or not isinstance(
                    raised_on_revision_number, int):
                return _err("question_revision_number_invalid",
                            "raised_on_revision_number must be an integer revision "
                            "number", "raised_on_revision_number")
            if not any(r.story_reference == case.story_reference
                       and r.revision_number == raised_on_revision_number
                       for r in self.config.revisions.values()):
                return _err("question_revision_number_unknown",
                            "no revision with that number exists in this case",
                            "raised_on_revision_number")
        if raised_by is not None and _blank(raised_by):
            return _err("question_raiser_required",
                        "raised_by must not be blank when supplied", "raised_by")
        question = VerificationQuestion(
            question_reference=self._next_question(),
            story_reference=case.story_reference,
            raised_on_revision_number=raised_on_revision_number,
            question_text=question_text,
            status="open",
            raised_at=self._now,
            raised_by=raised_by if raised_by is not None else case.reporter_display_name,
        )
        self.config.questions[question.question_reference] = question
        self._log(case.story_reference, None, "question_raised", question.raised_by,
                  {"question_reference": question.question_reference,
                   "revision_number": (str(raised_on_revision_number)
                                       if raised_on_revision_number is not None
                                       else None)})
        return {
            "question_reference": question.question_reference,
            "story_reference": question.story_reference,
            "raised_on_revision_number": question.raised_on_revision_number,
            "question_text": question.question_text,
            "status": question.status,
            "raised_at": question.raised_at,
            "raised_by": question.raised_by,
            "resolution_note": None,
            "resolution_kind": None,
            "resolved_at": None,
            "open_question_count": len([
                q for q in self._questions_for(case.story_reference)
                if q.status == "open"]),
        }

    @tool
    def resolve_verification_question(self, question_reference: str,
                                      resolution_kind: str,
                                      resolution_note: str) -> dict:
        """Closes an open verification question with its resolution.

        An internal_answer note is context only: it creates no citation and
        grants no citable standing, so a revision still attributing the claim
        needs its own quote check. Resolution still works after the case is
        withdrawn.

        Args:
            question_reference: Question key from record_verification_question,
                e.g. 'q-0001'.
            resolution_kind: 'internal_answer', 'quote_check' or
                'editor_instruction'.
            resolution_note: How the question was answered.

        Returns:
            The resolved question with resolution_kind, resolution_note,
            resolved_at, creates_citation false and the case's
            open_question_count.
        """
        question = self.config.questions.get(question_reference) \
            if not _blank(question_reference) else None
        if question is None:
            return _err("question_not_found", "no question with that reference",
                        "question_reference")
        if resolution_kind not in RESOLUTION_KINDS:
            return _err("resolution_kind_invalid",
                        f"resolution_kind {resolution_kind!r} is not one of "
                        f"{RESOLUTION_KINDS}", "resolution_kind")
        if _blank(resolution_note):
            return _err("resolution_note_required",
                        "resolution_note must not be empty", "resolution_note")
        if question.status != "open":
            return _err("question_not_open",
                        f"the question is already {question.status}",
                        "question_reference")
        candidate = question.model_copy(deep=True)
        candidate.status = "resolved"
        candidate.resolution_kind = resolution_kind
        candidate.resolution_note = resolution_note
        candidate.resolved_at = self._now
        self.config.questions[candidate.question_reference] = candidate
        self._log(candidate.story_reference, None, "question_resolved", "desk",
                  {"question_reference": candidate.question_reference,
                   "resolution_kind": resolution_kind})
        return {
            "question_reference": candidate.question_reference,
            "story_reference": candidate.story_reference,
            "raised_on_revision_number": candidate.raised_on_revision_number,
            "status": candidate.status,
            "resolution_kind": candidate.resolution_kind,
            "resolution_note": candidate.resolution_note,
            "resolved_at": candidate.resolved_at,
            "creates_citation": False,
            "open_question_count": len([
                q for q in self._questions_for(candidate.story_reference)
                if q.status == "open"]),
        }

    # -- submission and decision --------------------------------------------

    @tool
    def submit_revision_for_review(self, revision_reference: str) -> dict:
        """Submits a draft to the editor, freezing exactly what was submitted.

        Every active citation must be citable right now, and an es revision must
        also cite every currently citable check cited by the en revision it
        derives from. Open verification questions do not block submission; they
        are frozen into the snapshot for the reviewer. A filing after the
        effective deadline still succeeds and is flagged late.

        Args:
            revision_reference: Draft revision key, e.g. 'rev-0002'.

        Returns:
            The submitted revision with submitted_at, late_submission,
            effective_filing_due_at, citation_standings, open_questions and the
            frozen submitted_snapshot.
        """
        revision = self.config.revisions.get(revision_reference) \
            if not _blank(revision_reference) else None
        if revision is None:
            return _err("revision_not_found", "no revision with that reference",
                        "revision_reference")
        if revision.status != "draft":
            return _err("revision_not_draft",
                        "only a draft can be submitted; this revision is "
                        f"{revision.status} and rework means drafting the next number",
                        "revision_reference")
        case = self._case_of(revision.story_reference)
        if case is None:
            return _err("story_not_found", "the owning story case is missing",
                        "revision_reference")
        if case.status != "open":
            return _err("story_withdrawn",
                        "the assignment was withdrawn; this draft can no longer be "
                        "submitted", "story_reference")
        if _blank(revision.headline):
            return _err("revision_headline_required",
                        "headline must not be empty to submit", "headline")
        if _blank(revision.body):
            return _err("revision_body_required",
                        "body must not be empty to submit", "body")
        if _blank(revision.byline):
            return _err("revision_byline_required",
                        "byline must not be empty to submit", "byline")
        active = sorted(self._active_citations(revision.revision_reference),
                        key=lambda c: c.citation_id)
        if not active:
            return _err("citation_required",
                        "a revision needs at least one active quote-check citation "
                        "before it can be submitted", "revision_reference")
        standings: Dict[str, str] = {}
        for citation in active:
            standing = self._standing_of(citation.quote_check_reference)
            standings[citation.quote_check_reference] = standing
            if standing != "citable":
                return _err(
                    "citation_not_citable",
                    f"quote check {citation.quote_check_reference} is {standing}; only a "
                    "citable check can be submitted", "quote_check_reference")
        if revision.edition == "es":
            source_ref = revision.derived_from_revision_reference
            source = self.config.revisions.get(source_ref) if source_ref else None
            if source is None or source.edition != "en" \
                    or source.story_reference != case.story_reference:
                return _err("translation_source_invalid",
                            "an es revision must name the en revision of the same case "
                            "it translates", "derived_from_revision_reference")
            cited_here = {c.quote_check_reference for c in active}
            missing = sorted({
                c.quote_check_reference
                for c in self._active_citations(source.revision_reference)
                if self._standing_of(c.quote_check_reference) == "citable"
                and c.quote_check_reference not in cited_here
            })
            if missing:
                return _err(
                    "translation_citation_missing",
                    "the Spanish revision must cite every currently citable check of "
                    f"the en revision it translates; missing {missing}",
                    "quote_check_reference")
        effective_due = self._effective_filing_due(case)
        now = self._now
        open_questions = [
            q.question_text for q in self._questions_for(case.story_reference)
            if q.status == "open"
        ]
        snapshot = SubmittedSnapshot(
            headline=revision.headline,
            body=revision.body,
            byline=revision.byline,
            edition=revision.edition,
            citation_references=[c.quote_check_reference for c in active],
            citation_standings=standings,
            open_questions=open_questions,
            effective_filing_due_at=effective_due,
        )
        candidate = revision.model_copy(deep=True)
        candidate.status = "submitted"
        candidate.submitted_at = now
        candidate.updated_at = now
        candidate.late_submission = _parse_instant(now) > _parse_instant(effective_due)
        candidate.submitted_snapshot = snapshot
        self.config.revisions[candidate.revision_reference] = candidate
        self._log(candidate.story_reference, candidate.revision_reference,
                  "revision_submitted", case.reporter_display_name,
                  {"revision_number": str(candidate.revision_number),
                   "edition": candidate.edition,
                   "late_submission": str(candidate.late_submission).lower()})
        return {
            "revision_reference": candidate.revision_reference,
            "story_reference": candidate.story_reference,
            "revision_number": candidate.revision_number,
            "edition": candidate.edition,
            "status": candidate.status,
            "submitted_at": candidate.submitted_at,
            "late_submission": candidate.late_submission,
            "effective_filing_due_at": effective_due,
            "citation_count": len(active),
            "citation_standings": standings,
            "open_questions": open_questions,
            "submitted_snapshot": snapshot.model_dump(),
        }

    @tool
    def record_editor_decision(
        self,
        revision_reference: str,
        decision: str,
        decided_by: str,
        decision_reason_code: Optional[str] = None,
        decision_note: Optional[str] = None,
    ) -> dict:
        """Mirrors CopyDesk's reasoned decision on a submitted revision.

        A return needs a reason code and a note and leaves the revision
        read-only, so rework is the next numbered revision. An approval applies
        only to this revision's edition and is final. A further decision on a
        revision whose latest decision was a return corrects it; the earlier
        entry stays in decision_history.

        Args:
            revision_reference: Submitted revision key, e.g. 'rev-0002'.
            decision: 'returned' or 'approved'.
            decided_by: Editor display name, e.g. 'Owen Pratt'.
            decision_reason_code: Required for a return: 'citations_stale',
                'attribution_unsupported', 'wording_imprecise',
                'translation_mismatch', 'missing_attribution', 'legal_review' or
                'other'.
            decision_note: The editor's reasoned note; required for a return.

        Returns:
            The decision mirror with status, decision, reason code, note,
            decided_at, decided_by and the full decision_history.
        """
        revision = self.config.revisions.get(revision_reference) \
            if not _blank(revision_reference) else None
        if revision is None:
            return _err("revision_not_found", "no revision with that reference",
                        "revision_reference")
        if decision not in REVIEW_DECISIONS:
            return _err("decision_invalid",
                        f"decision {decision!r} is not one of {REVIEW_DECISIONS}",
                        "decision")
        if _blank(decided_by):
            return _err("decided_by_required",
                        "decided_by must name the deciding editor", "decided_by")
        if revision.status == "approved":
            return _err("decision_final",
                        "this revision is already approved; approval is final",
                        "revision_reference")
        if revision.status != "submitted" and revision.status != "returned":
            return _err("revision_not_submitted",
                        f"a decision needs a submitted revision; this one is "
                        f"{revision.status}", "revision_reference")
        if decision == "returned":
            if decision_reason_code is None or (
                    decision_reason_code not in RETURN_REASON_CODES):
                return _err("decision_reason_required",
                            "a return requires decision_reason_code, one of "
                            f"{RETURN_REASON_CODES}", "decision_reason_code")
            if _blank(decision_note):
                return _err("decision_note_required",
                            "a return requires a reasoned decision_note",
                            "decision_note")
        else:
            if decision_reason_code is not None:
                return _err("decision_reason_not_allowed",
                            "an approval takes no decision_reason_code",
                            "decision_reason_code")
        now = self._now
        record = DecisionRecord(
            decision=decision,
            decision_reason_code=decision_reason_code if decision == "returned" else None,
            decision_note=decision_note,
            decided_at=now,
            decided_by=decided_by,
        )
        candidate = revision.model_copy(deep=True)
        candidate.decision_history = list(revision.decision_history) + [record]
        candidate.status = decision
        candidate.decision = decision
        candidate.decision_reason_code = record.decision_reason_code
        candidate.decision_note = decision_note
        candidate.decided_at = now
        candidate.decided_by = decided_by
        self.config.revisions[candidate.revision_reference] = candidate
        self._log(candidate.story_reference, candidate.revision_reference,
                  "decision_recorded", decided_by,
                  {"decision": decision,
                   "decision_reason_code": record.decision_reason_code,
                   "revision_number": str(candidate.revision_number),
                   "edition": candidate.edition})
        return {
            "revision_reference": candidate.revision_reference,
            "story_reference": candidate.story_reference,
            "revision_number": candidate.revision_number,
            "edition": candidate.edition,
            "status": candidate.status,
            "decision": candidate.decision,
            "decision_reason_code": candidate.decision_reason_code,
            "decision_note": candidate.decision_note,
            "decided_at": candidate.decided_at,
            "decided_by": candidate.decided_by,
            "decision_history": [d.model_dump() for d in candidate.decision_history],
            "revision_immutable": True,
        }

    @tool
    def list_revision_events(
        self,
        story_reference: Optional[str] = None,
        revision_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
    ) -> dict:
        """Reads the append-only audit trail, oldest first.

        Pure read, so a discarded draft, a superseded decision or a standing
        change stays inspectable after the fact.

        Args:
            story_reference: Scope to one case; omit for all cases.
            revision_reference: Scope to one revision.
            event_type: 'case_opened', 'handoff_amended', 'revision_drafted',
                'revision_updated', 'revision_discarded', 'citation_added',
                'citation_removed', 'standing_recorded', 'question_raised',
                'question_resolved', 'revision_submitted' or
                'decision_recorded'.
            occurred_from: Lower bound on occurred_at, RFC 3339 with offset.
            occurred_to: Upper bound on occurred_at, RFC 3339 with offset.

        Returns:
            {'events': [...], 'count': n}, each event with event_reference,
            event_type, occurred_at, actor and compact details.
        """
        if event_type is not None and event_type not in EVENT_TYPES:
            return _err("event_type_invalid",
                        f"event_type {event_type!r} is not one of {EVENT_TYPES}",
                        "event_type")
        low = None
        high = None
        try:
            if occurred_from is not None:
                low = _parse_instant(occurred_from)
            if occurred_to is not None:
                high = _parse_instant(occurred_to)
        except (ValueError, TypeError):
            return _err("occurred_window_invalid",
                        "occurred_from and occurred_to must be RFC 3339 instants carrying "
                        "an offset", "occurred_from")
        out: List[dict] = []
        for event in self.config.events:
            if story_reference is not None and event.story_reference != story_reference:
                continue
            if revision_reference is not None \
                    and event.revision_reference != revision_reference:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            moment = _parse_instant(event.occurred_at)
            if low is not None and moment < low:
                continue
            if high is not None and moment > high:
                continue
            out.append({
                "event_reference": event.event_reference,
                "story_reference": event.story_reference,
                "revision_reference": event.revision_reference,
                "event_type": event.event_type,
                "occurred_at": event.occurred_at,
                "actor": event.actor,
                "details": dict(event.details),
            })
        return {"events": out, "count": len(out)}


TOOL_CLASS = StoryDesk
