"""HCIPersonalStatementStudio.

A Google Docs/Drive-based workspace where Kevin drafts, versions, and gets
feedback on his HCI master's Personal Statement. The environment mirrors the
Google Docs API v1 (documents.create/get/batchUpdate with WriteControl and
suggestions), the Google Drive API v3 (revisions.list/get/update and
comments/replies), and adds deterministic readability and compliance analysis.

All state lives in ``MainModel`` inside ``self.config``; every ID is minted
deterministically from counters so identical tool calls reproduce identical
state and outputs.
"""

import json
import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _b62(n: int, width: int = 8) -> str:
    """Deterministic base-62 encoding used to mint stable-looking ids."""
    if n <= 0:
        digits = [0]
    else:
        digits = []
        while n:
            n, r = divmod(n, 62)
            digits.append(r)
    s = "".join(_ALPHABET[d] for d in reversed(digits))
    return s.rjust(width, "0")


class _RequestError(Exception):
    """Internal error carrying a ready-to-return Google-style error body."""

    def __init__(self, error_dict):
        message = error_dict.get("error", {}).get("message", "request error")
        super().__init__(message)
        self.error = error_dict


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------


class Program(BaseModel):
    """Target HCI graduate program carrying prompts, rules, and deadline."""

    program_id: str = Field(..., description="Stable program key: uw_hcde_ms or gt_mshci; fixed at seed and immutable.")
    institution: str = Field(..., description="University name, e.g. 'University of Washington'.")
    program_name: str = Field(..., description="Full program name.")
    statement_type: str = Field(default="personal_statement", description="Statement type for the program.")
    application_deadline: str = Field(..., description="Absolute deadline as YYYY-MM-DD.")
    document_rule: str = Field(..., description="Verbatim formatting/answer rule enforced by compliance.")
    statement_notes: str = Field(default="", description="Additional program note.")


class ProgramPrompt(BaseModel):
    """One essay prompt within a Program."""

    prompt_id: str = Field(..., description="Stable prompt key: uw_p1, uw_p2, or gt_p1.")
    program_id: str = Field(..., description="Owning Program key.")
    header_text: Optional[str] = Field(default=None, description="Heading that separates this answer ('Prompt 1'/'Prompt 2'); null for GT.")
    instruction: str = Field(..., description="Verbatim prompt text from the program page.")
    max_words: int = Field(..., gt=0, description="Word ceiling enforced by compliance.")


class User(BaseModel):
    """A Google Drive user identity."""

    user_id: str = Field(..., description="Stable user id: kevin_chen, priya_raman, or maya_okafor.")
    display_name: str = Field(..., description="Display name shown on authored resources.")
    role: str = Field(..., description="applicant, advisor, or peer_reviewer.")
    email_address: str = Field(..., description="Email address on author records.")
    me: bool = Field(default=False, description="True only for Kevin Chen; mirrors Drive User.me.")


class Statement(BaseModel):
    """Application-level artifact wrapping the underlying Google Doc."""

    statement_id: str = Field(..., description="UUID primary key.")
    program_id: str = Field(..., description="Target program, fixed at creation.")
    document_id: str = Field(..., description="Backing Google Doc created at create_statement.")
    applicant_name: str = Field(..., description="Name that must appear in the page header for UW compliance.")
    applicant_email: str = Field(..., description="Applicant email.")
    status: str = Field(default="drafting", description="Lifecycle: drafting, in_review, ready, submitted.")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp set by submit_statement; null until then.")
    created_at: str = Field(..., description="Creation timestamp.")
    updated_at: str = Field(..., description="Timestamp bumped on any mutation.")


class FontSize(BaseModel):
    """Font size dimension used by the Docs TextStyle."""

    magnitude: float = Field(default=11.0, ge=0, description="Font size magnitude.")
    unit: str = Field(default="PT", description="Font size unit (PT).")


class TextStyle(BaseModel):
    """Docs TextStyle properties."""

    bold: Optional[bool] = Field(default=None, description="Whether the text is bold.")
    italic: Optional[bool] = Field(default=None, description="Whether the text is italic.")
    underline: Optional[bool] = Field(default=None, description="Whether the text is underlined.")
    fontSize: Optional[FontSize] = Field(default=None, description="Font size with magnitude and unit.")


class PageBreak(BaseModel):
    """Marker element for a page break (Docs PageBreak)."""


class TextRun(BaseModel):
    """Docs TextRun: paragraph text including the trailing newline for paragraph ends."""

    content: str = Field(default="", description="Text of the run; the final run of a paragraph includes the trailing newline.")
    textStyle: TextStyle = Field(default_factory=TextStyle, description="Text style properties.")


class ParagraphElement(BaseModel):
    """Docs ParagraphElement (text runs and page breaks)."""

    startIndex: int = Field(default=0, ge=0, description="Zero-based start index of the element.")
    endIndex: int = Field(default=0, ge=0, description="Zero-based exclusive end index.")
    textRun: Optional[TextRun] = Field(default=None, description="Text run element.")
    pageBreak: Optional[PageBreak] = Field(default=None, description="Present for page break elements.")


class ParagraphStyle(BaseModel):
    """Docs ParagraphStyle subset."""

    namedStyleType: str = Field(default="NORMAL_TEXT", description="NORMAL_TEXT or HEADING_1.")


class Paragraph(BaseModel):
    """Docs Paragraph."""

    elements: List[ParagraphElement] = Field(default_factory=list, description="ParagraphElement list in order.")
    paragraphStyle: ParagraphStyle = Field(default_factory=ParagraphStyle, description="Paragraph style properties.")
    bullet: Optional[Dict[str, str]] = Field(default=None, description="Bullet properties for list items; null otherwise.")


class StructuralElement(BaseModel):
    """Docs StructuralElement."""

    startIndex: int = Field(default=0, ge=0, description="Zero-based start index in document text.")
    endIndex: int = Field(default=0, ge=0, description="Zero-based exclusive end index.")
    paragraph: Optional[Paragraph] = Field(default=None, description="Present for paragraph elements.")


class Body(BaseModel):
    """Docs Body: the ordered StructuralElement list."""

    content: List[StructuralElement] = Field(default_factory=list, description="Ordered list of StructuralElements.")


class Header(BaseModel):
    """Docs Header content (same StructuralElement list shape as Body)."""

    content: List[StructuralElement] = Field(default_factory=list, description="Ordered list of StructuralElements in the header.")


class DocumentStyle(BaseModel):
    """Docs DocumentStyle subset."""

    default_header_id: Optional[str] = Field(default=None, description="Id of the default page header.")


class CommentReply(BaseModel):
    """Drive v3 Reply resource."""

    reply_id: str = Field(..., description="Reply id.")
    comment_id: str = Field(..., description="Parent comment id.")
    kind: str = Field(default="drive#reply", description="Fixed value drive#reply.")
    content: Optional[str] = Field(default=None, description="Plain text reply content; may be null.")
    html_content: Optional[str] = Field(default=None, description="HTML-rendered reply content.")
    action: str = Field(default="none", description="none, resolve, or reopen.")
    author: User = Field(..., description="Drive User author.")
    created_time: str = Field(..., description="RFC 3339 creation timestamp.")
    modified_time: str = Field(..., description="RFC 3339 last modified timestamp.")
    deleted: bool = Field(default=False, description="Whether the reply has been deleted.")


class Comment(BaseModel):
    """Drive v3 Comment resource."""

    comment_id: str = Field(..., description="Drive comment id.")
    file_id: str = Field(..., description="Document commented on.")
    kind: str = Field(default="drive#comment", description="Fixed value drive#comment.")
    content: Optional[str] = Field(default=None, description="Plain text content; absent on deleted comments.")
    html_content: Optional[str] = Field(default=None, description="HTML-rendered content; absent on deleted comments.")
    anchor: Optional[str] = Field(default=None, description="JSON anchor string for anchored comments; null for unanchored.")
    quoted_file_content: Optional[Dict[str, str]] = Field(default=None, description="Optional {mimeType, value} snippet the comment refers to.")
    resolved: bool = Field(default=False, description="Whether a reply with action resolve has resolved the comment.")
    author: User = Field(..., description="Drive User author.")
    created_time: str = Field(..., description="RFC 3339 creation timestamp.")
    modified_time: str = Field(..., description="RFC 3339 last modified by the comment or any reply.")
    deleted: bool = Field(default=False, description="True after delete_comment.")
    replies: List[CommentReply] = Field(default_factory=list, description="Replies in chronological order.")
    assignee_email_address: Optional[str] = Field(default=None, description="Assigned user email or null.")
    comment_order: int = Field(default=0, ge=0, description="Internal deterministic ordering counter.")


class SuggestionThread(BaseModel):
    """Docs SuggestionThread."""

    suggestion_id: str = Field(..., description="Docs suggestion id used by accept/reject.")
    document_id: str = Field(..., description="Owning document.")
    quoted_text: str = Field(default="", description="Original text the suggestion replaces; empty for insertions.")
    suggested_text: str = Field(default="", description="Replacement or inserted text proposed by the suggestion.")
    status: str = Field(default="OPEN", description="OPEN, ACCEPTED, or REJECTED.")
    created_time: str = Field(..., description="Creation timestamp.")
    modified_time: str = Field(..., description="Last modified timestamp.")
    last_modifying_user: User = Field(..., description="Author of the suggestion.")
    insert_index: int = Field(default=0, ge=0, description="Body index where the suggestion inserts text.")


class Document(BaseModel):
    """Google Docs API Document resource."""

    document_id: str = Field(..., description="Docs documentId.")
    title: str = Field(..., description="Document title set at creation; later edits do not retitle it.")
    revision_id: str = Field(..., description="Opaque Docs revisionId; changes on every successful EDIT-mode write.")
    body: Body = Field(default_factory=Body, description="Docs Body; body.content is the ordered StructuralElement list.")
    headers: Dict[str, Header] = Field(default_factory=dict, description="Map of header id to header content.")
    comments: List[Comment] = Field(default_factory=list, description="Drive comments on the document.")
    suggestions: List[SuggestionThread] = Field(default_factory=list, description="Docs suggestion threads.")
    suggestions_view_mode: str = Field(default="SUGGESTIONS_INLINE", description="SuggestionsViewMode of the document.")
    document_style: DocumentStyle = Field(default_factory=DocumentStyle, description="Document style, including the default header id.")


class Revision(BaseModel):
    """Drive v3 Revision resource plus an environment content snapshot."""

    revision_id: str = Field(..., description="Drive revision id; opaque and different from the Docs revisionId.")
    file_id: str = Field(..., description="Document being versioned.")
    kind: str = Field(default="drive#revision", description="Fixed value drive#revision.")
    mime_type: str = Field(default="application/vnd.google-apps.document", description="MIME type of the revision.")
    modified_time: str = Field(..., description="RFC 3339 last modified time.")
    last_modifying_user: Optional[User] = Field(default=None, description="User who last modified the revision; null for non-logged-in changes.")
    keep_forever: bool = Field(default=False, description="Whether the revision is pinned; at most 200 per file.")
    size: str = Field(default="0", description="Content size in bytes, as a string.")
    content_snapshot: str = Field(default="", description="Full document text at this revision.")
    published: bool = Field(default=False, description="Revision publish flag.")
    revision_order: int = Field(default=0, ge=0, description="Internal deterministic ordering counter.")


class SourceDocument(BaseModel):
    """Read-only reference document (MUSE study report / Kyoto field notes)."""

    source_document_id: str = Field(..., description="Stable id: muse_study_report or kyoto_field_notes.")
    title: str = Field(..., description="Full title.")
    kind: str = Field(..., description="study_report or field_notes.")
    author: str = Field(..., description="Author name.")
    description: str = Field(..., description="One-line summary.")
    created_date: str = Field(..., description="Date or date range of the material.")
    is_read_only: bool = Field(default=True, description="Always true; source documents are immutable and only quotable.")


class SourceSection(BaseModel):
    """One quotable section/entry within a SourceDocument."""

    section_id: str = Field(..., description="Stable quotable section id.")
    source_document_id: str = Field(..., description="Owning SourceDocument id.")
    order: int = Field(..., ge=0, description="Display order within the source document.")
    heading: str = Field(..., description="Section heading or date.")
    body: str = Field(..., description="Quotable paragraph text.")
    word_count: int = Field(..., ge=0, description="Number of words in body.")
    keywords: List[str] = Field(default_factory=list, description="Search terms used by search_source.")


class SourceQuote(BaseModel):
    """Evidence trail that a source passage was inserted into a statement."""

    quote_id: str = Field(..., description="UUID primary key.")
    statement_id: str = Field(..., description="Statement that received the quote.")
    section_id: str = Field(..., description="SourceSection quoted.")
    text: str = Field(..., description="Passage inserted, verbatim from the section body.")
    start_index: int = Field(..., ge=0, description="Document body index where the quote was inserted.")
    quoted_at: str = Field(..., description="ISO 8601 timestamp of insert_source_quote.")


class Counters(BaseModel):
    """Deterministic id counters for every resource kind."""

    document_seq: int = Field(default=0, ge=0, description="Document id counter.")
    docs_revision_seq: int = Field(default=0, ge=0, description="Docs revision id counter.")
    drive_revision_seq: int = Field(default=0, ge=0, description="Drive revision id counter.")
    comment_seq: int = Field(default=0, ge=0, description="Comment id counter.")
    reply_seq: int = Field(default=0, ge=0, description="Reply id counter.")
    suggestion_seq: int = Field(default=0, ge=0, description="Suggestion id counter.")
    quote_seq: int = Field(default=0, ge=0, description="Quote id counter.")
    statement_seq: int = Field(default=0, ge=0, description="Statement id counter.")
    header_seq: int = Field(default=0, ge=0, description="Header id counter.")


class MainModel(BaseModel):
    """Top-level scenario model holding the complete environment state."""

    current_time: str = Field(default="2026-11-01T18:00:00.000Z", description="Environment clock; advances only through tool mutations.")
    counters: Counters = Field(default_factory=Counters, description="Deterministic id counters.")
    programs: Dict[str, Program] = Field(default_factory=dict, description="Seeded target programs keyed by program_id.")
    prompts: Dict[str, ProgramPrompt] = Field(default_factory=dict, description="Seeded program prompts keyed by prompt_id.")
    users: Dict[str, User] = Field(default_factory=dict, description="Seeded users keyed by user_id.")
    statements: Dict[str, Statement] = Field(default_factory=dict, description="Statements keyed by statement_id.")
    documents: Dict[str, Document] = Field(default_factory=dict, description="Google Docs resources keyed by document_id.")
    revisions: List[Revision] = Field(default_factory=list, description="Drive revision history for all documents.")
    source_documents: Dict[str, SourceDocument] = Field(default_factory=dict, description="Read-only source documents keyed by id.")
    source_sections: Dict[str, SourceSection] = Field(default_factory=dict, description="Quotable source sections keyed by section_id.")
    source_quotes: List[SourceQuote] = Field(default_factory=list, description="Evidence trail of inserted source quotes.")


# ---------------------------------------------------------------------------
# Reference data seeds
# ---------------------------------------------------------------------------


def _seed_programs() -> Dict[str, Program]:
    return {
        "uw_hcde_ms": Program(
            program_id="uw_hcde_ms",
            institution="University of Washington",
            program_name="MS in Human Centered Design & Engineering",
            statement_type="personal_statement",
            application_deadline="2027-01-13",
            document_rule=(
                "answer BOTH prompts in ONE document; separate answers with 'Prompt 1' and 'Prompt 2' HEADERS; "
                "name and page number at the top of each page"
            ),
            statement_notes="Due to the number of applications, we will not be able to look at portfolios.",
        ),
        "gt_mshci": Program(
            program_id="gt_mshci",
            institution="Georgia Institute of Technology",
            program_name="MS in Human-Computer Interaction",
            statement_type="personal_statement",
            application_deadline="2027-02-01",
            document_rule="concise, well-written document about your academic and research background",
            statement_notes="Personal Statement (1000-word limit)",
        ),
    }


def _seed_prompts() -> Dict[str, ProgramPrompt]:
    return {
        "uw_p1": ProgramPrompt(
            prompt_id="uw_p1",
            program_id="uw_hcde_ms",
            header_text="Prompt 1",
            instruction=(
                "Describe an experience on your resume/CV and how it connects with critical issues in the "
                "area of Human Centered Design and Engineering. (600 words maximum)"
            ),
            max_words=600,
        ),
        "uw_p2": ProgramPrompt(
            prompt_id="uw_p2",
            program_id="uw_hcde_ms",
            header_text="Prompt 2",
            instruction=(
                "What are your aspirations in the area of Human Centered Design and Engineering? "
                "(600 words maximum)"
            ),
            max_words=600,
        ),
        "gt_p1": ProgramPrompt(
            prompt_id="gt_p1",
            program_id="gt_mshci",
            header_text=None,
            instruction=(
                "Personal Statement (1000-word limit). Your statement of purpose should be a concise, "
                "well-written document about your academic and research background, as well as your "
                "motivation for pursuing the MS-HCI program."
            ),
            max_words=1000,
        ),
    }


def _seed_users() -> Dict[str, User]:
    return {
        "kevin_chen": User(
            user_id="kevin_chen",
            display_name="Kevin Chen",
            role="applicant",
            email_address="kevin.chen@student.example.edu",
            me=True,
        ),
        "priya_raman": User(
            user_id="priya_raman",
            display_name="Dr. Priya Raman",
            role="advisor",
            email_address="p.raman@example.edu",
            me=False,
        ),
        "maya_okafor": User(
            user_id="maya_okafor",
            display_name="Maya Okafor",
            role="peer_reviewer",
            email_address="maya.okafor@example.edu",
            me=False,
        ),
    }


def _seed_source_documents() -> Dict[str, SourceDocument]:
    return {
        "muse_study_report": SourceDocument(
            source_document_id="muse_study_report",
            title="MUSE: Museum Guide Usability Study — Final Report",
            kind="study_report",
            author="Kevin Chen",
            description="Voice-only museum guide usability study with older adults.",
            created_date="2026-08-30",
            is_read_only=True,
        ),
        "kyoto_field_notes": SourceDocument(
            source_document_id="kyoto_field_notes",
            title="Kyoto Field Notes",
            kind="field_notes",
            author="Kevin Chen",
            description="Field notes from a week in Kyoto on usable cross-cultural systems.",
            created_date="2026-06-08..14",
            is_read_only=True,
        ),
    }


_MUSE_SECTIONS = [
    {
        "section_id": "muse-intro",
        "source_document_id": "muse_study_report",
        "order": 1,
        "heading": "1. Background and Motivation",
        "body": (
            'This study evaluated a voice-only museum guide skill ("Rosa") on an Echo Show 8 with adults '
            "aged 50–89 at a community senior center, motivated by the observation that audio guides exclude "
            "visitors with low vision or limited dexterity."
        ),
        "keywords": ["older adults", "voice", "accessibility"],
    },
    {
        "section_id": "muse-method",
        "source_document_id": "muse_study_report",
        "order": 2,
        "heading": "2. Method",
        "body": (
            "Twelve participants completed a scripted eight-item tour task in a quiet room. Each session was "
            "recorded and coded for recognition errors, recovery actions, and completion time."
        ),
        "keywords": ["usability test", "method"],
    },
    {
        "section_id": "muse-participants",
        "source_document_id": "muse_study_report",
        "order": 3,
        "heading": "3. Participants",
        "body": (
            "Participants were recruited from the David M. Barksdale Active Older Adult Center; ages 50–89 "
            "(median 72); four self-identified as hard of hearing; two used low-vision settings."
        ),
        "keywords": ["older adults", "participants"],
    },
    {
        "section_id": "muse-findings-1",
        "source_document_id": "muse_study_report",
        "order": 4,
        "heading": "4. Findings — Misrecognition",
        "body": (
            'The most common failure was a documented confusable pair: participants said "exhibit" and the '
            'system heard "exit," triggering the wrong intent. Recovering required, on average, 1.8 reprompt '
            "cycles."
        ),
        "keywords": ["mishear", "voice recognition"],
    },
    {
        "section_id": "muse-findings-2",
        "source_document_id": "muse_study_report",
        "order": 5,
        "heading": "4. Findings — Captioning",
        "body": (
            'With Alexa Captions enabled, task success rose from 67% to 92%; participants who were hard of '
            'hearing reported that captions "let me follow without asking for repeats."'
        ),
        "keywords": ["captioning", "hearing"],
    },
    {
        "section_id": "muse-findings-3",
        "source_document_id": "muse_study_report",
        "order": 6,
        "heading": "4. Findings — Adaptive Listening",
        "body": (
            "Extending the response window by six seconds reduced no-input timeouts by half, and participants "
            "over 75 spoke at a slower pace than the default window assumed."
        ),
        "keywords": ["adaptive listening", "pacing"],
    },
    {
        "section_id": "muse-recommendations",
        "source_document_id": "muse_study_report",
        "order": 7,
        "heading": "5. Recommendations",
        "body": (
            'Design for the confusable pairs up front: use a controlled "gallery" vocabulary, expose captions '
            "by default, and make the listening window adaptive rather than fixed."
        ),
        "keywords": ["recommendations", "design"],
    },
]

_KYOTO_SECTIONS = [
    {
        "section_id": "kyoto-2026-06-08",
        "source_document_id": "kyoto_field_notes",
        "order": 1,
        "heading": "June 8 — Arrival & capsule hotel",
        "body": (
            "Checked into Nine Hours Kyoto, a capsule hotel near the station. The self-check-in kiosk had no "
            "English toggle visible until a staff member pressed a small button; two travelers ahead of me "
            "struggled with it."
        ),
        "keywords": ["wayfinding", "kiosk", "translation"],
    },
    {
        "section_id": "kyoto-2026-06-09",
        "source_document_id": "kyoto_field_notes",
        "order": 2,
        "heading": "June 9 — Tea ceremony at Jotokuji Temple",
        "body": (
            "The tea ceremony at Ju-An at Jotokuji Temple was led by a host who used gestures and a printed "
            "card, not speech, to guide us through each step. The silence made the sequence easy to follow."
        ),
        "keywords": ["tea ceremony", "non-verbal"],
    },
    {
        "section_id": "kyoto-2026-06-10",
        "source_document_id": "kyoto_field_notes",
        "order": 3,
        "heading": "June 10 — Kimono tea ceremony at Nishiki",
        "body": (
            "During the kimono tea ceremony near Nishiki Market, the English audio guide on the provided tablet "
            "stopped mid-recording; guests looked to each other for what to do next. A simple caption track "
            "would have filled the gap."
        ),
        "keywords": ["captioning", "audio guide"],
    },
    {
        "section_id": "kyoto-2026-06-11",
        "source_document_id": "kyoto_field_notes",
        "order": 4,
        "heading": "June 11 — Fushimi Inari",
        "body": (
            "At Fushimi Inari, the multilingual sign system used icons plus Japanese, English, and Chinese. "
            "Even without reading the text, the iconography carried the route; the same pattern failed at the "
            "ticket gate, where the IC-card reader gave no feedback until the gate opened."
        ),
        "keywords": ["signage", "feedback"],
    },
    {
        "section_id": "kyoto-2026-06-12",
        "source_document_id": "kyoto_field_notes",
        "order": 5,
        "heading": "June 12 — JR ticket machine",
        "body": (
            "The JR ticket machine required choosing fare first, then route; visitors unfamiliar with the fare "
            "map pressed buttons in the wrong order. One traveler gave up and joined the staff line."
        ),
        "keywords": ["ticket machine", "error recovery"],
    },
    {
        "section_id": "kyoto-2026-06-13",
        "source_document_id": "kyoto_field_notes",
        "order": 6,
        "heading": "June 13 — Arashiyama",
        "body": (
            "In the bamboo grove, crowds moved along a one-way path marked only by painted arrows on the "
            "ground; at the turn where arrows disappeared, people stopped and pulled out phones to check maps."
        ),
        "keywords": ["wayfinding", "navigation"],
    },
    {
        "section_id": "kyoto-2026-06-14",
        "source_document_id": "kyoto_field_notes",
        "order": 7,
        "heading": "June 14 — Reflection",
        "body": (
            "Across the week, the most usable systems were the ones that gave continuous, low-stakes feedback: "
            "the tea ceremony's gestures, the temple's icon signage. The least usable were those that waited "
            "until a terminal error to speak."
        ),
        "keywords": ["reflection", "feedback"],
    },
]


def _seed_source_sections() -> Dict[str, SourceSection]:
    sections = {}
    for entry in _MUSE_SECTIONS + _KYOTO_SECTIONS:
        sections[entry["section_id"]] = SourceSection(
            section_id=entry["section_id"],
            source_document_id=entry["source_document_id"],
            order=entry["order"],
            heading=entry["heading"],
            body=entry["body"],
            word_count=len(entry["body"].split()),
            keywords=list(entry["keywords"]),
        )
    return sections


# ---------------------------------------------------------------------------
# Document content helpers (module-level, deterministic)
# ---------------------------------------------------------------------------


def _flat_runs(container) -> List[TextRun]:
    """Flatten a Body/Header into an ordered list of TextRuns (page breaks -> '\\f')."""
    runs: List[TextRun] = []
    for se in container.content:
        if se.paragraph is not None:
            for el in se.paragraph.elements:
                if el.textRun is not None:
                    runs.append(el.textRun)
                elif el.pageBreak is not None:
                    runs.append(TextRun(content="\f", textStyle=TextStyle()))
    return runs


def _body_flat(container) -> str:
    """Plain text of a Body/Header, including newlines and page-break markers."""
    parts = []
    for se in container.content:
        if se.paragraph is not None:
            for el in se.paragraph.elements:
                if el.textRun is not None:
                    parts.append(el.textRun.content)
                elif el.pageBreak is not None:
                    parts.append("\f")
    return "".join(parts)


def _empty_paragraph() -> Paragraph:
    return Paragraph(elements=[ParagraphElement(textRun=TextRun(content="\n", textStyle=TextStyle()))])


def _close_paragraph(paragraphs: List[Paragraph], elements: List[ParagraphElement]) -> None:
    if not elements:
        elements = [ParagraphElement(textRun=TextRun(content="\n", textStyle=TextStyle()))]
    else:
        last = elements[-1]
        if last.textRun is not None:
            if not last.textRun.content.endswith("\n"):
                last.textRun.content += "\n"
        else:
            elements.append(ParagraphElement(textRun=TextRun(content="\n", textStyle=TextStyle())))
    paragraphs.append(Paragraph(elements=elements))


def _ensure_trailing_newline(paragraphs: List[Paragraph]) -> None:
    if not paragraphs:
        paragraphs.append(_empty_paragraph())
        return
    last = paragraphs[-1]
    if not last.elements:
        last.elements.append(ParagraphElement(textRun=TextRun(content="\n", textStyle=TextStyle())))
        return
    last_el = last.elements[-1]
    if last_el.textRun is not None:
        if not last_el.textRun.content.endswith("\n"):
            last_el.textRun.content += "\n"
    else:
        last.elements.append(ParagraphElement(textRun=TextRun(content="\n", textStyle=TextStyle())))


def _rebuild_paragraphs(runs: List[TextRun]) -> List[Paragraph]:
    """Rebuild paragraph structure from flat runs, splitting on newlines."""
    paragraphs: List[Paragraph] = []
    current: List[ParagraphElement] = []
    for run in runs:
        text = run.content
        while "\n" in text:
            idx = text.index("\n")
            before = text[:idx]
            if before == "\f":
                current.append(ParagraphElement(pageBreak=PageBreak()))
            elif before:
                current.append(ParagraphElement(textRun=TextRun(content=before, textStyle=run.textStyle)))
            _close_paragraph(paragraphs, current)
            current = []
            text = text[idx + 1:]
        if text == "\f":
            current.append(ParagraphElement(pageBreak=PageBreak()))
        elif text:
            current.append(ParagraphElement(textRun=TextRun(content=text, textStyle=run.textStyle)))
    if current:
        _close_paragraph(paragraphs, current)
    if not paragraphs:
        paragraphs = [_empty_paragraph()]
    _ensure_trailing_newline(paragraphs)
    return paragraphs


def _rebuild_indices(container) -> None:
    """Recompute startIndex/endIndex on every structural and paragraph element."""
    idx = 0
    for se in container.content:
        se.startIndex = idx
        if se.paragraph is not None:
            for el in se.paragraph.elements:
                el.startIndex = idx
                if el.textRun is not None:
                    idx += len(el.textRun.content)
                elif el.pageBreak is not None:
                    idx += 1
                el.endIndex = idx
        else:
            idx += 1
        se.endIndex = idx


def _set_flat_runs(container, runs: List[TextRun]) -> None:
    container.content = [StructuralElement(paragraph=p) for p in _rebuild_paragraphs(runs)]
    _rebuild_indices(container)


def _insert_text(container, index: int, text: str, text_style: Optional[TextStyle] = None) -> None:
    """Insert ``text`` at flat-text ``index``, preserving surrounding run styles."""
    if not text:
        return
    runs = _flat_runs(container)
    if not runs:
        runs = [TextRun(content="\n", textStyle=TextStyle())]
    total = sum(len(r.content) for r in runs)
    if index < 0 or index > total:
        raise ValueError(f"Insertion index {index} is out of range (document length {total}).")
    style = text_style if text_style is not None else TextStyle()
    new_runs: List[TextRun] = []
    cur = 0
    inserted = False
    for run in runs:
        n = len(run.content)
        if not inserted and index <= cur + n:
            lo = index - cur
            if lo > 0:
                new_runs.append(TextRun(content=run.content[:lo], textStyle=run.textStyle))
            new_runs.append(TextRun(content=text, textStyle=style))
            if lo < n:
                new_runs.append(TextRun(content=run.content[lo:], textStyle=run.textStyle))
            inserted = True
        else:
            new_runs.append(run)
        cur += n
    if not inserted:
        new_runs.append(TextRun(content=text, textStyle=style))
    _set_flat_runs(container, new_runs)


def _delete_range(container, start: int, end: int) -> None:
    """Delete flat-text characters in [start, end)."""
    if start < 0 or end < start:
        raise ValueError("Invalid delete range.")
    runs = _flat_runs(container)
    total = sum(len(r.content) for r in runs)
    if end > total:
        raise ValueError("Delete range exceeds document length.")
    if start == end:
        return
    new_runs: List[TextRun] = []
    cur = 0
    for run in runs:
        n = len(run.content)
        rstart, rend = cur, cur + n
        if rend <= start or rstart >= end:
            new_runs.append(run)
        else:
            if rstart < start:
                new_runs.append(TextRun(content=run.content[: start - rstart], textStyle=run.textStyle))
            if rend > end:
                new_runs.append(TextRun(content=run.content[end - rstart:], textStyle=run.textStyle))
        cur += n
    _set_flat_runs(container, new_runs)


def _replace_ci(text: str, find: str, replace: str) -> str:
    lower = text.lower()
    lfind = find.lower()
    result = []
    i = 0
    while True:
        j = lower.find(lfind, i)
        if j == -1:
            result.append(text[i:])
            break
        result.append(text[i:j])
        result.append(replace)
        i = j + len(find)
    return "".join(result)


def _count_occurrences(text: str, find: str, match_case: bool) -> int:
    if match_case:
        return text.count(find)
    return text.lower().count(find.lower())


def _replace_all_text(container, find: str, replace: str, match_case: bool) -> int:
    """Replace every occurrence of ``find`` in the container; returns count."""
    if not find:
        raise ValueError("containsText.text must be non-empty.")
    count = 0
    for se in container.content:
        if se.paragraph is None:
            continue
        for el in se.paragraph.elements:
            if el.textRun is None:
                continue
            old = el.textRun.content
            if match_case:
                new = old.replace(find, replace)
            else:
                new = _replace_ci(old, find, replace)
            if new != old:
                count += _count_occurrences(old, find, match_case)
                el.textRun.content = new
    if count:
        _rebuild_indices(container)
    return count


def _update_text_style(container, start: int, end: int, style_dict: dict, fields: str) -> None:
    """Apply style properties to the flat-text range [start, end)."""
    if start < 0 or end < start:
        raise ValueError("Invalid style range.")
    runs = _flat_runs(container)
    total = sum(len(r.content) for r in runs)
    if end > total:
        raise ValueError("Style range exceeds document length.")
    if start == end:
        return
    field_list = [f.strip() for f in fields.split(",") if f.strip()] if fields else []
    new_runs: List[TextRun] = []
    cur = 0
    for run in runs:
        n = len(run.content)
        rstart, rend = cur, cur + n
        if rend <= start or rstart >= end:
            new_runs.append(run)
        else:
            if rstart < start:
                new_runs.append(TextRun(content=run.content[: start - rstart], textStyle=run.textStyle))
            mid_start = max(rstart, start)
            mid_end = min(rend, end)
            mid = run.content[mid_start - rstart: mid_end - rstart]
            new_style = run.textStyle.model_copy(deep=True)
            if (not field_list or "bold" in field_list) and "bold" in style_dict:
                new_style.bold = bool(style_dict["bold"])
            if (not field_list or "italic" in field_list) and "italic" in style_dict:
                new_style.italic = bool(style_dict["italic"])
            if (not field_list or "underline" in field_list) and "underline" in style_dict:
                new_style.underline = bool(style_dict["underline"])
            if (
                (not field_list or "fontSize" in field_list)
                and "fontSize" in style_dict
                and isinstance(style_dict["fontSize"], dict)
            ):
                fs = style_dict["fontSize"]
                new_style.fontSize = FontSize(
                    magnitude=float(fs.get("magnitude", 11)), unit=str(fs.get("unit", "PT"))
                )
            new_runs.append(TextRun(content=mid, textStyle=new_style))
            if rend > end:
                new_runs.append(TextRun(content=run.content[end - rstart:], textStyle=run.textStyle))
        cur += n
    _set_flat_runs(container, new_runs)


def _insert_page_break(container, index: int) -> None:
    _insert_text(container, index, "\f\n", None)


def _syllables(word: str) -> int:
    """Vowel-group syllable heuristic (textstat-style)."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    count = 0
    prev_vowel = False
    for ch in w:
        is_vowel = ch in "aeiouy"
        if is_vowel and not prev_vowel:
            count += 1
        prev_vowel = is_vowel
    if len(w) > 2 and w.endswith("e") and not w.endswith(("le", "ee", "ae", "oe", "ye", "ie", "ue")):
        count -= 1
    return max(1, count)


def _find_prompt_heading(container, label: str):
    """Return the StructuralElement whose paragraph text equals ``label``."""
    for se in container.content:
        if se.paragraph is None:
            continue
        text = "".join(el.textRun.content for el in se.paragraph.elements if el.textRun is not None)
        text = text.rstrip("\n").strip()
        if text == label:
            return se
    return None


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class HCIPersonalStatementStudio:
    """Google Docs/Drive workspace for Kevin's HCI personal statement."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        cfg = MainModel(**config)
        if not cfg.programs:
            cfg.programs = _seed_programs()
        if not cfg.prompts:
            cfg.prompts = _seed_prompts()
        if not cfg.users:
            cfg.users = _seed_users()
        if not cfg.source_documents:
            cfg.source_documents = _seed_source_documents()
        if not cfg.source_sections:
            cfg.source_sections = _seed_source_sections()
        self.config = cfg

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _error(self, code, message: str, status=None) -> dict:
        return {"error": {"code": code, "message": message, "status": status}}

    def _parse_ts(self, ts: str) -> datetime:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))

    def _fmt_ts(self, dt: datetime) -> str:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def _now(self) -> str:
        return self.config.current_time

    def _advance(self, minutes: int = 1) -> str:
        dt = self._parse_ts(self.config.current_time) + timedelta(minutes=minutes)
        self.config.current_time = self._fmt_ts(dt)
        return self.config.current_time

    def _today(self):
        return self._parse_ts(self.config.current_time).date()

    def _statement_for_document(self, document_id: str) -> Optional[Statement]:
        for stmt in self.config.statements.values():
            if stmt.document_id == document_id:
                return stmt
        return None

    def _refresh_statement(self, stmt: Statement) -> None:
        stmt.updated_at = self._now()
        if stmt.status == "submitted":
            return
        doc = self.config.documents[stmt.document_id]
        open_comments = [c for c in doc.comments if not c.resolved and not c.deleted]
        open_suggestions = [s for s in doc.suggestions if s.status == "OPEN"]
        if open_comments or open_suggestions:
            stmt.status = "in_review"
        else:
            report = self._compliance_report_internal(stmt)
            stmt.status = "ready" if report["ready_to_submit"] else "drafting"

    def _make_revision(self, doc: Document, user: User) -> Revision:
        """Bump the Docs revisionId and build a Drive revision record."""
        self.config.counters.docs_revision_seq += 1
        self.config.counters.drive_revision_seq += 1
        doc.revision_id = f"kix.rev_after_write_{self.config.counters.docs_revision_seq:04d}"
        flat = _body_flat(doc.body)
        return Revision(
            revision_id=f"rev_{self.config.counters.drive_revision_seq:04d}",
            file_id=doc.document_id,
            kind="drive#revision",
            mime_type="application/vnd.google-apps.document",
            modified_time=self._now(),
            last_modifying_user=user,
            keep_forever=False,
            size=str(len(flat.encode("utf-8"))),
            content_snapshot=flat,
            published=False,
            revision_order=self.config.counters.drive_revision_seq,
        )

    # ------------------------------------------------------------------
    # API shape builders
    # ------------------------------------------------------------------

    def _user_api(self, user: Optional[User]) -> Optional[dict]:
        if user is None:
            return None
        return {"kind": "drive#user", "displayName": user.display_name, "me": user.me}

    def _reply_api(self, reply: CommentReply) -> dict:
        return {
            "id": reply.reply_id,
            "kind": reply.kind,
            "createdTime": reply.created_time,
            "modifiedTime": reply.modified_time,
            "action": reply.action,
            "author": self._user_api(reply.author),
            "deleted": reply.deleted,
            "htmlContent": reply.html_content,
            "content": reply.content,
        }

    def _comment_api(self, comment: Comment) -> dict:
        result = {
            "replies": [self._reply_api(r) for r in comment.replies],
            "mentionedEmailAddresses": [],
            "id": comment.comment_id,
            "kind": comment.kind,
            "createdTime": comment.created_time,
            "modifiedTime": comment.modified_time,
            "resolved": comment.resolved,
            "author": self._user_api(comment.author),
            "deleted": comment.deleted,
            "quotedFileContent": comment.quoted_file_content,
            "assigneeEmailAddress": comment.assignee_email_address,
        }
        if comment.anchor is not None:
            result["anchor"] = comment.anchor
        if not comment.deleted:
            result["content"] = comment.content
            result["htmlContent"] = comment.html_content
        return result

    def _revision_api(self, revision: Revision, include_snapshot: bool = False) -> dict:
        result = {
            "kind": revision.kind,
            "id": revision.revision_id,
            "mimeType": revision.mime_type,
            "modifiedTime": revision.modified_time,
            "lastModifyingUser": self._user_api(revision.last_modifying_user),
            "keepForever": revision.keep_forever,
            "size": revision.size,
        }
        if include_snapshot:
            result["file_id"] = revision.file_id
            result["content_snapshot"] = revision.content_snapshot
        return result

    def _suggestion_api(self, thread: SuggestionThread) -> dict:
        return {
            "suggestionId": thread.suggestion_id,
            "documentId": thread.document_id,
            "quotedText": thread.quoted_text,
            "suggestedText": thread.suggested_text,
            "status": thread.status,
            "createdTime": thread.created_time,
            "modifiedTime": thread.modified_time,
            "lastModifyingUser": self._user_api(thread.last_modifying_user),
        }

    def _document_api(self, doc: Document) -> dict:
        return {
            "documentId": doc.document_id,
            "title": doc.title,
            "revisionId": doc.revision_id,
            "suggestionsViewMode": "SUGGESTIONS_INLINE",
            "body": doc.body.model_dump(exclude_none=True),
            "headers": {hid: h.model_dump(exclude_none=True) for hid, h in doc.headers.items()},
            "comments": [self._comment_api(c) for c in doc.comments if not c.deleted],
            "suggestions": [self._suggestion_api(s) for s in doc.suggestions],
            "documentStyle": {"defaultHeaderId": doc.document_style.default_header_id},
        }

    def _prompt_bounds(self, doc: Document):
        flat = _body_flat(doc.body)
        total = len(flat)
        p1 = _find_prompt_heading(doc.body, "Prompt 1")
        p2 = _find_prompt_heading(doc.body, "Prompt 2")
        p1_start = p1.endIndex if p1 is not None else 0
        p1_end = p2.startIndex if p2 is not None else total
        p2_start = p2.endIndex if p2 is not None else total
        p2_end = total
        return p1_start, p1_end, p2_start, p2_end

    def _header_check(self, doc: Document, stmt: Statement):
        if not doc.headers:
            return False, "No page header found."
        for hid in sorted(doc.headers.keys()):
            header = doc.headers[hid]
            text = _body_flat(header)
            has_page_number = any(ch.isdigit() for ch in text) or "PAGE" in text.upper()
            if stmt.applicant_name in text and has_page_number:
                return True, f"Header '{hid}' contains '{stmt.applicant_name}' and a page-number field."
        return False, "No header contains the applicant name and a page number."

    def _word_detail(self, words: int, max_words: int) -> str:
        if words <= max_words:
            return f"{words} / {max_words} words."
        return f"{words} / {max_words} words — over by {words - max_words}."

    def _fre_band(self, fre: float) -> str:
        if fre >= 90:
            return "Very easy (5th grade)"
        if fre >= 80:
            return "Easy (6th grade)"
        if fre >= 70:
            return "Fairly easy (7th grade)"
        if fre >= 60:
            return "Plain English (8th-9th grade)"
        if fre >= 50:
            return "Fairly difficult (10th-12th grade)"
        if fre >= 30:
            return "Difficult (college)"
        return "Very difficult (college graduate)"

    def _compliance_report_internal(self, stmt: Statement) -> dict:
        program = self.config.programs[stmt.program_id]
        doc = self.config.documents[stmt.document_id]
        flat = _body_flat(doc.body)
        today = self._today()
        deadline = datetime.strptime(program.application_deadline, "%Y-%m-%d").date()
        days = (deadline - today).days
        deadline_passed = days <= 0
        checks = []

        if stmt.program_id == "uw_hcde_ms":
            p1 = _find_prompt_heading(doc.body, "Prompt 1")
            p2 = _find_prompt_heading(doc.body, "Prompt 2")
            total = len(flat)
            p1_start = p1.endIndex if p1 is not None else 0
            p1_end = p2.startIndex if p2 is not None else total
            p2_start = p2.endIndex if p2 is not None else total
            p2_end = total

            both_present = p1 is not None and p2 is not None
            checks.append({
                "rule": "Prompt 1 and Prompt 2 present as headers",
                "pass": both_present,
                "detail": (
                    f"Heading 'Prompt 1' at index {p1_start}; heading 'Prompt 2' at index {p2_start}."
                    if both_present
                    else "Missing 'Prompt 1' or 'Prompt 2' heading."
                ),
            })

            hdr_ok, hdr_detail = self._header_check(doc, stmt)
            checks.append({"rule": "Name and page number in page header", "pass": hdr_ok, "detail": hdr_detail})

            w1 = len(flat[p1_start:p1_end].split())
            checks.append({"rule": "Prompt 1 within 600 words", "pass": w1 <= 600, "detail": self._word_detail(w1, 600)})

            w2 = len(flat[p2_start:p2_end].split())
            checks.append({"rule": "Prompt 2 within 600 words", "pass": w2 <= 600, "detail": self._word_detail(w2, 600)})

            quotes = [
                q for q in self.config.source_quotes
                if q.statement_id == stmt.statement_id and p1_start <= q.start_index < p1_end
            ]
            checks.append({
                "rule": "Prompt 1 cites a resume experience from source material",
                "pass": len(quotes) > 0,
                "detail": (
                    f"SourceQuote {quotes[0].section_id} inserted at index {quotes[0].start_index}."
                    if quotes
                    else "No source quote found inside Prompt 1."
                ),
            })
        else:
            total_words = len(flat.split())
            checks.append({
                "rule": "Personal Statement within 1000 words",
                "pass": total_words <= 1000,
                "detail": self._word_detail(total_words, 1000),
            })

        open_comments = [c for c in doc.comments if not c.resolved and not c.deleted]
        open_suggestions = [s for s in doc.suggestions if s.status == "OPEN"]
        open_ok = not open_comments and not open_suggestions
        checks.append({
            "rule": "No open comments or suggestions",
            "pass": open_ok,
            "detail": (
                f"{len(open_comments)} open comment(s) ({', '.join(c.comment_id for c in open_comments)}); "
                f"{len(open_suggestions)} open suggestion(s)."
            ),
        })

        return {
            "program_id": program.program_id,
            "days_to_deadline": days,
            "deadline_passed": deadline_passed,
            "checks": checks,
            "ready_to_submit": all(c["pass"] for c in checks),
        }

    def _not_ready_message(self, report: dict) -> str:
        parts = []
        for c in report["checks"]:
            if c["pass"]:
                continue
            rule = c["rule"]
            m = re.match(r"Prompt (\d) within (\d+) words", rule)
            if m:
                dm = re.match(r"(\d+) / (\d+) words", c["detail"])
                if dm:
                    words, maxw = int(dm.group(1)), int(dm.group(2))
                    over = words - maxw
                    if over > 0:
                        parts.append(f"Prompt {m.group(1)} exceeds the {maxw}-word limit by {over} words")
                    else:
                        parts.append(f"Prompt {m.group(1)} is not within the {maxw}-word limit")
                continue
            if rule.startswith("Personal Statement within"):
                dm = re.match(r"(\d+) / (\d+) words", c["detail"])
                if dm:
                    words, maxw = int(dm.group(1)), int(dm.group(2))
                    parts.append(f"Personal statement exceeds the {maxw}-word limit by {words - maxw} words")
                continue
            if "comments or suggestions" in rule:
                cm = re.match(r"(\d+) open comment", c["detail"])
                if cm and int(cm.group(1)) > 0:
                    n = int(cm.group(1))
                    parts.append(f"{n} comment is still open" if n == 1 else f"{n} comments are still open")
                sm = re.search(r"(\d+) open suggestions", c["detail"])
                if sm and int(sm.group(1)) > 0:
                    n = int(sm.group(1))
                    parts.append(f"{n} suggestion is still open" if n == 1 else f"{n} suggestions are still open")
                continue
            parts.append(c["detail"])
        return "; ".join(parts)

    # ------------------------------------------------------------------
    # Batch request validation / application
    # ------------------------------------------------------------------

    def _validate_requests(self, doc: Document, requests: list) -> list:
        parsed = []
        for req in requests:
            if not isinstance(req, dict):
                raise _RequestError(self._error(400, "Each request must be an object.", "INVALID_ARGUMENT"))
            if "insertText" in req:
                ins = req["insertText"]
                if not isinstance(ins, dict):
                    raise _RequestError(self._error(400, "insertText must be an object.", "INVALID_ARGUMENT"))
                loc = ins.get("location") or {}
                if not isinstance(loc, dict) or not isinstance(loc.get("index"), int):
                    raise _RequestError(self._error(400, "insertText requires location.index.", "INVALID_ARGUMENT"))
                text = ins.get("text")
                if not isinstance(text, str):
                    raise _RequestError(self._error(400, "insertText requires text.", "INVALID_ARGUMENT"))
                segment_id = loc.get("segmentId")
                if segment_id is not None:
                    if segment_id not in doc.headers:
                        raise _RequestError(self._error(400, f"Unknown segment '{segment_id}'.", "INVALID_ARGUMENT"))
                    container = doc.headers[segment_id]
                else:
                    container = doc.body
                idx = loc["index"]
                total = len(_body_flat(container))
                if idx < 0 or idx > total:
                    raise _RequestError(
                        self._error(400, f"insertText index {idx} is out of range.", "INVALID_ARGUMENT")
                    )
                parsed.append(("insert_text", {"index": idx, "text": text, "segment_id": segment_id}))
            elif "replaceAllText" in req:
                rat = req["replaceAllText"]
                if (
                    not isinstance(rat, dict)
                    or not isinstance(rat.get("containsText"), dict)
                    or not isinstance(rat["containsText"].get("text"), str)
                    or not rat["containsText"].get("text")
                ):
                    raise _RequestError(
                        self._error(400, "replaceAllText requires containsText.text.", "INVALID_ARGUMENT")
                    )
                if not isinstance(rat.get("replaceText"), str):
                    raise _RequestError(self._error(400, "replaceAllText requires replaceText.", "INVALID_ARGUMENT"))
                match_case = bool(rat["containsText"].get("matchCase", False))
                parsed.append((
                    "replace_all_text",
                    {
                        "find": rat["containsText"]["text"],
                        "replace": rat["replaceText"],
                        "match_case": match_case,
                    },
                ))
            elif "deleteContentRange" in req:
                dcr = req["deleteContentRange"]
                if not isinstance(dcr, dict) or not isinstance(dcr.get("range"), dict):
                    raise _RequestError(
                        self._error(400, "deleteContentRange requires range.", "INVALID_ARGUMENT")
                    )
                rng = dcr["range"]
                start, end = rng.get("startIndex"), rng.get("endIndex")
                if (
                    not isinstance(start, int)
                    or not isinstance(end, int)
                    or start < 0
                    or end < start
                    or end > len(_body_flat(doc.body))
                ):
                    raise _RequestError(
                        self._error(400, "deleteContentRange has an invalid range.", "INVALID_ARGUMENT")
                    )
                parsed.append(("delete_range", {"start": start, "end": end}))
            elif "updateTextStyle" in req:
                uts = req["updateTextStyle"]
                if not isinstance(uts, dict) or not isinstance(uts.get("range"), dict):
                    raise _RequestError(
                        self._error(400, "updateTextStyle requires range.", "INVALID_ARGUMENT")
                    )
                rng = uts["range"]
                start, end = rng.get("startIndex"), rng.get("endIndex")
                if (
                    not isinstance(start, int)
                    or not isinstance(end, int)
                    or start < 0
                    or end < start
                    or end > len(_body_flat(doc.body))
                ):
                    raise _RequestError(
                        self._error(400, "updateTextStyle has an invalid range.", "INVALID_ARGUMENT")
                    )
                style = uts.get("textStyle") or {}
                if not isinstance(style, dict):
                    raise _RequestError(self._error(400, "updateTextStyle requires textStyle.", "INVALID_ARGUMENT"))
                fields = uts.get("fields") or ""
                if not isinstance(fields, str):
                    raise _RequestError(self._error(400, "updateTextStyle requires fields.", "INVALID_ARGUMENT"))
                parsed.append(("update_text_style", {"start": start, "end": end, "style": style, "fields": fields}))
            elif "createHeader" in req:
                ch = req["createHeader"]
                if not isinstance(ch, dict) or ch.get("type") != "HEADER":
                    raise _RequestError(self._error(400, "createHeader requires type HEADER.", "INVALID_ARGUMENT"))
                parsed.append(("create_header", {}))
            elif "insertPageBreak" in req:
                ipb = req["insertPageBreak"]
                if not isinstance(ipb, dict) or not isinstance(ipb.get("location"), dict):
                    raise _RequestError(
                        self._error(400, "insertPageBreak requires location.", "INVALID_ARGUMENT")
                    )
                loc = ipb["location"]
                idx = loc.get("index")
                if not isinstance(idx, int) or idx < 0 or idx > len(_body_flat(doc.body)):
                    raise _RequestError(
                        self._error(400, "insertPageBreak has an invalid location.", "INVALID_ARGUMENT")
                    )
                parsed.append(("insert_page_break", {"index": idx}))
            elif "acceptSuggestion" in req:
                as_ = req["acceptSuggestion"]
                if not isinstance(as_, dict) or not isinstance(as_.get("suggestionId"), str) or not as_.get("suggestionId"):
                    raise _RequestError(
                        self._error(400, "acceptSuggestion requires suggestionId.", "INVALID_ARGUMENT")
                    )
                sid = as_["suggestionId"]
                thread = next((s for s in doc.suggestions if s.suggestion_id == sid), None)
                if thread is None:
                    raise _RequestError(self._error(404, f"Suggestion '{sid}' not found.", "NOT_FOUND"))
                if thread.status != "OPEN":
                    raise _RequestError(self._error(400, "Suggestion is already resolved.", "INVALID_ARGUMENT"))
                parsed.append(("accept_suggestion", {"suggestion_id": sid}))
            elif "rejectSuggestion" in req:
                rs_ = req["rejectSuggestion"]
                if not isinstance(rs_, dict) or not isinstance(rs_.get("suggestionId"), str) or not rs_.get("suggestionId"):
                    raise _RequestError(
                        self._error(400, "rejectSuggestion requires suggestionId.", "INVALID_ARGUMENT")
                    )
                sid = rs_["suggestionId"]
                thread = next((s for s in doc.suggestions if s.suggestion_id == sid), None)
                if thread is None:
                    raise _RequestError(self._error(404, f"Suggestion '{sid}' not found.", "NOT_FOUND"))
                if thread.status != "OPEN":
                    raise _RequestError(self._error(400, "Suggestion is already resolved.", "INVALID_ARGUMENT"))
                parsed.append(("reject_suggestion", {"suggestion_id": sid}))
            else:
                raise _RequestError(self._error(400, "Unsupported request type.", "INVALID_ARGUMENT"))
        return parsed

    def _create_header_on(self, doc: Document) -> str:
        self.config.counters.header_seq += 1
        header_id = f"kix.header.{self.config.counters.header_seq}"
        header = Header(
            content=[StructuralElement(paragraph=Paragraph(elements=[ParagraphElement(textRun=TextRun(content="\n", textStyle=TextStyle()))]))]
        )
        _rebuild_indices(header)
        doc.headers[header_id] = header
        if doc.document_style.default_header_id is None:
            doc.document_style.default_header_id = header_id
        return header_id

    def _create_suggestion_thread_on(self, doc: Document, index: int, text: str) -> SuggestionThread:
        self.config.counters.suggestion_seq += 1
        now = self._now()
        thread = SuggestionThread(
            suggestion_id=f"sugg_{_b62(self.config.counters.suggestion_seq, 6)}",
            document_id=doc.document_id,
            quoted_text="",
            suggested_text=text,
            status="OPEN",
            created_time=now,
            modified_time=now,
            last_modifying_user=self.config.users["priya_raman"],
            insert_index=index,
        )
        doc.suggestions.append(thread)
        return thread

    def _accept_suggestion_on(self, doc: Document, suggestion_id: str) -> None:
        thread = next((s for s in doc.suggestions if s.suggestion_id == suggestion_id), None)
        if thread is None:
            raise ValueError("Suggestion not found.")
        if thread.status != "OPEN":
            raise ValueError("Suggestion is already resolved.")
        _insert_text(doc.body, thread.insert_index, thread.suggested_text, None)
        thread.status = "ACCEPTED"
        thread.modified_time = self._now()

    def _reject_suggestion_on(self, doc: Document, suggestion_id: str) -> None:
        thread = next((s for s in doc.suggestions if s.suggestion_id == suggestion_id), None)
        if thread is None:
            raise ValueError("Suggestion not found.")
        if thread.status != "OPEN":
            raise ValueError("Suggestion is already resolved.")
        thread.status = "REJECTED"
        thread.modified_time = self._now()

    def _apply_requests(self, doc: Document, parsed: list, write_mode: str) -> dict:
        working = doc.model_copy(deep=True)
        replies = []
        suggestion_responses = []
        changed = False
        try:
            for kind, params in parsed:
                if write_mode == "SUGGEST":
                    if kind != "insert_text":
                        raise ValueError("SUGGEST mode only supports insertText requests.")
                    thread = self._create_suggestion_thread_on(working, params["index"], params["text"])
                    replies.append({})
                    suggestion_responses.append({"createdSuggestionIds": [thread.suggestion_id]})
                    continue
                if kind == "insert_text":
                    container = working.headers[params["segment_id"]] if params["segment_id"] else working.body
                    _insert_text(container, params["index"], params["text"], None)
                    replies.append({})
                    changed = True
                elif kind == "replace_all_text":
                    n = _replace_all_text(working.body, params["find"], params["replace"], params["match_case"])
                    replies.append({"replaceAllText": {"occurrencesChanged": n}})
                    changed = changed or n > 0
                elif kind == "delete_range":
                    _delete_range(working.body, params["start"], params["end"])
                    replies.append({})
                    changed = True
                elif kind == "update_text_style":
                    _update_text_style(working.body, params["start"], params["end"], params["style"], params["fields"])
                    replies.append({})
                    changed = True
                elif kind == "create_header":
                    header_id = self._create_header_on(working)
                    replies.append({"createHeader": {"headerId": header_id}})
                    changed = True
                elif kind == "insert_page_break":
                    _insert_page_break(working.body, params["index"])
                    replies.append({})
                    changed = True
                elif kind == "accept_suggestion":
                    self._accept_suggestion_on(working, params["suggestion_id"])
                    replies.append({})
                    suggestion_responses.append({"acceptedSuggestionIds": [params["suggestion_id"]]})
                    changed = True
                elif kind == "reject_suggestion":
                    self._reject_suggestion_on(working, params["suggestion_id"])
                    replies.append({})
                    suggestion_responses.append({"rejectedSuggestionIds": [params["suggestion_id"]]})
        except ValueError as exc:
            return self._error(400, str(exc), "INVALID_ARGUMENT")

        if changed:
            revision = self._make_revision(working, self.config.users["kevin_chen"])
            self.config.revisions.append(revision)

        doc.body = working.body
        doc.headers = working.headers
        doc.suggestions = working.suggestions
        doc.document_style = working.document_style
        doc.revision_id = working.revision_id

        stmt = self._statement_for_document(doc.document_id)
        if stmt is not None:
            self._refresh_statement(stmt)

        result = {
            "documentId": doc.document_id,
            "replies": replies,
            "writeControl": {"writeMode": write_mode, "requiredRevisionId": doc.revision_id},
            "commentUpdateState": "NO_UPDATES_REQUESTED",
        }
        if suggestion_responses:
            result["suggestionResponses"] = suggestion_responses
        return result

    # ------------------------------------------------------------------
    # Document lifecycle & editing (Google Docs API v1)
    # ------------------------------------------------------------------

    @tool
    def create_statement(
        self,
        program_id: str,
        title: str = "HCI Personal Statement — Kevin Chen",
        applicant_name: str = "Kevin Chen",
        applicant_email: str = "kevin.chen@student.example.edu",
    ) -> dict:
        """Create a blank Google Doc and a wrapping Statement in drafting.

        Args:
            program_id: Target program key: uw_hcde_ms or gt_mshci.
            title: Document title; other request fields are ignored by documents.create.
            applicant_name: Applicant name used for header compliance.
            applicant_email: Applicant email.

        Returns:
            The created Document resource (documents.create response) plus the
            wrapping Statement's statement_id and status.
        """
        if program_id not in self.config.programs:
            return self._error(400, f"Unknown program_id '{program_id}'.", "INVALID_ARGUMENT")

        self.config.counters.document_seq += 1
        self.config.counters.statement_seq += 1
        self.config.counters.docs_revision_seq += 1
        self.config.counters.drive_revision_seq += 1

        document_id = "1" + _b62(self.config.counters.document_seq, 24)
        revision_id = f"kix.initial_revision_{self.config.counters.docs_revision_seq:04d}"
        now = self._now()

        body = Body(
            content=[StructuralElement(paragraph=Paragraph(elements=[ParagraphElement(textRun=TextRun(content="\n", textStyle=TextStyle()))]))]
        )
        _rebuild_indices(body)

        doc = Document(
            document_id=document_id,
            title=title,
            revision_id=revision_id,
            body=body,
            suggestions_view_mode="SUGGESTIONS_INLINE",
        )

        statement_id = f"st_{self.config.counters.statement_seq:04d}"
        stmt = Statement(
            statement_id=statement_id,
            program_id=program_id,
            document_id=document_id,
            applicant_name=applicant_name,
            applicant_email=applicant_email,
            status="drafting",
            created_at=now,
            updated_at=now,
        )

        self.config.documents[document_id] = doc
        self.config.statements[statement_id] = stmt

        initial_revision = Revision(
            revision_id=f"rev_{self.config.counters.drive_revision_seq:04d}",
            file_id=document_id,
            kind="drive#revision",
            mime_type="application/vnd.google-apps.document",
            modified_time=now,
            last_modifying_user=self.config.users["kevin_chen"],
            keep_forever=False,
            size="1",
            content_snapshot="\n",
            published=False,
            revision_order=self.config.counters.drive_revision_seq,
        )
        self.config.revisions.append(initial_revision)

        return {
            "documentId": document_id,
            "statement_id": statement_id,
            "status": stmt.status,
            "title": title,
            "tabs": [{"tabProperties": {"tabId": "tab-0", "title": title, "index": 0, "nestingLevel": 0}}],
            "revisionId": revision_id,
            "suggestionsViewMode": "DEFAULT_FOR_CURRENT_ACCESS",
            "body": body.model_dump(exclude_none=True),
            "documentStyle": {"defaultHeaderId": None},
        }

    @tool
    def list_statements(self) -> list:
        """List all statement records with their document mapping.

        Returns:
            A list of {statement_id, program_id, document_id, status} objects
            sorted by statement_id.
        """
        statements = [
            {
                "statement_id": stmt.statement_id,
                "program_id": stmt.program_id,
                "document_id": stmt.document_id,
                "status": stmt.status,
            }
            for stmt in self.config.statements.values()
        ]
        statements.sort(key=lambda s: s["statement_id"])
        return statements

    @tool
    def get_document(self, document_id: str) -> dict:
        """Read the latest full Document resource.

        Args:
            document_id: Docs document id to fetch.

        Returns:
            The full Document with body, headers, comments, suggestions, and style.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, "Document not found.", "NOT_FOUND")
        return self._document_api(doc)

    @tool
    def apply_document_updates(
        self,
        document_id: str,
        requests: list,
        write_control: Optional[dict] = None,
    ) -> dict:
        """Apply a batch of Docs update requests atomically.

        Args:
            document_id: Document to update.
            requests: Docs Request objects (insertText, replaceAllText,
                deleteContentRange, updateTextStyle, createHeader,
                insertPageBreak, acceptSuggestion, rejectSuggestion).
            write_control: Optional {write_mode: EDIT|SUGGEST, required_revision_id}.

        Returns:
            The batchUpdate response (documentId, replies, writeControl,
            suggestionResponses, commentUpdateState).
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, "Document not found.", "NOT_FOUND")
        stmt = self._statement_for_document(document_id)
        if stmt is not None and stmt.status == "submitted":
            return self._error(403, "The statement has already been submitted and is locked.", "STATEMENT_SUBMITTED")
        if not isinstance(requests, list) or not requests:
            return self._error(400, "requests must be a non-empty list.", "INVALID_ARGUMENT")

        wc = write_control or {}
        write_mode = str(wc.get("write_mode", "EDIT")).upper()
        required = wc.get("required_revision_id")
        if required is not None and required != doc.revision_id:
            return self._error(
                400,
                "The document's revisionId does not match the required revision ID.",
                "FAILED_PRECONDITION",
            )
        if write_mode not in ("EDIT", "SUGGEST"):
            return self._error(400, f"Unsupported write mode '{write_mode}'.", "INVALID_ARGUMENT")

        try:
            parsed = self._validate_requests(doc, requests)
        except _RequestError as exc:
            return exc.error

        self._advance(1)
        return self._apply_requests(doc, parsed, write_mode)

    @tool
    def get_statement(self, statement_id: str) -> dict:
        """Read-only aggregate view of a statement.

        Args:
            statement_id: Statement UUID to fetch.

        Returns:
            Statement, program, prompts, document, revisions, comments,
            suggestions, and compliance_summary.
        """
        stmt = self.config.statements.get(statement_id)
        if stmt is None:
            return self._error(404, "Statement not found.", "NOT_FOUND")
        doc = self.config.documents[stmt.document_id]
        program = self.config.programs[stmt.program_id]
        prompts = [p for p in self.config.prompts.values() if p.program_id == stmt.program_id]
        prompts.sort(key=lambda p: p.prompt_id)
        revisions = [r for r in self.config.revisions if r.file_id == doc.document_id]
        revisions.sort(key=lambda r: r.revision_order)
        report = self.get_compliance_report(statement_id)
        return {
            "statement": {
                "statement_id": stmt.statement_id,
                "program_id": stmt.program_id,
                "document_id": stmt.document_id,
                "applicant_name": stmt.applicant_name,
                "applicant_email": stmt.applicant_email,
                "status": stmt.status,
                "submitted_at": stmt.submitted_at,
                "created_at": stmt.created_at,
                "updated_at": stmt.updated_at,
            },
            "program": {
                "program_id": program.program_id,
                "institution": program.institution,
                "program_name": program.program_name,
                "application_deadline": program.application_deadline,
            },
            "prompts": [
                {"prompt_id": p.prompt_id, "header_text": p.header_text, "max_words": p.max_words}
                for p in prompts
            ],
            "document": {"documentId": doc.document_id, "title": doc.title, "revisionId": doc.revision_id},
            "revisions": [self._revision_api(r) for r in revisions],
            "comments": [self._comment_api(c) for c in doc.comments if not c.deleted],
            "suggestions": [self._suggestion_api(s) for s in doc.suggestions],
            "compliance_summary": report,
        }

    # ------------------------------------------------------------------
    # Version history (Google Drive API v3 revisions)
    # ------------------------------------------------------------------

    @tool
    def list_revisions(
        self,
        document_id: str,
        page_size: int = 100,
        page_token: Optional[str] = None,
    ) -> dict:
        """List Drive revisions for the document.

        Args:
            document_id: Document file id.
            page_size: Maximum revisions per page.
            page_token: Pagination token from a previous list.

        Returns:
            drive#revisionList with revision metadata and nextPageToken.
        """
        if document_id not in self.config.documents:
            return self._error(404, "Document not found.", "NOT_FOUND")
        revisions = [r for r in self.config.revisions if r.file_id == document_id]
        revisions.sort(key=lambda r: r.revision_order, reverse=True)
        offset = 0
        if page_token:
            try:
                offset = int(page_token)
            except (TypeError, ValueError):
                return self._error(400, "Invalid page token.", "INVALID_ARGUMENT")
        page = revisions[offset:offset + page_size]
        next_token = str(offset + page_size) if offset + page_size < len(revisions) else None
        return {
            "kind": "drive#revisionList",
            "revisions": [self._revision_api(r) for r in page],
            "nextPageToken": next_token,
        }

    @tool
    def get_revision(self, document_id: str, revision_id: str) -> dict:
        """Read one Drive revision plus its content snapshot.

        Args:
            document_id: Document file id.
            revision_id: Drive revision id.

        Returns:
            Revision metadata with content_snapshot.
        """
        if document_id not in self.config.documents:
            return self._error(404, "Document not found.", "NOT_FOUND")
        rev = next(
            (r for r in self.config.revisions if r.file_id == document_id and r.revision_id == revision_id),
            None,
        )
        if rev is None:
            return self._error(404, "Revision not found.", "NOT_FOUND")
        return self._revision_api(rev, include_snapshot=True)

    @tool
    def set_revision_keep_forever(
        self,
        document_id: str,
        revision_id: str,
        keep_forever: bool = True,
    ) -> dict:
        """Pin or unpin a revision for permanent retention.

        Args:
            document_id: Document file id.
            revision_id: Drive revision id.
            keep_forever: Whether to pin this revision forever.

        Returns:
            The updated Revision.
        """
        if document_id not in self.config.documents:
            return self._error(404, "Document not found.", "NOT_FOUND")
        rev = next(
            (r for r in self.config.revisions if r.file_id == document_id and r.revision_id == revision_id),
            None,
        )
        if rev is None:
            return self._error(404, "Revision not found.", "NOT_FOUND")
        pinned = [r for r in self.config.revisions if r.file_id == document_id and r.keep_forever]
        if keep_forever and not rev.keep_forever and len(pinned) >= 200:
            return self._error(
                400,
                "At most 200 revisions of a file can be kept forever.",
                "INVALID_ARGUMENT",
            )
        rev.keep_forever = keep_forever
        return self._revision_api(rev)

    # ------------------------------------------------------------------
    # Feedback (Google Drive API v3 comments & replies)
    # ------------------------------------------------------------------

    @tool
    def create_comment(
        self,
        document_id: str,
        content: str,
        anchor: Optional[str] = None,
        quoted_file_content: Optional[dict] = None,
    ) -> dict:
        """Create a feedback comment on the statement document.

        Args:
            document_id: Document to comment on.
            content: Plain text feedback.
            anchor: Optional JSON anchor string tying the comment to a revision.
            quoted_file_content: Optional {mimeType, value} snippet being commented on.

        Returns:
            The created Drive Comment.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, "Document not found.", "NOT_FOUND")
        stmt = self._statement_for_document(document_id)
        if stmt is not None and stmt.status == "submitted":
            return self._error(403, "The statement has already been submitted and is locked.", "STATEMENT_SUBMITTED")
        if not isinstance(content, str) or not content:
            return self._error(400, "Comment content must be non-empty.", "INVALID_ARGUMENT")
        if anchor is not None:
            try:
                parsed_anchor = json.loads(anchor)
                if not isinstance(parsed_anchor, dict) or "r" not in parsed_anchor:
                    raise ValueError("missing r")
            except Exception:
                return self._error(
                    400,
                    "Invalid anchor: must be a JSON string with an 'r' field.",
                    "INVALID_ARGUMENT",
                )

        now = self._advance(1)
        self.config.counters.comment_seq += 1
        comment = Comment(
            comment_id="AAAA" + _b62(self.config.counters.comment_seq, 8),
            file_id=document_id,
            kind="drive#comment",
            content=content,
            html_content=content,
            anchor=anchor,
            quoted_file_content=quoted_file_content,
            resolved=False,
            author=self.config.users["priya_raman"],
            created_time=now,
            modified_time=now,
            deleted=False,
            replies=[],
            assignee_email_address=None,
            comment_order=self.config.counters.comment_seq,
        )
        doc.comments.append(comment)
        if stmt is not None:
            self._refresh_statement(stmt)
        return self._comment_api(comment)

    @tool
    def list_comments(
        self,
        document_id: str,
        include_deleted: bool = False,
        page_size: int = 100,
        page_token: Optional[str] = None,
        start_modified_time: Optional[str] = None,
    ) -> dict:
        """List comments on the document.

        Args:
            document_id: Document file id.
            include_deleted: Whether to include deleted comments.
            page_size: Maximum comments per page.
            page_token: Pagination token.
            start_modified_time: Only return comments modified after this RFC 3339 timestamp.

        Returns:
            drive#commentList with comments and nextPageToken.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, "Document not found.", "NOT_FOUND")
        comments = [c for c in doc.comments if include_deleted or not c.deleted]
        if start_modified_time is not None:
            comments = [c for c in comments if c.modified_time >= start_modified_time]
        comments.sort(key=lambda c: (c.created_time, c.comment_order))
        offset = 0
        if page_token:
            try:
                offset = int(page_token)
            except (TypeError, ValueError):
                return self._error(400, "Invalid page token.", "INVALID_ARGUMENT")
        page = comments[offset:offset + page_size]
        next_token = str(offset + page_size) if offset + page_size < len(comments) else None
        return {
            "kind": "drive#commentList",
            "comments": [self._comment_api(c) for c in page],
            "nextPageToken": next_token,
        }

    @tool
    def get_comment(
        self,
        document_id: str,
        comment_id: str,
        include_deleted: bool = False,
    ) -> dict:
        """Read one comment and its replies.

        Args:
            document_id: Document file id.
            comment_id: Comment id.
            include_deleted: Whether to allow reading a deleted comment.

        Returns:
            The Drive Comment.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, "Document not found.", "NOT_FOUND")
        comment = next((c for c in doc.comments if c.comment_id == comment_id), None)
        if comment is None:
            return self._error(404, "Comment not found.", "NOT_FOUND")
        if comment.deleted and not include_deleted:
            return self._error(404, "Comment not found.", "NOT_FOUND")
        return self._comment_api(comment)

    @tool
    def update_comment(self, document_id: str, comment_id: str, content: str) -> dict:
        """Patch a comment's content only.

        Args:
            document_id: Document file id.
            comment_id: Comment id.
            content: New plain text comment content.

        Returns:
            The updated Drive Comment.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, "Document not found.", "NOT_FOUND")
        stmt = self._statement_for_document(document_id)
        if stmt is not None and stmt.status == "submitted":
            return self._error(403, "The statement has already been submitted and is locked.", "STATEMENT_SUBMITTED")
        comment = next((c for c in doc.comments if c.comment_id == comment_id), None)
        if comment is None:
            return self._error(404, "Comment not found.", "NOT_FOUND")
        if not isinstance(content, str) or not content:
            return self._error(400, "Comment content must be non-empty.", "INVALID_ARGUMENT")
        now = self._advance(1)
        comment.content = content
        comment.html_content = content
        comment.modified_time = now
        if stmt is not None:
            self._refresh_statement(stmt)
        return self._comment_api(comment)

    @tool
    def delete_comment(self, document_id: str, comment_id: str) -> dict:
        """Delete a comment.

        Args:
            document_id: Document file id.
            comment_id: Comment id.

        Returns:
            An empty confirmation body.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, "Document not found.", "NOT_FOUND")
        stmt = self._statement_for_document(document_id)
        if stmt is not None and stmt.status == "submitted":
            return self._error(403, "The statement has already been submitted and is locked.", "STATEMENT_SUBMITTED")
        comment = next((c for c in doc.comments if c.comment_id == comment_id), None)
        if comment is None:
            return self._error(404, "Comment not found.", "NOT_FOUND")
        now = self._advance(1)
        comment.deleted = True
        comment.content = None
        comment.html_content = None
        comment.modified_time = now
        if stmt is not None:
            self._refresh_statement(stmt)
        return {}

    @tool
    def create_comment_reply(
        self,
        document_id: str,
        comment_id: str,
        content: Optional[str] = None,
        action: Optional[str] = None,
    ) -> dict:
        """Append a reply to a comment.

        Args:
            document_id: Document file id.
            comment_id: Parent comment id.
            content: Optional plain text reply content.
            action: none, resolve, or reopen.

        Returns:
            The created Drive Reply.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, "Document not found.", "NOT_FOUND")
        stmt = self._statement_for_document(document_id)
        if stmt is not None and stmt.status == "submitted":
            return self._error(403, "The statement has already been submitted and is locked.", "STATEMENT_SUBMITTED")
        comment = next((c for c in doc.comments if c.comment_id == comment_id), None)
        if comment is None:
            return self._error(404, "Comment not found.", "NOT_FOUND")
        if action is not None and action not in ("none", "resolve", "reopen"):
            return self._error(400, f"Invalid action '{action}'.", "INVALID_ARGUMENT")

        now = self._advance(1)
        self.config.counters.reply_seq += 1
        reply = CommentReply(
            reply_id="BBBB" + _b62(self.config.counters.reply_seq, 8),
            comment_id=comment_id,
            kind="drive#reply",
            content=content,
            html_content=content or "",
            action=action or "none",
            author=self.config.users["kevin_chen"],
            created_time=now,
            modified_time=now,
            deleted=False,
        )
        comment.replies.append(reply)
        comment.modified_time = now
        if action == "resolve":
            comment.resolved = True
        elif action == "reopen":
            comment.resolved = False
        if stmt is not None:
            self._refresh_statement(stmt)
        return self._reply_api(reply)

    @tool
    def resolve_comment(
        self,
        document_id: str,
        comment_id: str,
        content: Optional[str] = None,
    ) -> dict:
        """Resolve a comment with a closing note.

        Args:
            document_id: Document file id.
            comment_id: Comment id to resolve.
            content: Optional closing note.

        Returns:
            The parent Comment with resolved=true.
        """
        result = self.create_comment_reply(document_id, comment_id, content, "resolve")
        if "error" in result:
            return result
        comment = next(
            (c for c in self.config.documents[document_id].comments if c.comment_id == comment_id),
            None,
        )
        return self._comment_api(comment)

    # ------------------------------------------------------------------
    # Suggestions (Docs writeMode SUGGEST)
    # ------------------------------------------------------------------

    @tool
    def create_suggestion(
        self,
        document_id: str,
        insert_text: dict,
        required_revision_id: Optional[str] = None,
    ) -> dict:
        """Create a Docs suggestion for an insertText request.

        Args:
            document_id: Document to suggest on.
            insert_text: Insertion request {location: {index}, text}.
            required_revision_id: Optional required current revision id.

        Returns:
            batchUpdate response with createdSuggestionIds.
        """
        return self.apply_document_updates(
            document_id,
            [{"insertText": insert_text}],
            {"write_mode": "SUGGEST", "required_revision_id": required_revision_id},
        )

    @tool
    def accept_suggestion(
        self,
        document_id: str,
        suggestion_id: str,
        required_revision_id: Optional[str] = None,
    ) -> dict:
        """Accept an open Docs suggestion.

        Args:
            document_id: Document file id.
            suggestion_id: Docs suggestion id.
            required_revision_id: Optional required current revision id.

        Returns:
            batchUpdate response with acceptedSuggestionIds.
        """
        return self.apply_document_updates(
            document_id,
            [{"acceptSuggestion": {"suggestionId": suggestion_id}}],
            {"write_mode": "EDIT", "required_revision_id": required_revision_id},
        )

    @tool
    def reject_suggestion(
        self,
        document_id: str,
        suggestion_id: str,
        required_revision_id: Optional[str] = None,
    ) -> dict:
        """Reject an open Docs suggestion.

        Args:
            document_id: Document file id.
            suggestion_id: Docs suggestion id.
            required_revision_id: Optional required current revision id.

        Returns:
            batchUpdate response with rejectedSuggestionIds.
        """
        return self.apply_document_updates(
            document_id,
            [{"rejectSuggestion": {"suggestionId": suggestion_id}}],
            {"write_mode": "EDIT", "required_revision_id": required_revision_id},
        )

    # ------------------------------------------------------------------
    # Source material
    # ------------------------------------------------------------------

    @tool
    def list_source_documents(self) -> list:
        """List the read-only source documents.

        Returns:
            Summary objects for the MUSE study report and Kyoto field notes.
        """
        result = []
        for sd in self.config.source_documents.values():
            sections = [
                s for s in self.config.source_sections.values() if s.source_document_id == sd.source_document_id
            ]
            result.append({
                "source_document_id": sd.source_document_id,
                "title": sd.title,
                "kind": sd.kind,
                "author": sd.author,
                "description": sd.description,
                "section_count": len(sections),
            })
        return result

    @tool
    def get_source_document(self, source_document_id: str) -> dict:
        """Read a source document with all of its sections.

        Args:
            source_document_id: Source document id (muse_study_report or kyoto_field_notes).

        Returns:
            The SourceDocument with its SourceSections.
        """
        sd = self.config.source_documents.get(source_document_id)
        if sd is None:
            return self._error(404, "Source document not found.", "NOT_FOUND")
        sections = [
            s for s in self.config.source_sections.values() if s.source_document_id == source_document_id
        ]
        sections.sort(key=lambda s: s.order)
        return {
            "source_document_id": sd.source_document_id,
            "title": sd.title,
            "kind": sd.kind,
            "author": sd.author,
            "description": sd.description,
            "created_date": sd.created_date,
            "is_read_only": sd.is_read_only,
            "sections": [
                {
                    "section_id": s.section_id,
                    "order": s.order,
                    "heading": s.heading,
                    "body": s.body,
                    "word_count": s.word_count,
                    "keywords": list(s.keywords),
                }
                for s in sections
            ],
        }

    @tool
    def search_source(
        self,
        query: str,
        source_document_id: Optional[str] = None,
    ) -> list:
        """Search source section headings, bodies, and keywords.

        Args:
            query: Search text to match.
            source_document_id: Optional filter to a single source document.

        Returns:
            Ranked result objects with snippet and word_count.
        """
        q = (query or "").strip().lower()
        if not q:
            return []
        results = []
        for sec in self.config.source_sections.values():
            if source_document_id and sec.source_document_id != source_document_id:
                continue
            heading = sec.heading.lower()
            body = sec.body.lower()
            keywords = [k.lower() for k in sec.keywords]
            score = 0
            if q in keywords:
                score += 3
            elif any(q in k for k in keywords):
                score += 2
            if q in heading:
                score += 2
            if q in body:
                score += 1
            if score > 0:
                snippet = sec.body if len(sec.body) <= 80 else sec.body[:80] + "..."
                results.append({
                    "source_document_id": sec.source_document_id,
                    "section_id": sec.section_id,
                    "heading": sec.heading,
                    "snippet": snippet,
                    "word_count": sec.word_count,
                    "_score": score,
                    "_order": sec.order,
                    "_src": sec.source_document_id,
                })
        results.sort(key=lambda r: (-r["_score"], r["_src"], r["_order"]))
        for r in results:
            r.pop("_score")
            r.pop("_order")
            r.pop("_src")
        return results

    @tool
    def insert_source_quote(
        self,
        statement_id: str,
        section_id: str,
        location_index: Optional[int] = None,
        citation: Optional[str] = None,
    ) -> dict:
        """Insert a source section body verbatim into the statement.

        Args:
            statement_id: Statement to receive the quote.
            section_id: SourceSection to quote from.
            location_index: Document body index where the quote is inserted.
            citation: Optional trailing italic citation line.

        Returns:
            Quote id, indices, preview, and an empty reply.
        """
        stmt = self.config.statements.get(statement_id)
        if stmt is None:
            return self._error(404, "Statement not found.", "NOT_FOUND")
        if stmt.status == "submitted":
            return self._error(403, "The statement has already been submitted and is locked.", "STATEMENT_SUBMITTED")
        section = self.config.source_sections.get(section_id)
        if section is None:
            return self._error("SECTION_NOT_FOUND", f"Source section '{section_id}' not found.")
        doc = self.config.documents[stmt.document_id]
        flat = _body_flat(doc.body)
        if location_index is None:
            if stmt.program_id == "uw_hcde_ms":
                _, p1_end, _, _ = self._prompt_bounds(doc)
                location_index = p1_end
            else:
                location_index = len(flat)
        if location_index < 0 or location_index > len(flat):
            return self._error(
                400,
                f"Insertion index {location_index} is out of range for the document body.",
                "INVALID_ARGUMENT",
            )

        self._advance(1)
        body_text = section.body
        _insert_text(doc.body, location_index, body_text, None)
        if citation:
            cite_index = location_index + len(body_text)
            _insert_text(doc.body, cite_index, "\n" + citation + "\n", None)
            _update_text_style(doc.body, cite_index + 1, cite_index + 1 + len(citation), {"italic": True}, "italic")

        revision = self._make_revision(doc, self.config.users["kevin_chen"])
        self.config.revisions.append(revision)

        self.config.counters.quote_seq += 1
        quote = SourceQuote(
            quote_id=f"q-{_b62(self.config.counters.quote_seq, 6)}",
            statement_id=statement_id,
            section_id=section_id,
            text=body_text,
            start_index=location_index,
            quoted_at=self._now(),
        )
        self.config.source_quotes.append(quote)
        self._refresh_statement(stmt)

        preview = body_text if len(body_text) <= 60 else body_text[:60] + "..."
        return {
            "quote_id": quote.quote_id,
            "section_id": section_id,
            "start_index": location_index,
            "end_index": location_index + len(body_text),
            "inserted_text_preview": preview,
            "reply": {},
        }

    # ------------------------------------------------------------------
    # Analysis
    # ------------------------------------------------------------------

    @tool
    def get_readability_report(
        self,
        document_id: str,
        range: Optional[dict] = None,
    ) -> dict:
        """Compute a deterministic readability report for the document.

        Args:
            document_id: Document to analyze.
            range: Optional {startIndex, endIndex} scoping the analysis.

        Returns:
            Word/sentence/syllable metrics, readability scores, prose flags,
            and an interpretation.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, "Document not found.", "NOT_FOUND")
        flat = _body_flat(doc.body)
        total = len(flat)
        rng = range or {}
        if range is not None:
            start = int(rng.get("startIndex", 0))
            end = int(rng.get("endIndex", total))
            if start < 0 or end > total or start > end:
                return self._error(400, "Invalid range.", "INVALID_ARGUMENT")
            text = flat[start:end]
            p1_start, p1_end, p2_start, p2_end = self._prompt_bounds(doc)
            if start == p1_start and end == p1_end:
                section = "prompt_1"
            elif start == p2_start and end == p2_end:
                section = "prompt_2"
            else:
                section = "custom"
        else:
            text = flat
            section = "whole_document"

        clean = text.replace("\f", " ")
        words = clean.split()
        word_count = len(words)
        character_count = len(re.sub(r"\s+", "", clean))
        sentence_count = max(1, len(re.findall(r"[.!?]+", clean)))
        syllables = sum(_syllables(w) for w in words)

        if word_count == 0:
            wps = 0.0
            fre = 0.0
            fk = 0.0
            ari = 0.0
        else:
            wps = word_count / sentence_count
            spw = syllables / word_count
            fre = 206.835 - 1.015 * wps - 84.6 * spw
            fk = 0.39 * wps + 11.8 * spw - 15.59
            ari = 4.71 * (character_count / word_count) + 0.5 * wps - 21.43

        adverbs = sum(1 for w in words if len(w) > 2 and w.lower().endswith("ly"))
        passive_voice = len(
            re.findall(
                r"\b(?:am|is|are|was|were|be|been|being)\s+\w+(?:ed|en|t)\b",
                clean,
                flags=re.IGNORECASE,
            )
        )
        sentences = [s for s in re.split(r"[.!?]+", clean) if s.strip()]
        hard_to_read = sum(1 for s in sentences if len(s.split()) > 14)
        very_hard_to_read = sum(1 for s in sentences if len(s.split()) > 30)
        complex_words = sum(1 for w in words if _syllables(w) >= 3)

        return {
            "document_id": document_id,
            "section": section,
            "word_count": word_count,
            "character_count": character_count,
            "sentence_count": sentence_count,
            "syllables": syllables,
            "avg_words_per_sentence": round(wps, 1),
            "flesch_reading_ease": round(fre, 1),
            "flesch_kincaid_grade_level": round(fk, 1),
            "automated_readability_index": round(ari, 1),
            "flags": {
                "adverbs": adverbs,
                "passive_voice": passive_voice,
                "hard_to_read": hard_to_read,
                "very_hard_to_read": very_hard_to_read,
                "complex_words": complex_words,
            },
            "interpretation": {
                "flesch_reading_ease": self._fre_band(fre),
                "note": "Undergraduate-level prose; graduate statements usually target Plain English (60-69).",
            },
        }

    @tool
    def get_compliance_report(self, statement_id: str) -> dict:
        """Run the program-specific compliance checks for a statement.

        Args:
            statement_id: Statement to check.

        Returns:
            program_id, days_to_deadline, deadline_passed, checks, ready_to_submit.
        """
        stmt = self.config.statements.get(statement_id)
        if stmt is None:
            return self._error(404, "Statement not found.", "NOT_FOUND")
        return self._compliance_report_internal(stmt)

    @tool
    def get_word_count(self, document_id: str, section: str) -> dict:
        """Count words in the whole document or a prompt section.

        Args:
            document_id: Document to count.
            section: prompt_1, prompt_2, or whole_document.

        Returns:
            word_count, max_words, and within_limit.
        """
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._error(404, "Document not found.", "NOT_FOUND")
        stmt = self._statement_for_document(document_id)
        if stmt is None:
            return self._error(404, "Statement not found for document.", "NOT_FOUND")
        prompts = [p for p in self.config.prompts.values() if p.program_id == stmt.program_id]
        flat = _body_flat(doc.body)

        if section == "whole_document":
            words = len(flat.split())
            max_words = sum(p.max_words for p in prompts)
        elif section == "prompt_1":
            p1_start, p1_end, _, _ = self._prompt_bounds(doc)
            words = len(flat[p1_start:p1_end].split())
            p1 = next((p for p in prompts if p.prompt_id == "uw_p1"), None)
            max_words = p1.max_words if p1 is not None else 600
        elif section == "prompt_2":
            _, _, p2_start, p2_end = self._prompt_bounds(doc)
            words = len(flat[p2_start:p2_end].split())
            p2 = next((p for p in prompts if p.prompt_id == "uw_p2"), None)
            max_words = p2.max_words if p2 is not None else 600
        else:
            return self._error(400, f"Unknown section '{section}'.", "INVALID_ARGUMENT")

        return {"word_count": words, "max_words": max_words, "within_limit": words <= max_words}

    @tool
    def submit_statement(self, statement_id: str) -> dict:
        """Submit the statement, terminalizing the lifecycle.

        Args:
            statement_id: Statement to submit.

        Returns:
            statement_id, status, submitted_at, submitted_revision_id.
        """
        stmt = self.config.statements.get(statement_id)
        if stmt is None:
            return self._error(404, "Statement not found.", "NOT_FOUND")
        if stmt.status == "submitted":
            return self._error("STATEMENT_ALREADY_SUBMITTED", "The statement has already been submitted.")
        report = self._compliance_report_internal(stmt)
        if report["deadline_passed"]:
            program = self.config.programs[stmt.program_id]
            return self._error(
                "APPLICATION_DEADLINE_PASSED",
                f"The application deadline ({program.application_deadline}) has passed.",
            )
        if not report["ready_to_submit"]:
            return self._error("NOT_READY", self._not_ready_message(report))

        now = self._advance(1)
        doc = self.config.documents[stmt.document_id]
        stmt.status = "submitted"
        stmt.submitted_at = now
        stmt.updated_at = now
        return {
            "statement_id": stmt.statement_id,
            "status": "submitted",
            "submitted_at": now,
            "submitted_revision_id": doc.revision_id,
        }


DATABASE_SCHEMA = [
    Program,
    ProgramPrompt,
    User,
    Statement,
    FontSize,
    TextStyle,
    PageBreak,
    TextRun,
    ParagraphElement,
    ParagraphStyle,
    Paragraph,
    StructuralElement,
    Body,
    Header,
    DocumentStyle,
    CommentReply,
    Comment,
    SuggestionThread,
    Document,
    Revision,
    SourceDocument,
    SourceSection,
    SourceQuote,
    Counters,
    MainModel,
]

TOOL_CLASS = HCIPersonalStatementStudio
