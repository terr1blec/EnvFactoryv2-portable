"""AdmissionsOutreach — a Spring 2027 graduate admissions outreach environment.

The environment couples a faithful Gmail API v1 mailbox (send/reply/draft/thread/message)
with a faithful Calendly API v2 + Scheduling API booking layer (event types, available
times, invitees, scheduled events), plus a Program/Advisor shortlist tracker seeded with
real Spring 2027 admissions facts.
"""

import base64
import copy
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Fixed environment constants
# ---------------------------------------------------------------------------
CURRENT_TIME = "2026-08-20T12:00:00Z"
APPLICANT_EMAIL = "applicant@example.com"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SYSTEM_LABELS = ["INBOX", "SENT", "DRAFT", "UNREAD", "IMPORTANT", "SPAM", "TRASH", "STARRED"]


# ---------------------------------------------------------------------------
# Module-level deterministic helpers
# ---------------------------------------------------------------------------
def _b64(text: str) -> str:
    """Base64url-encode a UTF-8 string."""
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


def _parse_utc(iso) -> datetime:
    """Parse a UTC ISO-8601 string into a tz-aware datetime."""
    if not isinstance(iso, str):
        raise ValueError("Invalid ISO-8601 string")
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def _format_utc(dt: datetime) -> str:
    """Format a datetime as UTC ISO-8601 with trailing Z."""
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _shift_iso(iso: str, days: int = 0, hours: int = 0) -> str:
    """Shift an ISO-8601 UTC string by days/hours, returning UTC ISO-8601."""
    dt = _parse_utc(iso) + timedelta(days=days, hours=hours)
    return _format_utc(dt)


def _epoch_ms(iso: str) -> str:
    """Epoch milliseconds (as a string) for an ISO-8601 UTC string."""
    return str(int(_parse_utc(iso).timestamp() * 1000))


def _rfc2822_date(iso: str) -> str:
    """RFC 2822 date header from an ISO-8601 UTC string."""
    return _parse_utc(iso).strftime("%a, %d %b %Y %H:%M:%S +0000")


def _to_tz_offset(iso: str, tz_name: str) -> str:
    """Convert a UTC ISO string to an ISO string with the given IANA offset."""
    dt = _parse_utc(iso)
    try:
        local = dt.astimezone(ZoneInfo(tz_name))
    except Exception:
        local = dt.astimezone(ZoneInfo("America/New_York"))
    return local.isoformat()


def _valid_tz(tz_name: str) -> bool:
    try:
        ZoneInfo(tz_name)
        return True
    except Exception:
        return False


def _today_date() -> date:
    return _parse_utc(CURRENT_TIME).date()


def _make_message_dict(
    current_time: str,
    id: str,
    thread_id: Optional[str],
    label_ids: List[str],
    from_email: str,
    from_name: str,
    to_email: str,
    subject: str,
    body_text: str,
    body_html: Optional[str] = None,
    references: Optional[List[str]] = None,
    in_reply_to: Optional[str] = None,
    internal_date: Optional[str] = None,
    history_id: Optional[str] = None,
    cc: Optional[List[str]] = None,
    bcc: Optional[List[str]] = None,
) -> dict:
    """Build a Gmail Message resource dict (used by sends, drafts, and seeds)."""
    references = references or []
    cc = cc or []
    bcc = bcc or []
    headers = [
        {"name": "From", "value": f"{from_name} <{from_email}>" if from_name else from_email},
        {"name": "To", "value": to_email},
        {"name": "Subject", "value": subject},
        {"name": "Date", "value": _rfc2822_date(current_time)},
    ]
    if cc:
        headers.append({"name": "Cc", "value": ", ".join(cc)})
    if bcc:
        headers.append({"name": "Bcc", "value": ", ".join(bcc)})
    if in_reply_to:
        headers.append({"name": "In-Reply-To", "value": in_reply_to})
    if references:
        ref_value = references if isinstance(references, str) else " ".join(references)
        headers.append({"name": "References", "value": ref_value})
    if body_html:
        payload = {
            "partId": "",
            "mimeType": "multipart/alternative",
            "filename": "",
            "headers": headers,
            "body": {"attachmentId": None, "size": 0},
            "parts": [
                {
                    "partId": "0",
                    "mimeType": "text/plain",
                    "filename": "",
                    "headers": [],
                    "body": {"attachmentId": None, "size": len(body_text), "data": _b64(body_text)},
                },
                {
                    "partId": "1",
                    "mimeType": "text/html",
                    "filename": "",
                    "headers": [],
                    "body": {"attachmentId": None, "size": len(body_html), "data": _b64(body_html)},
                },
            ],
        }
    else:
        payload = {
            "partId": "",
            "mimeType": "text/plain",
            "filename": "",
            "headers": headers,
            "body": {"attachmentId": None, "size": len(body_text), "data": _b64(body_text)},
            "parts": [],
        }
    raw_text = f"From: {from_email}\r\nTo: {to_email}\r\nSubject: {subject}\r\n\r\n{body_text}"
    return {
        "id": id,
        "threadId": thread_id,
        "labelIds": label_ids,
        "snippet": (body_text or "")[:100],
        "historyId": history_id,
        "internalDate": internal_date,
        "payload": payload,
        "sizeEstimate": 120 + len(body_text or "") + len(body_html or ""),
        "raw": _b64(raw_text),
    }


# ---------------------------------------------------------------------------
# Pydantic v2 database schema
# ---------------------------------------------------------------------------
class Header(BaseModel):
    """A Gmail message header {name, value}."""
    name: str = Field(..., description="Header name")
    value: str = Field(..., description="Header value")


class Body(BaseModel):
    """A Gmail message part body resource."""
    attachmentId: Optional[str] = Field(default=None, description="Attachment ID if this body is an attachment")
    size: int = Field(default=0, ge=0, description="Body size in bytes")
    data: Optional[str] = Field(default=None, description="Base64url-encoded body content")


class MessagePart(BaseModel):
    """A Gmail MessagePart resource (headers, body, nested parts)."""
    partId: str = Field(default="", description="Part ID")
    mimeType: str = Field(default="text/plain", description="MIME type of the part")
    filename: str = Field(default="", description="Filename if the part is an attachment")
    headers: List[Header] = Field(default=[], description="Message headers on this part")
    body: Body = Field(default_factory=Body, description="Part body resource")
    parts: List["MessagePart"] = Field(default=[], description="Nested parts")


MessagePart.model_rebuild()


class Message(BaseModel):
    """A Gmail API v1 Message resource."""
    id: str = Field(..., description="Gmail message ID")
    threadId: Optional[str] = Field(default=None, description="Gmail thread ID this message belongs to")
    labelIds: List[str] = Field(default=[], description="System/user label IDs such as INBOX, SENT, DRAFT, UNREAD, Admissions")
    snippet: str = Field(default="", description="Short text extract of the message body")
    historyId: Optional[str] = Field(default=None, description="Mailbox history marker")
    internalDate: Optional[str] = Field(default=None, description="Epoch milliseconds as a string")
    payload: MessagePart = Field(default_factory=MessagePart, description="Message payload (MessagePart)")
    sizeEstimate: int = Field(default=0, ge=0, description="Estimated total size in bytes")
    raw: Optional[str] = Field(default=None, description="Base64url-encoded RFC 2822 message when format=raw")


class Thread(BaseModel):
    """A Gmail API v1 Thread resource."""
    id: str = Field(..., description="Gmail thread ID")
    snippet: str = Field(default="", description="Short text extract of the thread")
    historyId: Optional[str] = Field(default=None, description="Mailbox history marker")
    messages: List[Message] = Field(default=[], description="Messages in the thread")


class Draft(BaseModel):
    """A Gmail API v1 Draft resource."""
    id: str = Field(..., description="Gmail draft ID")
    message: Message = Field(..., description="The draft Message resource")


class Label(BaseModel):
    """A Gmail label (system or user)."""
    id: str = Field(..., description="Label ID, e.g. INBOX, SENT, DRAFT, UNREAD, Admissions")
    name: str = Field(..., description="Display label name")
    type: str = Field(..., description="system or user")


class Advisor(BaseModel):
    """An admissions contact mailbox or named advisor."""
    id: str = Field(..., description="Stable environment ID, e.g. adv_grs_bu")
    name: str = Field(..., description="Display name")
    title: str = Field(..., description="Role or office title")
    email: str = Field(..., description="Verified admissions mailbox")
    institution: str = Field(..., description="University or school")
    phone: Optional[str] = Field(default=None, description="Contact phone")
    timezone: str = Field(default="America/New_York", description="IANA timezone")
    scheduling_url: Optional[str] = Field(default=None, description="Calendly profile or event scheduling URL")
    office_hours: str = Field(default="Mon-Fri 09:00-16:30", description="Scheduling hours")


class Program(BaseModel):
    """A shortlisted graduate program for the Spring 2027 term."""
    id: str = Field(..., description="Stable environment ID, e.g. prg_01")
    name: str = Field(..., description="Program display name")
    institution: str = Field(..., description="University")
    school: str = Field(..., description="School or graduate unit")
    term: str = Field(default="spring_2027", description="Fixed application term")
    delivery: str = Field(..., description="Modality: on_campus, online, or hybrid")
    deadline_priority: Optional[str] = Field(default=None, description="Priority deadline, YYYY-MM-DD")
    deadline_main: Optional[str] = Field(default=None, description="Main deadline, YYYY-MM-DD")
    deadline_final: str = Field(..., description="Final deadline, YYYY-MM-DD")
    decision_priority: Optional[str] = Field(default=None, description="Priority-round decision date, YYYY-MM-DD")
    decision_regular: Optional[str] = Field(default=None, description="Regular-round decision date, YYYY-MM-DD")
    decision_final: Optional[str] = Field(default=None, description="Final decision date, YYYY-MM-DD")
    gre_required: bool = Field(default=False, description="Whether the program requires GRE")
    prerequisites: List[str] = Field(default=[], description="Seeded prerequisites")
    transcript_requirements: List[str] = Field(default=[], description="Seeded transcript rules")
    english_proficiency: List[str] = Field(default=[], description="Seeded English proficiency minimums")
    advisor_id: str = Field(..., description="Foreign key to the Advisor handling outreach")
    status: str = Field(default="shortlisted", description="Lifecycle state: shortlisted, contacted, awaiting_reply, confirmed, info_session_scheduled, or withdrawn")
    deadline_confirmed: bool = Field(default=False, description="Deadline confirmed via advisor correspondence")
    prerequisites_confirmed: bool = Field(default=False, description="Prerequisites confirmed via advisor correspondence")
    transcripts_confirmed: bool = Field(default=False, description="Transcript rules confirmed via advisor correspondence")
    confirmed_at: Optional[str] = Field(default=None, description="Timestamp when all three confirmation flags became true")
    info_session_event_uri: Optional[str] = Field(default=None, description="Calendly scheduled-event URI for the booked info session")
    thread_ids: List[str] = Field(default=[], description="Gmail thread IDs linked to this program's correspondence")
    notes: str = Field(default="", description="Free-text notes")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")


class Profile(BaseModel):
    """Calendly EventType profile object."""
    name: str = Field(..., description="Profile name")
    type: str = Field(default="User", description="Profile type")
    owner: str = Field(..., description="Owner user URI")


class EventType(BaseModel):
    """A Calendly EventType resource."""
    uri: str = Field(..., description="Calendly API event-type URI")
    name: str = Field(..., description="Display name")
    active: bool = Field(default=True, description="Whether the event type is bookable")
    booking_method: str = Field(default="instant", description="Booking method")
    color: str = Field(default="#0066FF", description="Calendar color hex code")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")
    description_html: str = Field(default="", description="HTML description of the event type")
    duration: int = Field(..., ge=1, description="Duration in minutes")
    internal_note: str = Field(default="", description="Internal note on the event type")
    kind: str = Field(default="solo", description="Event type kind")
    pooling_type: Optional[str] = Field(default=None, description="Pooling type; null for solo event types")
    profile: Profile = Field(..., description="Profile object with name, type, and owner")
    scheduling_url: str = Field(..., description="Public Calendly scheduling URL")
    slug: str = Field(..., description="Calendly slug")
    type: str = Field(default="StandardEventType", description="Event type discriminator")


class InviteesCounter(BaseModel):
    """Calendly scheduled-event invitees counter."""
    active: int = Field(default=0, ge=0, description="Active invitees")
    limit: int = Field(default=1, ge=0, description="Invitee limit")
    total: int = Field(default=0, ge=0, description="Total invitees")


class ZoomLocation(BaseModel):
    """Calendly scheduled-event location object."""
    type: str = Field(default="zoom", description="Location type")
    join_url: Optional[str] = Field(default=None, description="Zoom join URL")


class Tracking(BaseModel):
    """Calendly tracking fields (UTM parameters)."""
    utm_campaign: Optional[str] = Field(default=None, description="UTM campaign")
    utm_source: Optional[str] = Field(default=None, description="UTM source")
    utm_medium: Optional[str] = Field(default=None, description="UTM medium")
    utm_content: Optional[str] = Field(default=None, description="UTM content")
    utm_term: Optional[str] = Field(default=None, description="UTM term")


class ScheduledEvent(BaseModel):
    """A Calendly ScheduledEvent resource."""
    uri: str = Field(..., description="Calendly scheduled-event URI")
    status: str = Field(default="active", description="active or canceled")
    name: str = Field(..., description="Event display name")
    start_time: str = Field(..., description="UTC ISO-8601 start time")
    end_time: str = Field(..., description="UTC ISO-8601 end time")
    event_type: str = Field(..., description="URI of the booked event type")
    invitees_counter: InviteesCounter = Field(default_factory=InviteesCounter, description="Invitee counts")
    location: ZoomLocation = Field(default_factory=ZoomLocation, description="Location object")
    tracking: Tracking = Field(default_factory=Tracking, description="Tracking fields")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")


class QuestionAnswer(BaseModel):
    """A Calendly scheduling question/answer item."""
    question: str = Field(..., description="Question")
    answer: str = Field(..., description="Answer")
    position: int = Field(..., ge=0, description="Position")


class Invitee(BaseModel):
    """A Calendly Invitee resource."""
    uri: str = Field(..., description="Calendly invitee URI")
    cancel_url: str = Field(..., description="Cancellation URL")
    created_at: str = Field(..., description="Creation timestamp")
    email: str = Field(..., description="Invitee email")
    event: str = Field(..., description="Scheduled-event URI")
    name: str = Field(..., description="Invitee name")
    new_invitee: Optional[str] = Field(default=None, description="Rescheduled-from reference")
    old_invitee: Optional[str] = Field(default=None, description="Rescheduled-to reference")
    reschedule_url: str = Field(..., description="Rescheduling URL")
    status: str = Field(default="active", description="active or canceled")
    text_reminder_number: Optional[str] = Field(default=None, description="Text reminder phone number")
    timezone: str = Field(..., description="IANA timezone")
    tracking: Tracking = Field(default_factory=Tracking, description="Tracking fields")
    updated_at: str = Field(..., description="Last update timestamp")
    canceled: Optional[str] = Field(default=None, description="Cancellation timestamp")
    questions_and_answers: List[QuestionAnswer] = Field(default=[], description="Q&A from the Scheduling API")


class AvailableTime(BaseModel):
    """Calendly available-time response shape (not persisted)."""
    status: str = Field(default="available", description="Status")
    start_time: str = Field(..., description="UTC ISO-8601 start of the slot")
    invitee_start_time: str = Field(..., description="Start time expressed in the invitee's offset")
    invitee_scheduled: Optional[str] = Field(default=None, description="Null when not yet booked")
    location: Dict[str, str] = Field(default={"kind": "zoom_conference"}, description="Location object")


class CounterState(BaseModel):
    """Deterministic ID sequence counters."""
    program_seq: int = Field(default=15, ge=0, description="Next program sequence number")
    message_seq: int = Field(default=29, ge=0, description="Next message sequence number")
    thread_seq: int = Field(default=15, ge=0, description="Next thread sequence number")
    draft_seq: int = Field(default=0, ge=0, description="Next draft sequence number")
    history_seq: int = Field(default=1000029, ge=0, description="Next history sequence number")
    scheduled_seq: int = Field(default=0, ge=0, description="Next scheduled-event sequence number")
    invitee_seq: int = Field(default=0, ge=0, description="Next invitee sequence number")


# ---------------------------------------------------------------------------
# Seed data builders (deterministic)
# ---------------------------------------------------------------------------
def _build_advisors() -> Dict[str, dict]:
    rows = [
        ("adv_grs_bu", "GRS MA & MS Admissions Office", "Graduate Admissions Office", "grsmams@bu.edu", "Boston University", "617-353-2696", "America/New_York", "https://calendly.com/bu-grs-admissions"),
        ("adv_nyu_sps", "NYU SPS Office of Admissions", "Office of Admissions", "sps.admissions@nyu.edu", "NYU SPS", "212-998-7100", "America/New_York", "https://calendly.com/nyusps-admissions"),
        ("adv_nyu_docs", "NYU SPS Admissions Documents", "Document Processing", "spsdocuments@nyu.edu", "NYU SPS", None, "America/New_York", None),
        ("adv_nyu_fee", "NYU SPS Fee Waiver Desk", "Admissions Support", "sps.feewaiver@nyu.edu", "NYU SPS", None, "America/New_York", None),
        ("adv_ua_grad", "University of Arizona Graduate College", "Graduate Admissions & Degree Services", "gradadmissions@grad.arizona.edu", "U. Arizona", None, "America/New_York", None),
        ("adv_jordan", "Jordan Avery", "Graduate Admissions Advisor", "gradadvisor.cs@example-u.edu", "Example University", None, "America/New_York", "https://calendly.com/jordan-avery/info-session"),
        ("adv_priya", "Priya Raman", "Senior Admissions Counselor", "sps.raman@example-u.edu", "Example University", None, "America/New_York", "https://calendly.com/priya-raman"),
        ("adv_marcus", "Marcus Lee", "Program Coordinator, MS CS & AI", "cs-online@example-u.edu", "Example University", None, "America/New_York", "https://calendly.com/marcus-lee"),
        ("adv_sofia", "Sofia Alvarez", "International Admissions Specialist", "intl.grad@example-u.edu", "Example University", None, "America/New_York", "https://calendly.com/sofia-alvarez"),
        ("adv_david", "David Chen", "Director of Graduate Admissions", "graddean@example-u.edu", "Example University", None, "America/New_York", "https://calendly.com/david-chen"),
    ]
    return {
        aid: {
            "id": aid,
            "name": name,
            "title": title,
            "email": email,
            "institution": inst,
            "phone": phone,
            "timezone": tz,
            "scheduling_url": sched,
            "office_hours": "Mon-Fri 09:00-16:30",
        }
        for aid, name, title, email, inst, phone, tz, sched in rows
    }


def _build_labels() -> Dict[str, dict]:
    result = {}
    for lid in _SYSTEM_LABELS:
        result[lid] = {"id": lid, "name": lid, "type": "system"}
    for lid in ["Admissions", "Spring 2027", "Info Sessions", "Follow-up"]:
        result[lid] = {"id": lid, "name": lid, "type": "user"}
    return result


def _build_event_types(advisors: Dict[str, dict]) -> Dict[str, dict]:
    rows = [
        ("https://api.calendly.com/event_types/ET-ADM-30", "Graduate Admissions Info Session - 30 min", 30, "adv_grs_bu", "https://calendly.com/bu-grs-admissions/info-30", "info-30", "<p>30-minute info session</p>"),
        ("https://api.calendly.com/event_types/ET-ADM-15", "Ask an Admissions Advisor - 15 min", 15, "adv_nyu_sps", "https://calendly.com/nyusps-admissions/ask-15", "ask-15", "<p>15-minute Q&amp;A with an admissions advisor</p>"),
        ("https://api.calendly.com/event_types/ET-ADM-45", "Program Q&A - 45 min", 45, "adv_grs_bu", "https://calendly.com/bu-grs-admissions/qa-45", "qa-45", "<p>45-minute program Q&amp;A</p>"),
        ("https://api.calendly.com/event_types/ET-ADM-30R", "Application Requirements Consult - 30 min", 30, "adv_nyu_sps", "https://calendly.com/nyusps-admissions/req-30", "req-30", "<p>30-minute application requirements consult</p>"),
        ("https://api.calendly.com/event_types/ET-INT-30", "International Applicant Q&A - 30 min", 30, "adv_nyu_sps", "https://calendly.com/nyusps-admissions/intl-30", "intl-30", "<p>Q&amp;A for international applicants</p>"),
        ("https://api.calendly.com/event_types/ET-CSAI-45", "MS CS & AI (Online) Program Deep Dive - 45 min", 45, "adv_marcus", "https://calendly.com/marcus-lee/csai-45", "csai-45", "<p>Deep dive into the Online MS CS &amp; AI program</p>"),
        ("https://api.calendly.com/event_types/ET-ECON-30", "Economics MS Program Overview - 30 min", 30, "adv_grs_bu", "https://calendly.com/bu-grs-admissions/econ-30", "econ-30", "<p>Overview of the economics MS programs</p>"),
        ("https://api.calendly.com/event_types/ET-AID-30", "Financial Aid & Scholarships Info Session - 30 min", 30, "adv_nyu_sps", "https://calendly.com/nyusps-admissions/aid-30", "aid-30", "<p>Financial aid and scholarships info session</p>"),
        ("https://api.calendly.com/event_types/ET-PORT-20", "Portfolio Review Consult - 20 min", 20, "adv_nyu_sps", "https://calendly.com/nyusps-admissions/portfolio-20", "portfolio-20", "<p>20-minute portfolio review consult</p>"),
        ("https://api.calendly.com/event_types/ET-GA-15", "Guaranteed Admission Eligibility Chat - 15 min", 15, "adv_nyu_sps", "https://calendly.com/nyusps-admissions/ga-15", "ga-15", "<p>15-minute guaranteed admission eligibility chat</p>"),
    ]
    result = {}
    for uri, name, duration, advisor_id, sched_url, slug, desc in rows:
        advisor = advisors[advisor_id]
        result[uri] = {
            "uri": uri,
            "name": name,
            "active": True,
            "booking_method": "instant",
            "color": "#0066FF",
            "created_at": "2026-01-15T10:00:00Z",
            "updated_at": "2026-01-15T10:00:00Z",
            "description_html": desc,
            "duration": duration,
            "internal_note": "Use Zoom link",
            "kind": "solo",
            "pooling_type": None,
            "profile": {
                "name": advisor["name"],
                "type": "User",
                "owner": f"https://api.calendly.com/users/{advisor_id}",
            },
            "scheduling_url": sched_url,
            "slug": slug,
            "type": "StandardEventType",
        }
    return result


def _program_seed_data() -> List[dict]:
    bu_econ_prereq = ["Calculus I-II; intermediate microeconomics; statistics/econometrics (confirm with advisor)"]
    bu_cs_prereq = ["Bachelor's degree; programming proficiency; data structures & algorithms; discrete math (confirm with advisor)"]
    bu_tbd = ["To be confirmed with advisor"]
    nyu_prereq = ["Bachelor's degree from accredited institution (confirm with advisor)"]
    nyu_transcript = [
        "Unofficial transcripts accepted for review; official final transcripts must be sent directly by the institution "
        "(electronically via Parchment/E-Scripts/National Student Clearinghouse or registrar email); international applicants "
        "who completed more than half of a program abroad need a course-by-course evaluation from an approved agency, "
        "submitted directly by the agency."
    ]
    nyu_english = ["TOEFL iBT 100 (original)", "IELTS 7", "Duolingo 125", "PTE Academic 70", "Cambridge English C1 Academic or C2 Proficiency"]
    bu_decisions = {"decision_priority": None, "decision_regular": None, "decision_final": None}
    nyu_decisions = {"decision_priority": "2026-10-15", "decision_regular": "2026-11-15", "decision_final": "2026-12-20"}

    def row(name, delivery, priority, main, final, gre, prereq, transcript, english, advisor_id, decisions):
        d = {
            "name": name,
            "institution": "Boston University" if advisor_id == "adv_grs_bu" else "NYU SPS",
            "school": "Graduate School of Arts & Sciences" if advisor_id == "adv_grs_bu" else "School of Professional Studies",
            "delivery": delivery,
            "deadline_priority": priority,
            "deadline_main": main,
            "deadline_final": final,
            "gre_required": gre,
            "prerequisites": prereq,
            "transcript_requirements": transcript,
            "english_proficiency": english,
            "advisor_id": advisor_id,
        }
        d.update(decisions)
        return d

    return [
        row("MS in Applied Economics & Data Science", "on_campus", "2026-10-15", None, "2026-11-15", True, bu_econ_prereq, [], [], "adv_grs_bu", bu_decisions),
        row("MS in Economic Policy & Practice", "on_campus", "2026-10-15", None, "2026-11-15", True, bu_econ_prereq, [], [], "adv_grs_bu", bu_decisions),
        row("MS in Quantitative Economics", "on_campus", "2026-10-15", None, "2026-11-15", True, bu_econ_prereq, [], [], "adv_grs_bu", bu_decisions),
        row("MS in Computer Science & Artificial Intelligence (Online)", "online", "2026-10-01", "2026-11-15", "2027-01-01", False, bu_cs_prereq, [], [], "adv_grs_bu", bu_decisions),
        row("MA in History of Art & Architecture", "on_campus", "2026-10-15", None, "2026-11-15", False, bu_tbd, [], [], "adv_grs_bu", bu_decisions),
        row("MA in Preservation Studies", "on_campus", "2026-10-15", None, "2026-11-15", False, bu_tbd, [], [], "adv_grs_bu", bu_decisions),
        row("MS in Integrated Marketing", "hybrid", "2026-08-01", "2026-10-01", "2026-11-15", False, nyu_prereq, nyu_transcript, nyu_english, "adv_nyu_sps", nyu_decisions),
        row("MS in Management & Analytics", "hybrid", "2026-08-01", "2026-10-01", "2026-11-15", False, nyu_prereq, nyu_transcript, nyu_english, "adv_nyu_sps", nyu_decisions),
        row("MS in Project Management", "hybrid", "2026-08-01", "2026-10-01", "2026-11-15", False, nyu_prereq, nyu_transcript, nyu_english, "adv_nyu_sps", nyu_decisions),
        row("MS in Human Capital Analytics & Technology", "hybrid", "2026-08-01", "2026-10-01", "2026-11-15", False, nyu_prereq, nyu_transcript, nyu_english, "adv_nyu_sps", nyu_decisions),
        row("MS in Financial Planning", "on_campus", "2026-08-01", "2026-10-01", "2026-11-15", False, nyu_prereq, nyu_transcript, nyu_english, "adv_nyu_sps", nyu_decisions),
        row("MS in Real Estate", "on_campus", "2026-08-01", "2026-10-01", "2026-11-15", False, nyu_prereq, nyu_transcript, nyu_english, "adv_nyu_sps", nyu_decisions),
        row("MS in Publishing", "online", "2026-08-01", "2026-10-01", "2026-11-15", False, nyu_prereq, nyu_transcript, nyu_english, "adv_nyu_sps", nyu_decisions),
        row("MS in Public Relations & Corporate Communication", "hybrid", "2026-08-01", "2026-10-01", "2026-11-15", False, nyu_prereq, nyu_transcript, nyu_english, "adv_nyu_sps", nyu_decisions),
    ]


def _advisor_reply_text(pd: dict) -> str:
    """Deterministic seeded advisor reply containing deadline/prerequisite/transcript facts."""
    lines = [
        f"Dear applicant, Thank you for your interest in the {pd['name']} at {pd['institution']}.",
        f"For Spring 2027, the priority deadline is {pd['deadline_priority']}." if pd.get("deadline_priority") else None,
        f"The main deadline is {pd['deadline_main']}." if pd.get("deadline_main") else None,
        f"The final deadline is {pd['deadline_final']}.",
        "The GRE is required." if pd.get("gre_required") else "No GRE is required.",
        "Prerequisites include: " + "; ".join(pd["prerequisites"]) + "." if pd.get("prerequisites") else "Prerequisites are to be confirmed with the advisor.",
        "Transcript requirements: " + (pd["transcript_requirements"][0] if pd.get("transcript_requirements") else "official transcripts must be sent directly by the institution; unofficial transcripts are accepted for review."),
        "English proficiency minimums: " + "; ".join(pd["english_proficiency"]) + "." if pd.get("english_proficiency") else None,
        "Please let us know if you have further questions. Best regards, Admissions Office",
    ]
    return " ".join(x for x in lines if x)


def _build_availability(event_types: Dict[str, dict]) -> Dict[str, List[str]]:
    """Seed Mon-Fri 09:00-16:30 (advisor local) slots per event type."""
    tz = ZoneInfo("America/New_York")
    utc = ZoneInfo("UTC")
    start = date(2026, 8, 21)
    end = date(2026, 9, 30)
    result = {}
    for uri, et in event_types.items():
        duration = et["duration"]
        slots = []
        d = start
        while d <= end:
            if d.weekday() < 5:
                minute = 9 * 60
                last_start = 16 * 60 + 30 - duration
                while minute <= last_start:
                    local_dt = datetime(d.year, d.month, d.day, minute // 60, minute % 60, tzinfo=tz)
                    slots.append(local_dt.astimezone(utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
                    minute += 30
            d += timedelta(days=1)
        result[uri] = slots
    return result


def _build_seed() -> dict:
    advisors = _build_advisors()
    labels = _build_labels()
    event_types = _build_event_types(advisors)
    programs: Dict[str, dict] = {}
    messages: Dict[str, dict] = {}
    threads: Dict[str, dict] = {}
    msg_seq = 1
    hist = 1000001

    for i, pd in enumerate(_program_seed_data(), start=1):
        pid = f"prg_{i:02d}"
        tid = f"thread_{i:04d}"
        mid_out = f"msg_{msg_seq:04d}"
        msg_seq += 1
        mid_in = f"msg_{msg_seq:04d}"
        msg_seq += 1
        hist_out = str(hist)
        hist += 1
        hist_in = str(hist)
        hist += 1

        advisor = advisors[pd["advisor_id"]]
        subject = f"Spring 2027 application questions - {pd['name']}"
        out_text = f"I am applying for Spring 2027 and would like to confirm the application requirements for the {pd['name']}."
        reply_text = _advisor_reply_text(pd)

        out_msg = _make_message_dict(
            CURRENT_TIME,
            id=mid_out,
            thread_id=tid,
            label_ids=["SENT", "Admissions"],
            from_email=APPLICANT_EMAIL,
            from_name="Applicant",
            to_email=advisor["email"],
            subject=subject,
            body_text=out_text,
            body_html=None,
            references=[],
            in_reply_to=None,
            internal_date=_epoch_ms(_shift_iso(CURRENT_TIME, days=-1)),
            history_id=hist_out,
        )
        reply_msg = _make_message_dict(
            CURRENT_TIME,
            id=mid_in,
            thread_id=tid,
            label_ids=["INBOX", "UNREAD", "Admissions"],
            from_email=advisor["email"],
            from_name=advisor["name"],
            to_email=APPLICANT_EMAIL,
            subject="Re: " + subject,
            body_text=reply_text,
            body_html=None,
            references=[f"<{mid_out}@mail.gmail.com>"],
            in_reply_to=f"<{mid_out}@mail.gmail.com>",
            internal_date=_epoch_ms(_shift_iso(CURRENT_TIME, hours=-1)),
            history_id=hist_in,
        )

        threads[tid] = {"id": tid, "snippet": reply_text[:100], "historyId": hist_in, "messages": [out_msg, reply_msg]}
        messages[mid_out] = out_msg
        messages[mid_in] = reply_msg

        programs[pid] = {
            "id": pid,
            "name": pd["name"],
            "institution": pd["institution"],
            "school": pd["school"],
            "term": "spring_2027",
            "delivery": pd["delivery"],
            "deadline_priority": pd.get("deadline_priority"),
            "deadline_main": pd.get("deadline_main"),
            "deadline_final": pd["deadline_final"],
            "decision_priority": pd.get("decision_priority"),
            "decision_regular": pd.get("decision_regular"),
            "decision_final": pd.get("decision_final"),
            "gre_required": pd.get("gre_required", False),
            "prerequisites": list(pd.get("prerequisites") or []),
            "transcript_requirements": list(pd.get("transcript_requirements") or []),
            "english_proficiency": list(pd.get("english_proficiency") or []),
            "advisor_id": pd["advisor_id"],
            "status": "awaiting_reply",
            "deadline_confirmed": False,
            "prerequisites_confirmed": False,
            "transcripts_confirmed": False,
            "confirmed_at": None,
            "info_session_event_uri": None,
            "thread_ids": [tid],
            "notes": "",
            "created_at": CURRENT_TIME,
            "updated_at": CURRENT_TIME,
        }

    return {
        "programs": programs,
        "advisors": advisors,
        "labels": labels,
        "event_types": event_types,
        "messages": messages,
        "threads": threads,
        "availability": _build_availability(event_types),
        "counters": {
            "program_seq": len(programs) + 1,
            "message_seq": msg_seq,
            "thread_seq": len(threads) + 1,
            "draft_seq": 0,
            "history_seq": hist,
            "scheduled_seq": 0,
            "invitee_seq": 0,
        },
    }


_SEED = _build_seed()


class AdmissionsOutreachScenario(BaseModel):
    """Top-level scenario model holding the complete environment state."""
    current_time: str = Field(default=CURRENT_TIME, description="Current time as an ISO-8601 string")
    applicant_email: str = Field(default=APPLICANT_EMAIL, description="Applicant mailbox address")
    blocked_emails: List[str] = Field(default=[], description="Policy-blocked recipient addresses (403)")
    programs: Dict[str, Program] = Field(default_factory=lambda: {k: Program(**v) for k, v in _SEED["programs"].items()}, description="Programs keyed by program ID")
    advisors: Dict[str, Advisor] = Field(default_factory=lambda: {k: Advisor(**v) for k, v in _SEED["advisors"].items()}, description="Advisors keyed by advisor ID")
    labels: Dict[str, Label] = Field(default_factory=lambda: {k: Label(**v) for k, v in _SEED["labels"].items()}, description="Gmail labels keyed by label ID")
    messages: Dict[str, Message] = Field(default_factory=lambda: {k: Message(**v) for k, v in _SEED["messages"].items()}, description="Gmail messages keyed by message ID")
    threads: Dict[str, Thread] = Field(default_factory=lambda: {k: Thread(**v) for k, v in _SEED["threads"].items()}, description="Gmail threads keyed by thread ID")
    drafts: Dict[str, Draft] = Field(default={}, description="Gmail drafts keyed by draft ID")
    event_types: Dict[str, EventType] = Field(default_factory=lambda: {k: EventType(**v) for k, v in _SEED["event_types"].items()}, description="Calendly event types keyed by URI")
    scheduled_events: Dict[str, ScheduledEvent] = Field(default={}, description="Calendly scheduled events keyed by URI")
    invitees: Dict[str, Invitee] = Field(default={}, description="Calendly invitees keyed by URI")
    availability: Dict[str, List[str]] = Field(default_factory=lambda: dict(_SEED["availability"]), description="Available UTC slot start times keyed by event-type URI")
    counters: CounterState = Field(default_factory=lambda: CounterState(**_SEED["counters"]), description="Deterministic ID sequence counters")


DATABASE_SCHEMA = [
    Header,
    Body,
    MessagePart,
    Message,
    Thread,
    Draft,
    Label,
    Advisor,
    Program,
    Profile,
    EventType,
    InviteesCounter,
    ZoomLocation,
    Tracking,
    ScheduledEvent,
    QuestionAnswer,
    Invitee,
    AvailableTime,
    CounterState,
    AdmissionsOutreachScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class AdmissionsOutreach:
    """Spring 2027 graduate admissions outreach environment (Gmail + Calendly)."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = AdmissionsOutreachScenario(**config)

    # -- helpers ------------------------------------------------------------
    def _refusal(self, code: int, message: str) -> dict:
        return {"error": {"code": code, "message": message}}

    def _validation(self, message: str) -> dict:
        return {"title": "Validation Error", "message": message}

    def _valid_email(self, addr) -> bool:
        if not isinstance(addr, str):
            return False
        return bool(_EMAIL_RE.match(addr))

    def _extract_email(self, value: str) -> str:
        if not value:
            return ""
        m = re.search(r"<([^>]+)>", value)
        return m.group(1) if m else value.strip()

    def _header(self, msg, name: str) -> Optional[str]:
        for h in msg.payload.headers:
            if h.name.lower() == name.lower():
                return h.value
        return None

    def _message_text(self, msg) -> str:
        texts = []

        def walk(part):
            if part.mimeType == "text/plain" and part.body and part.body.data:
                try:
                    texts.append(base64.urlsafe_b64decode(part.body.data.encode("ascii")).decode("utf-8", "ignore"))
                except Exception:
                    pass
            for sub in part.parts or []:
                walk(sub)

        walk(msg.payload)
        if texts:
            return " ".join(texts)
        return msg.snippet or ""

    def _message_html(self, msg) -> Optional[str]:
        texts = []

        def walk(part):
            if part.mimeType == "text/html" and part.body and part.body.data:
                try:
                    texts.append(base64.urlsafe_b64decode(part.body.data.encode("ascii")).decode("utf-8", "ignore"))
                except Exception:
                    pass
            for sub in part.parts or []:
                walk(sub)

        walk(msg.payload)
        return " ".join(texts) if texts else None

    def _current_epoch_ms(self) -> str:
        return _epoch_ms(self.config.current_time)

    def _next_program_id(self) -> str:
        seq = self.config.counters.program_seq
        self.config.counters.program_seq += 1
        return f"prg_{seq:02d}"

    def _next_message_id(self) -> str:
        seq = self.config.counters.message_seq
        self.config.counters.message_seq += 1
        return f"msg_{seq:04d}"

    def _next_thread_id(self) -> str:
        seq = self.config.counters.thread_seq
        self.config.counters.thread_seq += 1
        return f"thread_{seq:04d}"

    def _next_draft_id(self) -> str:
        seq = self.config.counters.draft_seq
        self.config.counters.draft_seq += 1
        return f"draft_{seq}"

    def _next_history_id(self) -> str:
        seq = self.config.counters.history_seq
        self.config.counters.history_seq += 1
        return str(seq)

    def _next_scheduled_id(self) -> str:
        seq = self.config.counters.scheduled_seq
        self.config.counters.scheduled_seq += 1
        return f"se_{seq:04d}"

    def _next_invitee_id(self) -> str:
        seq = self.config.counters.invitee_seq
        self.config.counters.invitee_seq += 1
        return f"inv_{seq:04d}"

    def _canonical_labels(self, labels: List[str]) -> List[str]:
        system = [l for l in _SYSTEM_LABELS if l in labels]
        user = sorted(l for l in labels if l not in _SYSTEM_LABELS)
        return system + user

    def _owner_advisor_id(self, event_type_uri: str) -> Optional[str]:
        et = self.config.event_types.get(event_type_uri)
        if not et:
            return None
        return et.profile.owner.rstrip("/").split("/")[-1]

    def _owner_timezone(self, event_type_uri: str) -> str:
        owner = self._owner_advisor_id(event_type_uri)
        advisor = self.config.advisors.get(owner) if owner else None
        return advisor.timezone if advisor else "America/New_York"

    def _is_from_applicant(self, msg) -> bool:
        frm = self._header(msg, "From") or ""
        return APPLICANT_EMAIL.lower() in frm.lower()

    def _is_from_advisor(self, msg, advisor_email: str) -> bool:
        frm = self._header(msg, "From") or ""
        return advisor_email.lower() in frm.lower()

    def _evidence_present(self, program: Program, keyword: str) -> bool:
        advisor = self.config.advisors.get(program.advisor_id)
        if not advisor:
            return False
        for tid in program.thread_ids:
            thread = self.config.threads.get(tid)
            if not thread:
                continue
            for msg in thread.messages:
                if self._is_from_advisor(msg, advisor.email):
                    text = self._message_text(msg).lower()
                    if keyword in text:
                        return True
        return False

    def _link_thread(self, thread_id: str) -> None:
        """Link a thread to matching Program(s) and advance lifecycle states (G1/G2)."""
        thread = self.config.threads.get(thread_id)
        if not thread:
            return
        subjects = []
        from_to = []
        for msg in thread.messages:
            subjects.append(self._header(msg, "Subject") or "")
            from_to.append((self._header(msg, "From") or "", self._header(msg, "To") or ""))
        for advisor in self.config.advisors.values():
            in_thread = any(
                advisor.email.lower() in frm.lower() or advisor.email.lower() in to.lower()
                for frm, to in from_to
            )
            if not in_thread:
                continue
            advisor_programs = [p for p in self.config.programs.values() if p.advisor_id == advisor.id]
            for program in advisor_programs:
                matched = any(program.name.lower() in s.lower() for s in subjects)
                if not matched and len(advisor_programs) == 1:
                    matched = True
                if not matched:
                    continue
                if thread_id not in program.thread_ids:
                    program.thread_ids.append(thread_id)
                    program.updated_at = self.config.current_time
                has_outbound = any(
                    self._is_from_applicant(msg) and advisor.email.lower() in (self._header(msg, "To") or "").lower()
                    for msg in thread.messages
                )
                has_inbound = any(self._is_from_advisor(msg, advisor.email) for msg in thread.messages)
                incomplete = not (program.deadline_confirmed and program.prerequisites_confirmed and program.transcripts_confirmed)
                if program.status == "shortlisted" and has_outbound:
                    program.status = "contacted"
                    program.updated_at = self.config.current_time
                if has_inbound and incomplete and program.status in ("shortlisted", "contacted"):
                    program.status = "awaiting_reply"
                    program.updated_at = self.config.current_time

    def _message_view(self, msg: Message, format: str = "full", metadata_headers: Optional[List[str]] = None) -> dict:
        metadata_headers = metadata_headers or []
        if format == "minimal":
            return {"id": msg.id, "threadId": msg.threadId, "labelIds": list(msg.labelIds)}
        if format == "raw":
            return {
                "id": msg.id,
                "threadId": msg.threadId,
                "labelIds": list(msg.labelIds),
                "internalDate": msg.internalDate,
                "sizeEstimate": msg.sizeEstimate,
                "raw": msg.raw,
            }
        if format == "metadata":
            headers = []
            for h in msg.payload.headers:
                if not metadata_headers or h.name in metadata_headers:
                    headers.append({"name": h.name, "value": h.value})
            return {
                "id": msg.id,
                "threadId": msg.threadId,
                "labelIds": list(msg.labelIds),
                "payload": {
                    "partId": msg.payload.partId,
                    "mimeType": msg.payload.mimeType,
                    "filename": msg.payload.filename,
                    "headers": headers,
                },
            }
        return msg.model_dump()

    def _thread_latest_ts(self, thread: Thread) -> int:
        ts = -1
        for m in thread.messages:
            if m.internalDate:
                try:
                    ts = max(ts, int(m.internalDate))
                except ValueError:
                    pass
        return ts

    def _match_message_q(self, msg: Message, q: Optional[str]) -> bool:
        if not q:
            return True
        terms = q.split()
        for term in terms:
            lower = term.lower()
            if lower.startswith("from:"):
                val = lower[5:]
                if val and val not in (self._header(msg, "From") or "").lower():
                    return False
            elif lower.startswith("to:"):
                val = lower[3:]
                if val and val not in (self._header(msg, "To") or "").lower():
                    return False
            elif lower.startswith("subject:"):
                val = lower[8:]
                if val and val not in (self._header(msg, "Subject") or "").lower():
                    return False
            elif lower == "is:unread":
                if "UNREAD" not in msg.labelIds:
                    return False
            elif lower == "is:read":
                if "UNREAD" in msg.labelIds:
                    return False
            elif lower == "is:sent":
                if "SENT" not in msg.labelIds:
                    return False
            elif lower == "is:draft":
                if "DRAFT" not in msg.labelIds:
                    return False
            elif lower.startswith("label:"):
                val = lower[6:]
                found = False
                for lab in self.config.labels.values():
                    if (lab.id == val or lab.name.lower() == val) and lab.id in msg.labelIds:
                        found = True
                        break
                if not found:
                    return False
            elif lower.startswith("newer_than:"):
                if not self._within_days(msg, lower[11:], newer=True):
                    return False
            elif lower.startswith("older_than:"):
                if not self._within_days(msg, lower[10:], newer=False):
                    return False
            else:
                text = self._message_text(msg).lower() + " " + (self._header(msg, "Subject") or "").lower()
                if term.lower() not in text:
                    return False
        return True

    def _within_days(self, msg: Message, val: str, newer: bool) -> bool:
        if not val.endswith("d"):
            return False
        try:
            days = int(val[:-1])
        except ValueError:
            return False
        if not msg.internalDate:
            return False
        try:
            msg_ms = int(msg.internalDate)
        except ValueError:
            return False
        now_ms = int(_epoch_ms(self.config.current_time))
        if newer:
            return msg_ms >= now_ms - days * 86400000
        return msg_ms <= now_ms - days * 86400000

    def _thread_matches(self, thread: Thread, q: Optional[str], label_ids: List[str]) -> bool:
        if not thread.messages:
            return False
        if label_ids:
            all_labels = set()
            for m in thread.messages:
                all_labels.update(m.labelIds)
            for lab in label_ids:
                if lab not in all_labels:
                    return False
        if q:
            return any(self._match_message_q(m, q) for m in thread.messages)
        return True

    def _paginated_response(self, items: list, max_results: int, page_token: Optional[str], key: str) -> dict:
        total = len(items)
        offset = 0
        if page_token is not None:
            try:
                offset = int(page_token)
            except (TypeError, ValueError):
                return self._refusal(422, "Invalid page_token")
            if offset < 0:
                return self._refusal(422, "Invalid page_token")
        page = items[offset:offset + max_results]
        next_token = str(offset + max_results) if offset + max_results < total else None
        return {key: page, "next_page_token": next_token, "result_size_estimate": total}

    def _validate_deadlines(self, priority, main, final) -> Optional[dict]:
        """Return a refusal dict if the ordering is violated, else None."""
        try:
            pr = date.fromisoformat(priority) if priority is not None else None
            ma = date.fromisoformat(main) if main is not None else None
            fi = date.fromisoformat(final) if final is not None else None
        except (ValueError, TypeError):
            return self._refusal(422, "Deadlines must be YYYY-MM-DD")
        if pr and ma and pr > ma:
            return self._refusal(422, "deadline_priority must be on or before deadline_main")
        if ma and fi and ma > fi:
            return self._refusal(422, "deadline_main must be on or before deadline_final")
        if pr and fi and pr > fi:
            return self._refusal(422, "deadline_priority must be on or before deadline_final")
        return None

    # -- Programs & advisors -------------------------------------------------
    @tool
    def add_program(
        self,
        name: str = None,
        institution: str = None,
        school: str = None,
        delivery: str = None,
        deadline_priority: Optional[str] = None,
        deadline_main: Optional[str] = None,
        deadline_final: str = None,
        gre_required: bool = False,
        prerequisites: Optional[List[str]] = None,
        transcript_requirements: Optional[List[str]] = None,
        advisor_id: str = None,
        notes: str = "",
    ) -> dict:
        """Add a shortlisted Program for the Spring 2027 term.

        Args:
            name: Program name.
            institution: University name.
            school: School or graduate unit.
            delivery: on_campus, online, or hybrid.
            deadline_priority: Priority deadline YYYY-MM-DD.
            deadline_main: Main deadline YYYY-MM-DD.
            deadline_final: Final deadline YYYY-MM-DD (required).
            gre_required: Whether GRE is required.
            prerequisites: Prerequisite notes; defaults to "To be confirmed with advisor".
            transcript_requirements: Transcript requirement notes.
            advisor_id: FK to an existing Advisor.
            notes: Free text notes.

        Returns:
            The created Program, or a 404/409/422 refusal.
        """
        if advisor_id not in self.config.advisors:
            return self._refusal(404, "Advisor not found")
        for fname, fval in [("name", name), ("institution", institution), ("school", school), ("delivery", delivery)]:
            if not isinstance(fval, str) or not fval:
                return self._refusal(422, f"{fname} must be a non-empty string")
        if not isinstance(deadline_final, str) or not deadline_final:
            return self._refusal(422, "deadline_final is required")
        if prerequisites is not None and not isinstance(prerequisites, list):
            return self._refusal(422, "prerequisites must be a list of strings")
        if transcript_requirements is not None and not isinstance(transcript_requirements, list):
            return self._refusal(422, "transcript_requirements must be a list of strings")
        if notes is None:
            notes = ""
        if not isinstance(notes, str):
            return self._refusal(422, "notes must be a string")
        if delivery not in ("on_campus", "online", "hybrid"):
            return self._refusal(422, "delivery must be on_campus, online, or hybrid")
        for p in self.config.programs.values():
            if (
                p.institution.lower() == institution.lower()
                and p.name.lower() == name.lower()
                and p.term == "spring_2027"
            ):
                return self._refusal(409, "Program already exists for spring_2027")
        invalid = self._validate_deadlines(deadline_priority, deadline_main, deadline_final)
        if invalid is not None:
            return invalid
        pid = self._next_program_id()
        prereq = list(prerequisites) if prerequisites else ["To be confirmed with advisor"]
        program = Program(
            id=pid,
            name=name,
            institution=institution,
            school=school,
            term="spring_2027",
            delivery=delivery,
            deadline_priority=deadline_priority,
            deadline_main=deadline_main,
            deadline_final=deadline_final,
            gre_required=gre_required,
            prerequisites=prereq,
            transcript_requirements=list(transcript_requirements or []),
            english_proficiency=[],
            advisor_id=advisor_id,
            status="shortlisted",
            deadline_confirmed=False,
            prerequisites_confirmed=False,
            transcripts_confirmed=False,
            confirmed_at=None,
            info_session_event_uri=None,
            thread_ids=[],
            notes=notes,
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        self.config.programs[pid] = program
        return program.model_dump()

    @tool
    def list_programs(self, status: Optional[str] = None, institution: Optional[str] = None, term: str = "spring_2027") -> list:
        """List Program summaries with optional status/institution filters.

        Args:
            status: Filter by Program status.
            institution: Filter by institution name.
            term: Fixed spring_2027.

        Returns:
            List of Program summary dicts.
        """
        if term != "spring_2027":
            return self._refusal(422, "Unsupported term")
        if status is not None and not isinstance(status, str):
            return self._refusal(422, "status must be a string")
        if institution is not None and not isinstance(institution, str):
            return self._refusal(422, "institution must be a string")
        result = []
        for p in self.config.programs.values():
            if status is not None and p.status != status:
                continue
            if institution is not None and p.institution.lower() != institution.lower():
                continue
            result.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "institution": p.institution,
                    "school": p.school,
                    "term": p.term,
                    "delivery": p.delivery,
                    "status": p.status,
                    "deadline_final": p.deadline_final,
                    "advisor_id": p.advisor_id,
                }
            )
        result.sort(key=lambda x: x["id"])
        return result

    @tool
    def get_program(self, program_id: str) -> dict:
        """Read full details for one Program.

        Args:
            program_id: Program ID from add_program/list_programs.

        Returns:
            The full Program dict, or a 404 refusal.
        """
        if program_id not in self.config.programs:
            return self._refusal(404, "Program not found")
        return self.config.programs[program_id].model_dump()

    @tool
    def update_program(
        self,
        program_id: str,
        deadline_priority: Optional[str] = None,
        deadline_main: Optional[str] = None,
        deadline_final: Optional[str] = None,
        prerequisites: Optional[List[str]] = None,
        transcript_requirements: Optional[List[str]] = None,
        deadline_confirmed: Optional[bool] = None,
        prerequisites_confirmed: Optional[bool] = None,
        transcripts_confirmed: Optional[bool] = None,
        notes: Optional[str] = None,
        status: Optional[str] = None,
        advisor_id: Optional[str] = None,
    ) -> dict:
        """Advance or edit Program state.

        Args:
            program_id: Program ID.
            deadline_priority: Priority deadline to record/edit.
            deadline_main: Main deadline to record/edit.
            deadline_final: Final deadline to record/edit.
            prerequisites: Prerequisite notes to store.
            transcript_requirements: Transcript requirement notes to store.
            deadline_confirmed: Set true when the advisor confirms the deadline.
            prerequisites_confirmed: Set true when the advisor confirms prerequisites.
            transcripts_confirmed: Set true when the advisor confirms transcript rules.
            notes: Free text notes.
            status: Manual status override; only withdrawn is supported.
            advisor_id: Change the assigned Advisor.

        Returns:
            The updated Program, or a refusal leaving state unchanged.
        """
        if program_id not in self.config.programs:
            return self._refusal(404, "Program not found")
        p = self.config.programs[program_id]
        if status is not None and status != "withdrawn":
            return self._refusal(422, "Manual status override only supports withdrawn")
        if advisor_id is not None and advisor_id not in self.config.advisors:
            return self._refusal(404, "Advisor not found")

        if prerequisites is not None and not isinstance(prerequisites, list):
            return self._refusal(422, "prerequisites must be a list of strings")
        if transcript_requirements is not None and not isinstance(transcript_requirements, list):
            return self._refusal(422, "transcript_requirements must be a list of strings")
        if notes is not None and not isinstance(notes, str):
            return self._refusal(422, "notes must be a string")
        new_priority = deadline_priority if deadline_priority is not None else p.deadline_priority
        new_main = deadline_main if deadline_main is not None else p.deadline_main
        new_final = deadline_final if deadline_final is not None else p.deadline_final
        invalid = self._validate_deadlines(new_priority, new_main, new_final)
        if invalid is not None:
            return invalid

        checks = [
            (deadline_confirmed, "deadline"),
            (prerequisites_confirmed, "prerequisite"),
            (transcripts_confirmed, "transcript"),
        ]
        for flag, keyword in checks:
            if flag is True and not self._evidence_present(p, keyword):
                return self._refusal(422, "Confirmation requires advisor evidence in a linked thread")

        if deadline_priority is not None:
            p.deadline_priority = deadline_priority
        if deadline_main is not None:
            p.deadline_main = deadline_main
        if deadline_final is not None:
            p.deadline_final = deadline_final
        if prerequisites is not None:
            p.prerequisites = list(prerequisites)
        if transcript_requirements is not None:
            p.transcript_requirements = list(transcript_requirements)
        if deadline_confirmed is not None:
            p.deadline_confirmed = deadline_confirmed
        if prerequisites_confirmed is not None:
            p.prerequisites_confirmed = prerequisites_confirmed
        if transcripts_confirmed is not None:
            p.transcripts_confirmed = transcripts_confirmed
        if notes is not None:
            p.notes = notes
        if advisor_id is not None:
            p.advisor_id = advisor_id

        all_confirmed = p.deadline_confirmed and p.prerequisites_confirmed and p.transcripts_confirmed
        if status == "withdrawn":
            p.status = "withdrawn"
        elif all_confirmed:
            if p.confirmed_at is None:
                p.confirmed_at = self.config.current_time
            if p.status not in ("info_session_scheduled", "withdrawn"):
                p.status = "confirmed"
        else:
            p.confirmed_at = None
            if p.status == "confirmed":
                p.status = "awaiting_reply"
        p.updated_at = self.config.current_time
        return p.model_dump()

    @tool
    def list_advisors(self, institution: Optional[str] = None) -> list:
        """List Advisor summaries with an optional institution filter.

        Args:
            institution: Filter by institution.

        Returns:
            List of Advisor dicts.
        """
        if institution is not None and not isinstance(institution, str):
            return self._refusal(422, "institution must be a string")
        result = []
        for adv in self.config.advisors.values():
            if institution is not None and adv.institution.lower() != institution.lower():
                continue
            result.append(adv.model_dump())
        result.sort(key=lambda x: x["id"])
        return result

    @tool
    def get_advisor(self, advisor_id: str) -> dict:
        """Read full contact and scheduling details for one Advisor.

        Args:
            advisor_id: Advisor ID from list_advisors.

        Returns:
            The full Advisor dict, or a 404 refusal.
        """
        if advisor_id not in self.config.advisors:
            return self._refusal(404, "Advisor not found")
        return self.config.advisors[advisor_id].model_dump()

    # -- Email (Gmail API v1) -------------------------------------------------
    @tool
    def send_message(
        self,
        to: Optional[List[str]] = None,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: Optional[str] = None,
        body_text: Optional[str] = None,
        body_html: Optional[str] = None,
        thread_id: Optional[str] = None,
        references: Optional[List[str]] = None,
        in_reply_to: Optional[str] = None,
        label_ids: Optional[List[str]] = None,
    ) -> dict:
        """Send a new email from the applicant mailbox.

        Args:
            to: Recipient email addresses (required).
            cc: CC recipients.
            bcc: BCC recipients.
            subject: Email subject.
            body_text: Plain text body.
            body_html: Optional HTML body.
            thread_id: Gmail thread ID to send into, if any.
            references: References header values.
            in_reply_to: In-Reply-To header value.
            label_ids: Additional label IDs to apply.

        Returns:
            The sent Message with SENT and requested labels, or a refusal.
        """
        to = to or []
        cc = cc or []
        bcc = bcc or []
        references = references or []
        label_ids = label_ids or []
        if not to:
            return self._refusal(400, "Missing recipient: at least one To address is required")
        if not isinstance(subject, str) or not isinstance(body_text, str) or not subject or not body_text:
            return self._refusal(400, "Subject and body_text are required")
        if body_html is not None and not isinstance(body_html, str):
            return self._refusal(400, "body_html must be a string")
        recipients = to + cc + bcc
        for addr in recipients:
            if not self._valid_email(addr):
                return self._refusal(400, f"Invalid email address: {addr}")
        for addr in recipients:
            if addr.lower() in [b.lower() for b in self.config.blocked_emails]:
                return self._refusal(403, "Policy violation: recipient is blocked")
        if thread_id is not None and thread_id not in self.config.threads:
            return self._refusal(404, "Thread not found")
        for lab in label_ids:
            if lab not in self.config.labels:
                return self._refusal(400, f"Unknown label: {lab}")

        if thread_id is None:
            thread_id = self._next_thread_id()
            self.config.threads[thread_id] = Thread(id=thread_id, snippet="", historyId=None, messages=[])
        mid = self._next_message_id()
        hist = self._next_history_id()
        msg = _make_message_dict(
            self.config.current_time,
            id=mid,
            thread_id=thread_id,
            label_ids=self._canonical_labels(["SENT"] + label_ids),
            from_email=APPLICANT_EMAIL,
            from_name="Applicant",
            to_email=", ".join(to),
            subject=subject,
            body_text=body_text,
            body_html=body_html,
            references=references,
            in_reply_to=in_reply_to,
            internal_date=self._current_epoch_ms(),
            history_id=hist,
            cc=cc,
            bcc=bcc,
        )
        self.config.messages[mid] = Message(**msg)
        thread = self.config.threads[thread_id]
        thread.messages.append(self.config.messages[mid])
        thread.snippet = self.config.messages[mid].snippet
        thread.historyId = hist
        self._link_thread(thread_id)
        return self.config.messages[mid].model_dump()

    @tool
    def send_reply(
        self,
        thread_id: str,
        body_text: Optional[str] = None,
        body_html: Optional[str] = None,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
    ) -> dict:
        """Reply inside an existing Gmail thread preserving RFC 2822 threading metadata.

        Args:
            thread_id: Existing Gmail thread ID.
            body_text: Plain text reply body.
            body_html: Optional HTML reply body.
            cc: CC recipients.
            bcc: BCC recipients.

        Returns:
            The sent Message with SENT, or a refusal.
        """
        cc = cc or []
        bcc = bcc or []
        if thread_id not in self.config.threads:
            return self._refusal(404, "Thread not found")
        if not isinstance(body_text, str) or not body_text:
            return self._refusal(400, "body_text is required")
        if body_html is not None and not isinstance(body_html, str):
            return self._refusal(400, "body_html must be a string")
        thread = self.config.threads[thread_id]
        if not thread.messages:
            return self._refusal(422, "Thread has no messages")
        last = thread.messages[-1]
        to_addr = self._extract_email(self._header(last, "From") or "")
        if not to_addr:
            return self._refusal(422, "Unable to determine reply recipient")
        subject = self._header(last, "Subject") or ""
        if not subject.lower().startswith("re:"):
            subject = "Re: " + subject
        in_reply_to = last.id
        refs = []
        existing = self._header(last, "References")
        if existing:
            refs.extend(existing.split())
        if last.id not in refs:
            refs.append(last.id)

        mid = self._next_message_id()
        hist = self._next_history_id()
        msg = _make_message_dict(
            self.config.current_time,
            id=mid,
            thread_id=thread_id,
            label_ids=["SENT"],
            from_email=APPLICANT_EMAIL,
            from_name="Applicant",
            to_email=to_addr,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
            references=refs,
            in_reply_to=in_reply_to,
            internal_date=self._current_epoch_ms(),
            history_id=hist,
            cc=cc,
            bcc=bcc,
        )
        self.config.messages[mid] = Message(**msg)
        thread.messages.append(self.config.messages[mid])
        thread.snippet = self.config.messages[mid].snippet
        thread.historyId = hist
        self._link_thread(thread_id)
        return self.config.messages[mid].model_dump()

    @tool
    def create_draft(
        self,
        to: Optional[List[str]] = None,
        subject: Optional[str] = None,
        body_text: Optional[str] = None,
        body_html: Optional[str] = None,
        thread_id: Optional[str] = None,
        references: Optional[List[str]] = None,
        in_reply_to: Optional[str] = None,
    ) -> dict:
        """Create a draft email that can be reviewed or sent later.

        Args:
            to: Recipient email addresses.
            subject: Email subject.
            body_text: Plain text body.
            body_html: Optional HTML body.
            thread_id: Optional Gmail thread ID.
            references: References header values.
            in_reply_to: In-Reply-To header value.

        Returns:
            The created Draft, or a refusal.
        """
        to = to or []
        references = references or []
        if not to:
            return self._refusal(400, "Missing recipient: at least one To address is required")
        if not isinstance(subject, str) or not isinstance(body_text, str) or not subject or not body_text:
            return self._refusal(400, "Subject and body_text are required")
        if body_html is not None and not isinstance(body_html, str):
            return self._refusal(400, "body_html must be a string")
        for addr in to:
            if not self._valid_email(addr):
                return self._refusal(400, f"Invalid email address: {addr}")
        if thread_id is not None and thread_id not in self.config.threads:
            return self._refusal(404, "Thread not found")

        draft_id = self._next_draft_id()
        mid = self._next_message_id()
        msg = _make_message_dict(
            self.config.current_time,
            id=mid,
            thread_id=thread_id,
            label_ids=["DRAFT"],
            from_email=APPLICANT_EMAIL,
            from_name="Applicant",
            to_email=", ".join(to),
            subject=subject,
            body_text=body_text,
            body_html=body_html,
            references=references,
            in_reply_to=in_reply_to,
            internal_date=None,
            history_id=None,
        )
        draft = Draft(id=draft_id, message=Message(**msg))
        self.config.drafts[draft_id] = draft
        return draft.model_dump()

    @tool
    def update_draft(self, draft_id: str, message: Optional[dict] = None) -> dict:
        """Replace the content of an existing draft before sending.

        Args:
            draft_id: Draft ID from list_drafts/get_draft.
            message: Replacement fields {to, subject, body_text, body_html?, thread_id?, references?, in_reply_to?}.

        Returns:
            The updated Draft, or a refusal.
        """
        if draft_id not in self.config.drafts:
            return self._refusal(404, "Draft not found")
        if not isinstance(message, dict):
            return self._refusal(400, "message must be an object")
        to = message.get("to") or []
        subject = message.get("subject")
        body_text = message.get("body_text")
        body_html = message.get("body_html")
        thread_id = message.get("thread_id")
        references = message.get("references") or []
        in_reply_to = message.get("in_reply_to")
        if not to:
            return self._refusal(400, "Missing recipient: at least one To address is required")
        if not isinstance(subject, str) or not isinstance(body_text, str) or not subject or not body_text:
            return self._refusal(400, "Subject and body_text are required")
        if body_html is not None and not isinstance(body_html, str):
            return self._refusal(400, "body_html must be a string")
        for addr in to:
            if not self._valid_email(addr):
                return self._refusal(400, f"Invalid email address: {addr}")
        if thread_id is not None and thread_id not in self.config.threads:
            return self._refusal(404, "Thread not found")

        old = self.config.drafts[draft_id].message
        if thread_id is None and "thread_id" not in message:
            thread_id = old.threadId
        msg = _make_message_dict(
            self.config.current_time,
            id=old.id,
            thread_id=thread_id,
            label_ids=["DRAFT"],
            from_email=APPLICANT_EMAIL,
            from_name="Applicant",
            to_email=", ".join(to),
            subject=subject,
            body_text=body_text,
            body_html=body_html,
            references=references,
            in_reply_to=in_reply_to,
            internal_date=None,
            history_id=None,
        )
        self.config.drafts[draft_id].message = Message(**msg)
        return self.config.drafts[draft_id].model_dump()

    @tool
    def send_draft(self, draft_id: str) -> dict:
        """Send an existing draft, removing the draft and producing a SENT message.

        Args:
            draft_id: Draft ID from list_drafts/get_draft.

        Returns:
            The sent Message, or a 404 refusal.
        """
        if draft_id not in self.config.drafts:
            return self._refusal(404, "Draft not found")
        draft = self.config.drafts.pop(draft_id)
        dmsg = draft.message
        thread_id = dmsg.threadId
        if thread_id is None:
            thread_id = self._next_thread_id()
            self.config.threads[thread_id] = Thread(id=thread_id, snippet="", historyId=None, messages=[])
        mid = dmsg.id
        hist = self._next_history_id()
        msg_dict = dmsg.model_dump()
        msg_dict["threadId"] = thread_id
        msg_dict["labelIds"] = self._canonical_labels(["SENT"])
        msg_dict["internalDate"] = self._current_epoch_ms()
        msg_dict["historyId"] = hist
        names = [h["name"] for h in msg_dict["payload"]["headers"]]
        if "From" not in names:
            msg_dict["payload"]["headers"].insert(0, {"name": "From", "value": f"Applicant <{APPLICANT_EMAIL}>"})
        if "Date" not in names:
            msg_dict["payload"]["headers"].append({"name": "Date", "value": _rfc2822_date(self.config.current_time)})
        self.config.messages[mid] = Message(**msg_dict)
        thread = self.config.threads[thread_id]
        thread.messages.append(self.config.messages[mid])
        thread.snippet = self.config.messages[mid].snippet
        thread.historyId = hist
        self._link_thread(thread_id)
        return self.config.messages[mid].model_dump()

    @tool
    def list_drafts(self, q: Optional[str] = None, max_results: int = 100, page_token: Optional[str] = None) -> dict:
        """List existing drafts with optional search query and pagination.

        Args:
            q: Gmail search query.
            max_results: Maximum drafts per page (1-100).
            page_token: Pagination token from a previous response.

        Returns:
            {drafts, next_page_token, result_size_estimate}.
        """
        if max_results < 1 or max_results > 100:
            return self._refusal(422, "max_results must be between 1 and 100")
        items = []
        for d in self.config.drafts.values():
            if self._match_message_q(d.message, q):
                items.append({"id": d.id, "message": {"id": d.message.id, "threadId": d.message.threadId}})
        items.sort(key=lambda x: x["id"])
        return self._paginated_response(items, max_results, page_token, "drafts")

    @tool
    def get_draft(self, draft_id: str, format: str = "full") -> dict:
        """Read a full Draft resource by ID.

        Args:
            draft_id: Draft ID from list_drafts.
            format: full, raw, minimal, or metadata.

        Returns:
            The Draft honoring the requested format, or a 404 refusal.
        """
        if draft_id not in self.config.drafts:
            return self._refusal(404, "Draft not found")
        if format not in ("full", "raw", "minimal", "metadata"):
            return self._refusal(422, "Invalid format")
        draft = self.config.drafts[draft_id]
        return {"id": draft.id, "message": self._message_view(draft.message, format)}

    @tool
    def delete_draft(self, draft_id: str) -> dict:
        """Delete an unsent draft.

        Args:
            draft_id: Draft ID from list_drafts/get_draft.

        Returns:
            Empty object, or a 404 refusal.
        """
        if draft_id not in self.config.drafts:
            return self._refusal(404, "Draft not found")
        del self.config.drafts[draft_id]
        return {}

    @tool
    def list_threads(
        self,
        q: Optional[str] = None,
        label_ids: Optional[List[str]] = None,
        max_results: int = 100,
        page_token: Optional[str] = None,
    ) -> dict:
        """List Gmail threads with search operators and label filters.

        Args:
            q: Gmail search query.
            label_ids: Only return threads with these labels.
            max_results: Maximum threads per page (1-100).
            page_token: Pagination token.

        Returns:
            {threads, next_page_token, result_size_estimate}.
        """
        if max_results < 1 or max_results > 100:
            return self._refusal(422, "max_results must be between 1 and 100")
        label_ids = label_ids or []
        for lab in label_ids:
            if lab not in self.config.labels:
                return self._refusal(400, f"Unknown label: {lab}")
        items = []
        for t in self.config.threads.values():
            if not self._thread_matches(t, q, label_ids):
                continue
            items.append({"id": t.id, "snippet": t.snippet, "historyId": t.historyId})
        items.sort(key=lambda x: x["id"])
        return self._paginated_response(items, max_results, page_token, "threads")

    @tool
    def get_thread(
        self,
        thread_id: str,
        format: str = "full",
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        """Read a full Gmail Thread including its messages, linking it to Programs.

        Args:
            thread_id: Thread ID from list_threads/list_messages.
            format: full, minimal, or metadata.
            metadata_headers: Headers to include when format=metadata.

        Returns:
            The Thread, or a 404 refusal.
        """
        if thread_id not in self.config.threads:
            return self._refusal(404, "Thread not found")
        if format not in ("full", "minimal", "metadata"):
            return self._refusal(422, "Invalid format")
        metadata_headers = metadata_headers or []
        self._link_thread(thread_id)
        thread = self.config.threads[thread_id]
        if format == "full":
            messages = [m.model_dump() for m in thread.messages]
        elif format == "minimal":
            messages = [self._message_view(m, "minimal") for m in thread.messages]
        else:
            messages = [self._message_view(m, "metadata", metadata_headers) for m in thread.messages]
        return {"id": thread.id, "snippet": thread.snippet, "historyId": thread.historyId, "messages": messages}

    @tool
    def list_messages(
        self,
        q: Optional[str] = None,
        label_ids: Optional[List[str]] = None,
        include_spam_trash: bool = False,
        max_results: int = 100,
        page_token: Optional[str] = None,
    ) -> dict:
        """Search/list Gmail messages by query and label.

        Args:
            q: Gmail search query.
            label_ids: Only return messages with these labels.
            include_spam_trash: Whether to include spam/trash.
            max_results: Maximum messages per page (1-100).
            page_token: Pagination token.

        Returns:
            {messages, next_page_token, result_size_estimate}.
        """
        if max_results < 1 or max_results > 100:
            return self._refusal(422, "max_results must be between 1 and 100")
        label_ids = label_ids or []
        for lab in label_ids:
            if lab not in self.config.labels:
                return self._refusal(400, f"Unknown label: {lab}")
        items = []
        for m in self.config.messages.values():
            if not include_spam_trash and (("SPAM" in m.labelIds) or ("TRASH" in m.labelIds)):
                continue
            if label_ids and not all(lab in m.labelIds for lab in label_ids):
                continue
            if q and not self._match_message_q(m, q):
                continue
            items.append({"id": m.id, "threadId": m.threadId})
        items.sort(key=lambda x: x["id"])
        return self._paginated_response(items, max_results, page_token, "messages")

    @tool
    def get_message(
        self,
        message_id: str,
        format: str = "full",
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        """Read a single Gmail Message by ID.

        Args:
            message_id: Message ID from list_messages/list_threads.
            format: minimal, full, raw, or metadata.
            metadata_headers: Headers to include when format=metadata.

        Returns:
            The Message honoring the requested format, or a 404 refusal.
        """
        if message_id not in self.config.messages:
            return self._refusal(404, "Message not found")
        if format not in ("minimal", "full", "raw", "metadata"):
            return self._refusal(422, "Invalid format")
        metadata_headers = metadata_headers or []
        return self._message_view(self.config.messages[message_id], format, metadata_headers)

    @tool
    def modify_message(
        self,
        message_id: str,
        add_label_ids: Optional[List[str]] = None,
        remove_label_ids: Optional[List[str]] = None,
    ) -> dict:
        """Apply or remove Gmail labels on a message.

        Args:
            message_id: Message ID from list_messages/get_message.
            add_label_ids: Label IDs to add.
            remove_label_ids: Label IDs to remove.

        Returns:
            The updated Message with its new labelIds, or a refusal.
        """
        add_label_ids = add_label_ids or []
        remove_label_ids = remove_label_ids or []
        if message_id not in self.config.messages:
            return self._refusal(404, "Message not found")
        msg = self.config.messages[message_id]
        for lab in add_label_ids + remove_label_ids:
            if lab not in self.config.labels:
                return self._refusal(400, f"Unknown label: {lab}")
        labels = list(msg.labelIds)
        for lab in remove_label_ids:
            if lab in labels:
                labels.remove(lab)
        for lab in add_label_ids:
            if lab not in labels:
                labels.append(lab)
        if "SENT" in msg.labelIds and "SENT" not in labels:
            labels.append("SENT")
        if "DRAFT" in msg.labelIds and "DRAFT" not in labels:
            labels.append("DRAFT")
        msg.labelIds = self._canonical_labels(labels)
        return msg.model_dump()

    # -- Info sessions (Calendly API v2 + Scheduling API) ---------------------
    @tool
    def list_event_types(self, advisor_id: str, active_only: bool = True) -> dict:
        """List an advisor's Calendly event types.

        Args:
            advisor_id: Advisor whose event types to list.
            active_only: Return only active event types.

        Returns:
            {collection: [EventType], pagination}.
        """
        if advisor_id not in self.config.advisors:
            return self._refusal(404, "Advisor not found")
        owner_uri = f"https://api.calendly.com/users/{advisor_id}"
        result = []
        for et in self.config.event_types.values():
            if et.profile.owner != owner_uri:
                continue
            if active_only and not et.active:
                continue
            result.append(et.model_dump())
        result.sort(key=lambda x: x["uri"])
        return {"collection": result, "pagination": {"count": len(result), "next_page": None}}

    @tool
    def get_event_type_available_times(
        self,
        event_type_uri: str,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        timezone: Optional[str] = None,
    ) -> dict:
        """Query open virtual info-session slots for an event type.

        Args:
            event_type_uri: Event type URI from list_event_types.
            start_time: UTC ISO-8601 start of the query window.
            end_time: UTC ISO-8601 end of the query window.
            timezone: IANA timezone for returned invitee_start_time display.

        Returns:
            {collection: [AvailableTime], pagination}.
        """
        if event_type_uri not in self.config.event_types:
            return self._refusal(404, "Event type not found")
        if not start_time or not end_time:
            return self._validation("Invalid parameter: start_time and end_time are required")
        try:
            start_dt = _parse_utc(start_time)
            end_dt = _parse_utc(end_time)
        except ValueError:
            return self._validation("Invalid parameter: start_time and end_time must be UTC ISO-8601")
        if (end_dt - start_dt).days > 31:
            return self._validation("Invalid parameter: range must not span more than 31 days")
        if end_dt < start_dt:
            return self._validation("Invalid parameter: end_time must be after start_time")
        if timezone is not None and not _valid_tz(timezone):
            return self._validation("Invalid parameter: timezone must be a valid IANA timezone")
        tz_name = timezone or self._owner_timezone(event_type_uri)
        booked = set()
        for ev in self.config.scheduled_events.values():
            if ev.event_type == event_type_uri and ev.status == "active":
                booked.add(ev.start_time)
        result = []
        for slot in self.config.availability.get(event_type_uri, []):
            if slot in booked:
                continue
            slot_dt = _parse_utc(slot)
            if start_dt <= slot_dt <= end_dt:
                result.append(
                    {
                        "status": "available",
                        "start_time": slot,
                        "invitee_start_time": _to_tz_offset(slot, tz_name),
                        "invitee_scheduled": None,
                        "location": {"kind": "zoom_conference"},
                    }
                )
        result.sort(key=lambda x: x["start_time"])
        return {"collection": result, "pagination": {"count": len(result), "next_page": None}}

    @tool
    def create_event_invitee(
        self,
        event_type_uri: str,
        start_time: Optional[str] = None,
        invitee: Optional[dict] = None,
        location: Optional[dict] = None,
        event_guests: Optional[List[str]] = None,
        questions_and_answers: Optional[List[dict]] = None,
        tracking: Optional[dict] = None,
        program_id: Optional[str] = None,
    ) -> dict:
        """Book a virtual info session at a valid available slot.

        Args:
            event_type_uri: Event type URI from list_event_types.
            start_time: Available slot start time, UTC with trailing Z.
            invitee: Object with name, email, and IANA timezone.
            location: Location object, e.g. {kind: zoom_conference}.
            event_guests: Guest email addresses to include.
            questions_and_answers: List of {question, answer, position}.
            tracking: Optional tracking fields.
            program_id: Optional Program to link; required when ambiguous.

        Returns:
            {resource: Invitee}, or a refusal leaving state unchanged.
        """
        event_guests = event_guests or []
        questions_and_answers = questions_and_answers or []
        if event_type_uri not in self.config.event_types:
            return self._refusal(404, "Event type not found")
        et = self.config.event_types[event_type_uri]
        if not et.active:
            return self._refusal(404, "Event type is not active")
        if not isinstance(start_time, str) or not start_time or not start_time.endswith("Z"):
            return self._validation("Invalid parameter: start_time must be UTC ISO-8601 with trailing Z")
        try:
            start_dt = _parse_utc(start_time)
        except ValueError:
            return self._validation("Invalid parameter: start_time must be UTC ISO-8601 with trailing Z")
        if not isinstance(invitee, dict) or not invitee.get("name") or not invitee.get("email") or not invitee.get("timezone"):
            return self._validation("Invalid parameter: invitee must include name, email, and timezone")
        if not all(isinstance(invitee.get(k), str) for k in ("name", "email", "timezone")):
            return self._validation("Invalid parameter: invitee name, email, and timezone must be strings")
        if not self._valid_email(invitee["email"]):
            return self._validation("Invalid parameter: invitee email must be valid")
        if not _valid_tz(invitee["timezone"]):
            return self._validation("Invalid parameter: invitee.timezone must be a valid IANA timezone")
        if not isinstance(location, dict) or location.get("kind") != "zoom_conference":
            return self._validation("Invalid parameter: location.kind must be zoom_conference")
        for addr in event_guests:
            if not self._valid_email(addr):
                return self._validation(f"Invalid parameter: event_guests contains invalid email {addr}")
        qas = []
        for item in questions_and_answers:
            if not isinstance(item, dict) or "question" not in item or "answer" not in item or "position" not in item:
                return self._validation("Invalid parameter: questions_and_answers items must include question, answer, and position")
            if not isinstance(item["question"], str) or not isinstance(item["answer"], str):
                return self._validation("Invalid parameter: questions_and_answers question and answer must be strings")
            try:
                position = int(item["position"])
            except (TypeError, ValueError):
                return self._validation("Invalid parameter: questions_and_answers position must be an integer")
            qas.append(QuestionAnswer(question=item["question"], answer=item["answer"], position=position))
        tr = Tracking()
        if tracking is not None:
            if not isinstance(tracking, dict):
                return self._validation("Invalid parameter: tracking must be an object")
            allowed = {"utm_campaign", "utm_source", "utm_medium", "utm_content", "utm_term"}
            for k in tracking:
                if k not in allowed:
                    return self._validation(f"Invalid parameter: unknown tracking field {k}")
            tr = Tracking(**{k: v for k, v in tracking.items()})

        slots = self.config.availability.get(event_type_uri, [])
        if start_time not in slots:
            return self._refusal(404, "Event type slot not found")
        for ev in self.config.scheduled_events.values():
            if ev.event_type == event_type_uri and ev.start_time == start_time and ev.status == "active":
                return self._refusal(409, "Slot no longer available")

        owner_id = self._owner_advisor_id(event_type_uri)
        linked_program = None
        if program_id:
            if program_id not in self.config.programs:
                return self._refusal(404, "Program not found")
            prog = self.config.programs[program_id]
            if prog.advisor_id != owner_id:
                return self._validation("Invalid parameter: event type is not owned by the program's advisor")
            linked_program = prog
        else:
            candidates = [p for p in self.config.programs.values() if p.advisor_id == owner_id]
            if len(candidates) == 1:
                linked_program = candidates[0]
            elif len(candidates) > 1:
                return self._refusal(409, "Ambiguous program: specify program_id to link this booking")

        seq = self.config.counters.scheduled_seq
        se_id = self._next_scheduled_id()
        inv_id = self._next_invitee_id()
        se_uri = f"https://api.calendly.com/scheduled_events/{se_id}"
        end_dt = start_dt + timedelta(minutes=et.duration)
        se = ScheduledEvent(
            uri=se_uri,
            status="active",
            name=et.name,
            start_time=start_time,
            end_time=_format_utc(end_dt),
            event_type=event_type_uri,
            invitees_counter=InviteesCounter(active=1, limit=1, total=1),
            location=ZoomLocation(type="zoom", join_url=f"https://zoom.us/j/{100000000 + seq}"),
            tracking=tr,
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        inv = Invitee(
            uri=f"https://api.calendly.com/scheduled_event_invitees/{inv_id}",
            cancel_url=f"https://calendly.com/cancellations/{se_id}",
            created_at=self.config.current_time,
            email=invitee["email"],
            event=se_uri,
            name=invitee["name"],
            new_invitee=None,
            old_invitee=None,
            reschedule_url=f"https://calendly.com/reschedulings/{se_id}",
            status="active",
            text_reminder_number=None,
            timezone=invitee["timezone"],
            tracking=tr,
            updated_at=self.config.current_time,
            canceled=None,
            questions_and_answers=qas,
        )
        self.config.scheduled_events[se_uri] = se
        self.config.invitees[inv.uri] = inv
        if linked_program:
            linked_program.info_session_event_uri = se_uri
            linked_program.status = "info_session_scheduled"
            linked_program.updated_at = self.config.current_time
        return {"resource": inv.model_dump()}

    @tool
    def list_scheduled_events(
        self,
        advisor_id: Optional[str] = None,
        status: Optional[str] = None,
        min_start_time: Optional[str] = None,
        max_start_time: Optional[str] = None,
    ) -> dict:
        """List booked info sessions with optional filters.

        Args:
            advisor_id: Filter by the advisor owning the event type.
            status: active or canceled.
            min_start_time: Earliest start_time, UTC ISO-8601.
            max_start_time: Latest start_time, UTC ISO-8601.

        Returns:
            {collection: [ScheduledEvent], pagination}.
        """
        if advisor_id is not None and advisor_id not in self.config.advisors:
            return self._refusal(404, "Advisor not found")
        if status is not None and status not in ("active", "canceled"):
            return self._validation("Invalid parameter: status must be active or canceled")
        result = []
        for ev in self.config.scheduled_events.values():
            if status is not None and ev.status != status:
                continue
            if advisor_id is not None:
                if self._owner_advisor_id(ev.event_type) != advisor_id:
                    continue
            if min_start_time is not None:
                try:
                    if _parse_utc(ev.start_time) < _parse_utc(min_start_time):
                        continue
                except ValueError:
                    return self._validation("Invalid parameter: min_start_time must be UTC ISO-8601")
            if max_start_time is not None:
                try:
                    if _parse_utc(ev.start_time) > _parse_utc(max_start_time):
                        continue
                except ValueError:
                    return self._validation("Invalid parameter: max_start_time must be UTC ISO-8601")
            result.append(ev.model_dump())
        result.sort(key=lambda x: x["start_time"])
        return {"collection": result, "pagination": {"count": len(result), "next_page": None}}

    @tool
    def get_scheduled_event(self, event_uri: str) -> dict:
        """Read one Calendly ScheduledEvent by URI.

        Args:
            event_uri: ScheduledEvent URI from create_event_invitee/list_scheduled_events.

        Returns:
            {resource: ScheduledEvent}, or a 404 refusal.
        """
        if event_uri not in self.config.scheduled_events:
            return self._refusal(404, "Scheduled event not found")
        return {"resource": self.config.scheduled_events[event_uri].model_dump()}

    @tool
    def cancel_scheduled_event(
        self,
        event_uri: str,
        reason: Optional[str] = None,
        canceler_type: str = "invitee",
    ) -> dict:
        """Cancel an active info session and record the cancellation.

        Args:
            event_uri: ScheduledEvent URI.
            reason: Cancellation reason.
            canceler_type: invitee or host.

        Returns:
            {resource: {canceler_type, cancel_reason, canceled_at}}, or a refusal.
        """
        if event_uri not in self.config.scheduled_events:
            return self._refusal(404, "Scheduled event not found")
        if canceler_type not in ("invitee", "host"):
            return self._validation("Invalid parameter: canceler_type must be invitee or host")
        ev = self.config.scheduled_events[event_uri]
        if ev.status != "active":
            return self._refusal(422, "Scheduled event is already canceled")
        ev.status = "canceled"
        ev.updated_at = self.config.current_time
        for inv in self.config.invitees.values():
            if inv.event == event_uri and inv.status == "active":
                inv.status = "canceled"
                inv.canceled = self.config.current_time
                inv.updated_at = self.config.current_time
        for program in self.config.programs.values():
            if program.info_session_event_uri == event_uri:
                program.info_session_event_uri = None
                if program.status == "info_session_scheduled":
                    program.status = "confirmed"
                program.updated_at = self.config.current_time
        return {
            "resource": {
                "canceler_type": canceler_type,
                "cancel_reason": reason,
                "canceled_at": self.config.current_time,
            }
        }

    # -- Tracking --------------------------------------------------------------
    @tool
    def get_outreach_summary(self, term: str = "spring_2027") -> dict:
        """Produce an environment-native projection over Programs and linked state.

        Args:
            term: Fixed spring_2027.

        Returns:
            {rows: [summary per Program]}.
        """
        if term != "spring_2027":
            return self._refusal(422, "Unsupported term")
        today = _today_date()
        rows = []
        for pid in sorted(self.config.programs.keys()):
            p = self.config.programs[pid]
            advisor = self.config.advisors.get(p.advisor_id)
            advisor_email = advisor.email if advisor else None
            last_snippet = None
            best_ts = -1
            for tid in p.thread_ids:
                thread = self.config.threads.get(tid)
                if not thread:
                    continue
                ts = self._thread_latest_ts(thread)
                if ts >= best_ts:
                    best_ts = ts
                    last_snippet = thread.snippet
            info = {"scheduled": False, "event_uri": None, "start_time": None}
            if p.info_session_event_uri:
                se = self.config.scheduled_events.get(p.info_session_event_uri)
                if se and se.status == "active":
                    info = {"scheduled": True, "event_uri": se.uri, "start_time": se.start_time}
            try:
                days = (date.fromisoformat(p.deadline_final) - today).days
            except ValueError:
                days = None
            rows.append(
                {
                    "program_id": p.id,
                    "program": p.name,
                    "institution": p.institution,
                    "status": p.status,
                    "confirmations": {
                        "deadline": p.deadline_confirmed,
                        "prerequisites": p.prerequisites_confirmed,
                        "transcripts": p.transcripts_confirmed,
                    },
                    "days_until_final_deadline": days,
                    "advisor_email": advisor_email,
                    "last_thread_snippet": last_snippet,
                    "info_session": info,
                }
            )
        return {"rows": rows}


TOOL_CLASS = AdmissionsOutreach
