"""Assurance Staff Workspace — Fernando's FAR study & engagement coordination hub.

Combines four subsystems behind one state model:
  - Google Calendar API v3 (events, free/busy)
  - Gmail API v1 (messages, drafts, threads)
  - A CPA FAR study planner (AICPA/Becker grounded)
  - A Canvas-style National Training Week learning catalog

All IDs and timestamps are derived deterministically from state so identical
tool call sequences always produce identical results and state.
"""

import base64
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Firm-policy constants (grounding for the scenario)
# ---------------------------------------------------------------------------
Q3_WINDOW_START = date(2026, 7, 1)
Q3_WINDOW_END = date(2026, 9, 10)
INTERIM_1 = (date(2026, 6, 22), date(2026, 6, 26))
INTERIM_2 = (date(2026, 7, 6), date(2026, 7, 10))
NTW = (date(2026, 8, 3), date(2026, 8, 7))
SELF_EMAIL = "fernando.reyes@meridianllp.com"
EM_EMAIL = "priya.sharma@meridianllp.com"
LND_EMAIL = "learning@meridianllp.com"

FR_TOPICS = [
    "General purpose financial reporting & ratios",
    "Disclosures & SEC filing requirements",
    "Special purpose frameworks",
    "State and local government concepts",
]
SBSA_TOPICS = [
    "Cash & cash equivalents",
    "Trade receivables",
    "Inventory",
    "Property, plant & equipment",
    "Investments",
    "Intangible assets",
    "Payables & accrued liabilities",
    "Long-term debt & financial liabilities",
    "Equity transactions",
]
ST_TOPICS = [
    "Accounting changes & error corrections",
    "Contingencies & commitments",
    "Revenue recognition",
    "Accounting for income taxes",
    "Fair value measurement & classification",
    "Leases",
    "Subsequent events",
]

ALLOWED_ENROLLMENT_STATES = {
    "active", "invited", "completed", "inactive", "deleted", "rejected", "creation_pending",
}

ALLOWED_EVENT_TYPES = {"default", "focusTime", "outOfOffice", "workingLocation", "birthday"}
ALLOWED_TRANSPARENCY = {"opaque", "transparent"}


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _format_dt(dt: datetime) -> str:
    base = dt.strftime("%Y-%m-%dT%H:%M:%S")
    off = dt.strftime("%z")
    if off:
        off = off[:3] + ":" + off[3:]
        return base + off
    return base + "Z"


def _base64url(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode().rstrip("=")


def _build_payload_msg(headers, body: str):
    plain = MessagePart(
        partId="0",
        mimeType="text/plain",
        filename="",
        headers=[],
        body=MessagePartBody(
            size=len(body.encode("utf-8")),
            data=_base64url(body),
        ),
        parts=[],
    )
    return MessagePart(
        partId="",
        mimeType="multipart/alternative",
        filename="",
        headers=[MessageHeader(name=n, value=v) for n, v in headers],
        body=MessagePartBody(size=0),
        parts=[plain],
    )


# ---------------------------------------------------------------------------
# Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------
class Calendar(BaseModel):
    """Fernando's primary calendar container."""
    id: str = Field(default="primary", description="Calendar ID; always primary for Fernando.")
    summary: str = Field(default="Fernando Reyes", description="Calendar display name.")
    time_zone: str = Field(default="America/New_York", description="IANA time zone.")
    access_role: str = Field(default="owner", description="Fernando's access role.")


class EventTime(BaseModel):
    """A Google Calendar event time (all-day date or timed dateTime)."""
    date: Optional[str] = Field(default=None, description="All-day event date (yyyy-mm-dd).")
    dateTime: Optional[str] = Field(default=None, description="Timed event start/end as RFC3339.")
    timeZone: Optional[str] = Field(default=None, description="IANA time zone for dateTime.")


class Attendee(BaseModel):
    """A calendar event attendee."""
    email: str = Field(..., description="Attendee email address.")
    displayName: Optional[str] = Field(default=None, description="Attendee display name.")
    responseStatus: str = Field(default="needsAction", description="needsAction|tentative|accepted|declined.")
    optional: bool = Field(default=False, description="Whether attendance is optional.")


class ReminderOverride(BaseModel):
    """A single reminder override."""
    method: str = Field(default="popup", description="Reminder method (email|popup).")
    minutes: int = Field(default=10, ge=0, description="Minutes before the event.")


class Reminders(BaseModel):
    """Event reminder settings."""
    useDefault: bool = Field(default=False, description="Whether to use calendar defaults.")
    overrides: List[ReminderOverride] = Field(default=[], description="Reminder overrides.")


class ExtendedProperties(BaseModel):
    """Event extended properties (private map)."""
    private: Dict[str, str] = Field(default={}, description="Private key/value map.")


class Event(BaseModel):
    """A Google Calendar `calendar#event`."""
    id: str = Field(..., description="Auto-generated immutable event ID.")
    kind: str = Field(default="calendar#event", description="Resource kind.")
    etag: str = Field(default="", description="ETag for the resource.")
    status: str = Field(default="confirmed", description="confirmed|tentative|cancelled.")
    summary: str = Field(..., description="Event title.")
    description: Optional[str] = Field(default=None, description="Optional event description.")
    location: Optional[str] = Field(default=None, description="Free-form location.")
    start: EventTime = Field(..., description="Event start.")
    end: EventTime = Field(..., description="Event end; must be after start.")
    eventType: str = Field(default="default", description="default|focusTime|outOfOffice|workingLocation|birthday.")
    transparency: str = Field(default="opaque", description="opaque (busy) | transparent (free).")
    recurrence: List[str] = Field(default=[], description="RFC 5545 RRULE lines.")
    attendees: List[Attendee] = Field(default=[], description="Event attendees.")
    reminders: Optional[Reminders] = Field(default=None, description="Reminder settings.")
    extendedProperties: Optional[ExtendedProperties] = Field(default=None, description="Private map.")
    colorId: Optional[str] = Field(default=None, description="Calendar color 1-11.")
    created: Optional[str] = Field(default=None, description="Creation timestamp.")
    updated: Optional[str] = Field(default=None, description="Last modification timestamp.")
    htmlLink: Optional[str] = Field(default=None, description="Web link to the event.")
    creator: Optional[Dict[str, Union[str, bool]]] = Field(default=None, description="Creator info.")
    organizer: Optional[Dict[str, Union[str, bool]]] = Field(default=None, description="Organizer info.")
    recurringEventId: Optional[str] = Field(default=None, description="Master event ID for an instance.")
    originalStartTime: Optional[EventTime] = Field(default=None, description="Original start of an instance.")


class MessagePartBody(BaseModel):
    """MIME part body."""
    size: int = Field(default=0, ge=0, description="Body size in bytes.")
    data: Optional[str] = Field(default=None, description="Base64url-encoded body data.")


class MessageHeader(BaseModel):
    """A MIME header name/value pair."""
    name: str = Field(..., description="Header name.")
    value: str = Field(..., description="Header value.")


class MessagePart(BaseModel):
    """A MIME message part (recursive)."""
    partId: str = Field(default="", description="Part ID.")
    mimeType: str = Field(default="text/plain", description="MIME type.")
    filename: str = Field(default="", description="Attachment filename.")
    headers: List[MessageHeader] = Field(default=[], description="MIME headers.")
    body: MessagePartBody = Field(default=MessagePartBody(), description="Part body.")
    parts: List["MessagePart"] = Field(default=[], description="Child MIME parts.")


class Message(BaseModel):
    """A Gmail Message."""
    id: str = Field(..., description="Immutable message ID.")
    threadId: str = Field(..., description="Thread the message belongs to.")
    labelIds: List[str] = Field(default=[], description="Labels such as INBOX, SENT, UNREAD.")
    snippet: str = Field(default="", description="Short text preview.")
    internalDate: str = Field(default="", description="Message timestamp as int64 ms epoch.")
    payload: Optional[MessagePart] = Field(default=None, description="Message payload.")
    raw: Optional[str] = Field(default=None, description="Base64url RFC 2822 message.")
    sizeEstimate: int = Field(default=0, ge=0, description="Approximate size in bytes.")


class Draft(BaseModel):
    """A Gmail Draft."""
    id: str = Field(..., description="Draft ID.")
    message: Optional[Message] = Field(default=None, description="The unsent message.")


class Thread(BaseModel):
    """A Gmail Thread."""
    id: str = Field(..., description="Thread ID.")
    historyId: str = Field(default="", description="Mail history version marker.")
    messages: List[Message] = Field(default=[], description="Messages, oldest first.")


class PlanWeek(BaseModel):
    """One week of the FAR study plan."""
    week_number: int = Field(..., ge=1, description="1-based week number.")
    start_date: str = Field(..., description="Week start date (yyyy-mm-dd).")
    end_date: str = Field(..., description="Week end date (yyyy-mm-dd).")
    content_area: str = Field(..., description="Blueprint content area.")
    focus: str = Field(..., description="Topic focus.")
    target_hours: float = Field(..., ge=0, description="Hours targeted for the week.")
    hours_logged: float = Field(default=0.0, ge=0, description="Hours logged via study_progress_log.")
    status: str = Field(default="not_started", description="not_started|in_progress|completed.")
    tasks: List[str] = Field(default=[], description="Planned tasks; completed ones carry a [done] marker.")
    note: Optional[str] = Field(default=None, description="Set on reduced-load weeks.")


class StudyPlan(BaseModel):
    """Fernando's FAR CPA study plan."""
    id: str = Field(..., description="Plan ID.")
    section: str = Field(default="FAR", description="CPA section.")
    exam_date: str = Field(..., description="Exam date (yyyy-mm-dd); must be in an open testing window.")
    start_date: str = Field(..., description="First study day (yyyy-mm-dd).")
    end_date: str = Field(..., description="Last planned study day before the exam.")
    total_weeks: int = Field(..., ge=1, description="Number of study weeks.")
    hours_per_week: float = Field(..., ge=0, description="Baseline weekly target hours.")
    target_total_hours: int = Field(default=150, ge=120, description="Total recommended hours.")
    status: str = Field(default="active", description="planned|active|completed.")
    weeks: List[PlanWeek] = Field(default=[], description="Plan weeks.")


class Term(BaseModel):
    """Canvas term object."""
    id: int = Field(..., ge=0, description="Term ID.")
    name: str = Field(..., description="Term name.")
    start_at: str = Field(..., description="Term start timestamp.")
    end_at: str = Field(..., description="Term end timestamp.")


class LearningSection(BaseModel):
    """A Canvas course section (concrete AM/PM offering)."""
    id: int = Field(..., ge=0, description="Section ID.")
    name: str = Field(..., description="Section display name.")
    course_id: int = Field(..., ge=0, description="Parent course ID.")
    start_at: str = Field(..., description="Section start timestamp.")
    end_at: str = Field(..., description="Section end timestamp.")
    total_students: int = Field(default=0, ge=0, description="Enrolled count.")


class LearningCourse(BaseModel):
    """A National Training Week session (Canvas Course)."""
    id: int = Field(..., ge=0, description="Course ID.")
    name: str = Field(..., description="Course display name.")
    course_code: str = Field(..., description="Short catalog code.")
    workflow_state: str = Field(default="available", description="unpublished|available|completed.")
    start_at: str = Field(..., description="Session start timestamp.")
    end_at: str = Field(..., description="Session end timestamp.")
    total_students: int = Field(default=0, ge=0, description="Active enrolled count.")
    public_description: str = Field(default="", description="Session blurb.")
    self_enrollment: bool = Field(default=True, description="Whether self-enrollment is enabled.")
    restrict_enrollments_to_course_dates: bool = Field(default=True, description="Enrollment restricted to dates.")
    term: Term = Field(..., description="Term object.")
    registration_deadline: str = Field(default="2026-06-30T23:59:59-04:00", description="Firm cutoff.")
    capacity: int = Field(default=40, ge=0, description="Firm seat cap per session.")
    self_enrollment_code: str = Field(default="", description="Course self-enrollment code (policy).")
    sections: List[LearningSection] = Field(default=[], description="AM/PM offerings.")


class UserDisplay(BaseModel):
    """Display object for the enrolled user."""
    id: int = Field(..., ge=0, description="User ID.")
    name: str = Field(..., description="Display name.")
    sortable_name: str = Field(..., description="Sortable name.")
    short_name: str = Field(..., description="Short name.")


class LearningEnrollment(BaseModel):
    """Fernando's registration record for a session."""
    id: int = Field(..., ge=0, description="Enrollment ID.")
    course_id: int = Field(..., ge=0, description="Course enrolled in.")
    course_section_id: int = Field(..., ge=0, description="Section enrolled in.")
    enrollment_state: str = Field(default="invited", description="active|invited|completed|inactive|deleted|rejected|creation_pending.")
    type: str = Field(default="StudentEnrollment", description="Enrollment type.")
    user_id: int = Field(default=1, ge=0, description="Fernando's user ID.")
    created_at: str = Field(..., description="Creation timestamp.")
    updated_at: str = Field(..., description="Last update timestamp.")
    start_at: str = Field(..., description="Section start timestamp.")
    end_at: str = Field(..., description="Section end timestamp.")
    self_enrolled: bool = Field(default=False, description="Created through self-enrollment.")
    user: UserDisplay = Field(..., description="User display object.")


class Person(BaseModel):
    """A seed identity used as mail/attendee/freebusy target."""
    name: str = Field(..., description="Display name.")
    email: str = Field(..., description="Email address.")
    role: str = Field(..., description="Role.")


class BusyInterval(BaseModel):
    """A busy interval for a counterparty calendar."""
    start: str = Field(..., description="Busy start (RFC3339).")
    end: str = Field(..., description="Busy end (RFC3339).")


MessagePart.model_rebuild()


# ---------------------------------------------------------------------------
# Seed factories
# ---------------------------------------------------------------------------
def _seed_people() -> List[Person]:
    return [
        Person(name="Fernando Reyes", email=SELF_EMAIL, role="Audit Associate (self)"),
        Person(name="Priya Sharma", email=EM_EMAIL, role="Engagement Manager"),
        Person(name="Marcus Chen", email="marcus.chen@meridianllp.com", role="Senior Associate"),
        Person(name="L&D National Training", email=LND_EMAIL, role="Learning & Development"),
    ]


def _seed_sections() -> Dict[int, LearningSection]:
    specs = [
        (10101, 101, "LDA-101-A (Mon Aug 3, 9:00-12:00)", "2026-08-03T13:00:00Z", "2026-08-03T16:00:00Z", 27),
        (10201, 102, "LDA-102-A (Mon Aug 3, 13:00-16:00)", "2026-08-03T17:00:00Z", "2026-08-03T20:00:00Z", 22),
        (10301, 103, "LDA-103-A (Wed Aug 5, 9:00-12:00)", "2026-08-05T13:00:00Z", "2026-08-05T16:00:00Z", 25),
        (10401, 104, "LDA-104-A (Thu Aug 6, 13:00-16:00)", "2026-08-06T17:00:00Z", "2026-08-06T20:00:00Z", 18),
        (20101, 201, "LSR-201-A (Tue Aug 4, 9:00-12:00)", "2026-08-04T13:00:00Z", "2026-08-04T16:00:00Z", 31),
        (20201, 202, "LSR-202-A (Tue Aug 4, 13:00-16:00)", "2026-08-04T17:00:00Z", "2026-08-04T20:00:00Z", 19),
        (30101, 301, "LSK-301-A (Wed Aug 5, 13:00-16:00)", "2026-08-05T17:00:00Z", "2026-08-05T20:00:00Z", 26),
        (40101, 401, "LTC-401-A (Thu Aug 6, 9:00-12:00)", "2026-08-06T13:00:00Z", "2026-08-06T16:00:00Z", 24),
        (50101, 501, "LEX-501-A (Fri Aug 7, 9:00-12:00)", "2026-08-07T13:00:00Z", "2026-08-07T16:00:00Z", 17),
        (50201, 502, "LEX-502-A (Fri Aug 7, 13:00-16:00)", "2026-08-07T17:00:00Z", "2026-08-07T20:00:00Z", 29),
    ]
    return {
        sid: LearningSection(id=sid, name=name, course_id=cid, start_at=start, end_at=end, total_students=ts)
        for sid, cid, name, start, end, ts in specs
    }


def _seed_courses() -> Dict[int, LearningCourse]:
    sections = _seed_sections()
    term = Term(
        id=2,
        name="National Training Week 2026",
        start_at="2026-08-03T00:00:00Z",
        end_at="2026-08-07T23:59:59Z",
    )
    specs = [
        (101, "Audit Data Analytics Foundations", "LDA-101", "2026-08-03T13:00:00Z", "2026-08-03T16:00:00Z", 27,
         "Intro to data analytics in audit: sampling, anomaly detection, and evidence documentation."),
        (102, "Advanced Analytics: Power Query & ACL", "LDA-102", "2026-08-03T17:00:00Z", "2026-08-03T20:00:00Z", 22,
         "Hands-on with Power Query and ACL for audit data preparation and testing."),
        (103, "Data Visualization with Tableau for Audit Evidence", "LDA-103", "2026-08-05T13:00:00Z", "2026-08-05T16:00:00Z", 25,
         "Build Tableau dashboards that turn audit evidence into clear visual insight."),
        (104, "Analytics in Substantive Procedures", "LDA-104", "2026-08-06T17:00:00Z", "2026-08-06T20:00:00Z", 18,
         "Applying analytics to substantive procedures: risk assessment, stratification, and corroboration."),
        (201, "Sustainability Reporting & ESG Assurance Basics", "LSR-201", "2026-08-04T13:00:00Z", "2026-08-04T16:00:00Z", 31,
         "Sustainability disclosure frameworks and assurance considerations for ESG information."),
        (202, "SASB / ISSB Standards Deep Dive", "LSR-202", "2026-08-04T17:00:00Z", "2026-08-04T20:00:00Z", 19,
         "Deep dive into SASB and ISSB standards and how they shape assurance engagements."),
        (301, "Professional Skepticism & Fraud Red Flags", "LSK-301", "2026-08-05T17:00:00Z", "2026-08-05T20:00:00Z", 26,
         "Techniques to strengthen professional skepticism and recognize fraud red flags."),
        (401, "IT General Controls Testing", "LTC-401", "2026-08-06T13:00:00Z", "2026-08-06T16:00:00Z", 24,
         "Designing and testing IT general controls in modern systems environments."),
        (501, "Audit Documentation Best Practices", "LEX-501", "2026-08-07T13:00:00Z", "2026-08-07T16:00:00Z", 17,
         "Best practices for audit documentation and workpaper quality."),
        (502, "Mental Wellbeing & Peak Performance", "LEX-502", "2026-08-07T17:00:00Z", "2026-08-07T20:00:00Z", 29,
         "Strategies for mental wellbeing and peak performance in busy seasons."),
    ]
    courses: Dict[int, LearningCourse] = {}
    for cid, name, code, start, end, ts, desc in specs:
        courses[cid] = LearningCourse(
            id=cid,
            name=name,
            course_code=code,
            workflow_state="available",
            start_at=start,
            end_at=end,
            total_students=ts,
            public_description=desc,
            self_enrollment=True,
            restrict_enrollments_to_course_dates=True,
            term=term,
            registration_deadline="2026-06-30T23:59:59-04:00",
            capacity=40,
            self_enrollment_code=code,
            sections=[sections[cid * 100 + 1]],
        )
    return courses


def _seed_messages() -> List[Message]:
    em_body = (
        "Hi Fernando,\n\n"
        "As we discussed, the interim controls testing fieldwork is proposed for "
        "June 22-26 and July 6-10 at the Meridian Aerospace client site. "
        "Please confirm these dates work for you.\n\n"
        "Best,\nPriya Sharma\nEngagement Manager"
    )
    em_headers = [
        ("From", EM_EMAIL),
        ("To", SELF_EMAIL),
        ("Subject", "Interim controls testing schedule – Meridian Aerospace"),
        ("Date", "Fri, 5 Jun 2026 14:00:00 +0000"),
    ]
    em_msg = Message(
        id="18f9e2c1b3a4",
        threadId="18f9e2c1b3a4",
        labelIds=["INBOX", "IMPORTANT", "UNREAD"],
        snippet="Hi Fernando – proposed interim controls testing dates are June 22-26 and July 6-10...",
        internalDate=str(int(datetime(2026, 6, 5, 14, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)),
        payload=_build_payload_msg(em_headers, em_body),
        sizeEstimate=1900,
    )
    lnd_body = (
        "Hi everyone,\n\n"
        "National Training Week runs August 3-7, 2026. Registration is open now and "
        "closes June 30 at 11:59 PM ET. Sessions include Audit Data Analytics Foundations "
        "(LDA-101), Sustainability Reporting & ESG Assurance Basics (LSR-201), and more. "
        "Register through the learning portal.\n\n"
        "Best,\nL&D National Training"
    )
    lnd_headers = [
        ("From", LND_EMAIL),
        ("To", SELF_EMAIL),
        ("Subject", "National Training Week 2026 – Register by June 30"),
        ("Date", "Sat, 6 Jun 2026 09:00:00 +0000"),
    ]
    lnd_msg = Message(
        id="7c21e5a9f04d",
        threadId="7c21e5a9f04d",
        labelIds=["INBOX", "UNREAD"],
        snippet="National Training Week runs Aug 3-7. Registration closes June 30 at 11:59 PM ET...",
        internalDate=str(int(datetime(2026, 6, 6, 9, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)),
        payload=_build_payload_msg(lnd_headers, lnd_body),
        sizeEstimate=1700,
    )
    return [em_msg, lnd_msg]


def _seed_thread_history() -> Dict[str, str]:
    return {
        "18f9e2c1b3a4": "987654",
        "7c21e5a9f04d": "112233",
    }


def _seed_em_busy() -> List[BusyInterval]:
    intervals: List[BusyInterval] = []
    for start, end in (INTERIM_1, INTERIM_2, NTW):
        d = start
        while d <= end:
            intervals.append(BusyInterval(start=f"{d.isoformat()}T09:00:00-04:00", end=f"{d.isoformat()}T18:00:00-04:00"))
            d += timedelta(days=1)
    return intervals


class AssuranceWorkspaceState(BaseModel):
    """Top-level state for the assurance staff workspace."""
    current_time: str = Field(default="2026-06-08T09:00:00Z", description="Environment clock (ISO8601 UTC).")
    id_counter: int = Field(default=0, ge=0, description="Deterministic ID counter.")
    calendar: Calendar = Field(default=Calendar(), description="Fernando's primary calendar.")
    people: List[Person] = Field(default_factory=_seed_people, description="Seed identities.")
    events: List[Event] = Field(default=[], description="Calendar events.")
    messages: List[Message] = Field(default_factory=_seed_messages, description="Mailbox messages.")
    drafts: List[Draft] = Field(default=[], description="Composed drafts.")
    thread_history: Dict[str, str] = Field(default_factory=_seed_thread_history, description="Thread history markers.")
    study_plans: Dict[str, StudyPlan] = Field(default={}, description="FAR study plans by plan ID.")
    courses: Dict[int, LearningCourse] = Field(default_factory=_seed_courses, description="Training catalog by course ID.")
    enrollments: List[LearningEnrollment] = Field(default=[], description="Learning enrollments.")
    em_busy: List[BusyInterval] = Field(default_factory=_seed_em_busy, description="Engagement manager busy intervals.")


DATABASE_SCHEMA = [
    Calendar, EventTime, Attendee, ReminderOverride, Reminders, ExtendedProperties,
    Event, MessagePartBody, MessageHeader, MessagePart, Message, Draft, Thread,
    PlanWeek, StudyPlan, Term, LearningSection, LearningCourse, UserDisplay, LearningEnrollment,
    Person, BusyInterval, AssuranceWorkspaceState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class AssuranceStaffWorkspace:
    """Fernando's assurance-staff workspace combining calendar, mail, FAR study, and training catalog."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = AssuranceWorkspaceState(**config)

    # ----- deterministic time / id helpers -----
    def _now(self) -> str:
        return self.config.current_time

    def _advance(self, minutes: int) -> str:
        dt = _parse_dt(self.config.current_time)
        self.config.current_time = (dt + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return self.config.current_time

    def _epoch_ms(self, iso: str) -> str:
        return str(int(_parse_dt(iso).timestamp() * 1000))

    def _etag(self) -> str:
        return '"{}"'.format(int(_parse_dt(self._now()).timestamp() * 1000000))

    def _next_id(self) -> int:
        self.config.id_counter += 1
        return self.config.id_counter

    def _hex_id(self) -> str:
        return f"{self._next_id():012x}"

    @staticmethod
    def _err_404() -> dict:
        return {"error": {"code": 404, "message": "Not Found",
                          "errors": [{"message": "Not Found", "domain": "global", "reason": "notFound"}]}}

    @staticmethod
    def _err_400(message: str) -> dict:
        return {"error": {"code": 400, "message": message}}

    # ----- calendar helpers -----
    def _find_event(self, event_id: Optional[str]):
        if not event_id:
            return None
        for ev in self.config.events:
            if ev.id == event_id:
                return None if ev.status == "cancelled" else ev
        return None

    def _event_start_epoch(self, ev: Event) -> float:
        if ev.start.date:
            return datetime.combine(date.fromisoformat(ev.start.date), time.min,
                                    tzinfo=ZoneInfo("America/New_York")).timestamp()
        return _parse_dt(ev.start.dateTime).timestamp()

    def _event_end_epoch(self, ev: Event) -> float:
        if ev.end.date:
            return datetime.combine(date.fromisoformat(ev.end.date), time.min,
                                    tzinfo=ZoneInfo("America/New_York")).timestamp() + 86400
        return _parse_dt(ev.end.dateTime).timestamp()

    def _event_start_date(self, ev: Event) -> date:
        if ev.start.date:
            return date.fromisoformat(ev.start.date)
        return date.fromisoformat(ev.start.dateTime[:10])

    def _validate_event_time(self, et: EventTime, label: str) -> None:
        if et is None:
            raise ValueError(f"{label} is required")
        if et.date is not None and et.dateTime is not None:
            raise ValueError(f"{label} must use either date or dateTime, not both")
        if et.date is None and et.dateTime is None:
            raise ValueError(f"{label} must include date or dateTime")

    def _ensure_end_after_start(self, start: EventTime, end: EventTime) -> bool:
        if (start.date is None) != (end.date is None):
            return False
        if start.date is not None:
            return date.fromisoformat(start.date) < date.fromisoformat(end.date)
        return _parse_dt(start.dateTime) < _parse_dt(end.dateTime)

    def _coerce_event_time(self, value) -> EventTime:
        if isinstance(value, EventTime):
            return value
        return EventTime(**value)

    def _coerce_attendees(self, value) -> List[Attendee]:
        if not value:
            return []
        return [a if isinstance(a, Attendee) else Attendee(**a) for a in value]

    def _coerce_reminders(self, value) -> Optional[Reminders]:
        if value is None:
            return None
        if isinstance(value, Reminders):
            return value
        return Reminders(**value)

    def _coerce_extended_properties(self, value) -> Optional[ExtendedProperties]:
        if value is None:
            return None
        if isinstance(value, ExtendedProperties):
            return value
        private = {str(k): str(v) for k, v in value.get("private", {}).items()}
        return ExtendedProperties(private=private)

    def _shift_time(self, et: EventTime, days: int) -> EventTime:
        if et.date:
            d = date.fromisoformat(et.date) + timedelta(days=days)
            return EventTime(date=d.isoformat())
        dt = _parse_dt(et.dateTime) + timedelta(days=days)
        return EventTime(dateTime=_format_dt(dt), timeZone=et.timeZone)

    def _recurrence_instances(self, ev: Event) -> List[Event]:
        if not ev.recurrence:
            return [ev]
        rule = None
        for line in ev.recurrence:
            if line.startswith("RRULE:"):
                rule = line[len("RRULE:"):]
                break
        if not rule:
            return [ev]
        params = {}
        for part in rule.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                params[k.upper()] = v
        freq = params.get("FREQ", "DAILY").upper()
        if freq == "DAILY":
            step = 1
        elif freq == "WEEKLY":
            step = 7 * int(params.get("INTERVAL", "1"))
        else:
            return [ev]
        if "BYDAY" in params:
            return [ev]
        if "COUNT" in params:
            count = int(params["COUNT"])
        elif "UNTIL" in params:
            until = datetime.strptime(params["UNTIL"][:8], "%Y%m%d").date()
            count = (until - self._event_start_date(ev)).days // step + 1
            if count <= 0:
                return [ev]
        else:
            return [ev]
        instances: List[Event] = []
        for i in range(count):
            inst = ev.model_copy(deep=True)
            inst.id = ev.id + "_" + str(i)
            inst.recurringEventId = ev.id
            inst.originalStartTime = ev.start
            inst.start = self._shift_time(ev.start, i * step)
            inst.end = self._shift_time(ev.end, i * step)
            instances.append(inst)
        return instances

    def _match_event_q(self, ev: Event, q: Optional[str]) -> bool:
        if not q:
            return True
        ql = q.lower()
        return ql in (ev.summary or "").lower() or ql in (ev.description or "").lower()

    @staticmethod
    def _firm_event_name(d: date) -> Optional[str]:
        if INTERIM_1[0] <= d <= INTERIM_1[1]:
            return "interim controls testing Jun 22-26"
        if INTERIM_2[0] <= d <= INTERIM_2[1]:
            return "interim controls testing Jul 6-10"
        if NTW[0] <= d <= NTW[1]:
            return "National Training Week Aug 3-7"
        return None

    def _busy_note(self, week_start: date, week_end: date):
        overlaps = []
        if week_start <= INTERIM_1[1] and week_end >= INTERIM_1[0]:
            overlaps.append("interim controls testing Jun 22-26")
        if week_start <= INTERIM_2[1] and week_end >= INTERIM_2[0]:
            overlaps.append("interim controls testing Jul 6-10")
        if week_start <= NTW[1] and week_end >= NTW[0]:
            overlaps.append("National Training Week Aug 3-7")
        if overlaps:
            return True, "Reduced load – " + "; ".join(overlaps)
        return False, None

    def _format_epoch(self, epoch: float, tz_name: str) -> str:
        try:
            tz = ZoneInfo(tz_name)
        except Exception:
            tz = timezone.utc
        return _format_dt(datetime.fromtimestamp(epoch, tz=tz))

    def _primary_busy(self, tmin: float, tmax: float, tz: str) -> List[dict]:
        result = []
        for ev in self.config.events:
            if ev.status == "cancelled" or ev.transparency != "opaque":
                continue
            s = self._event_start_epoch(ev)
            e = self._event_end_epoch(ev)
            if e <= tmin or s >= tmax:
                continue
            result.append({
                "start": self._format_epoch(max(s, tmin), tz),
                "end": self._format_epoch(min(e, tmax), tz),
            })
        result.sort(key=lambda x: x["start"])
        return result

    def _em_busy(self, tmin: float, tmax: float, tz: str) -> List[dict]:
        result = []
        for interval in self.config.em_busy:
            s = _parse_dt(interval.start).timestamp()
            e = _parse_dt(interval.end).timestamp()
            if e <= tmin or s >= tmax:
                continue
            result.append({
                "start": self._format_epoch(max(s, tmin), tz),
                "end": self._format_epoch(min(e, tmax), tz),
            })
        result.sort(key=lambda x: x["start"])
        return result

    # ----- gmail helpers -----
    @staticmethod
    def _header(msg: Message, name: str) -> str:
        if not msg.payload:
            return ""
        for h in msg.payload.headers:
            if h.name.lower() == name.lower():
                return h.value
        return ""

    @staticmethod
    def _message_body_text(msg: Message) -> str:
        texts: List[str] = []

        def walk(part: MessagePart) -> None:
            if part.mimeType == "text/plain" and part.body and part.body.data:
                data = part.body.data
                padded = data + "=" * (-len(data) % 4)
                try:
                    texts.append(base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace"))
                except Exception:
                    pass
            for p in part.parts:
                walk(p)

        if msg.payload:
            walk(msg.payload)
        return "\n".join(texts)

    def _find_message(self, mid: str) -> Optional[Message]:
        for m in self.config.messages:
            if m.id == mid:
                return m
        return None

    def _find_thread(self, thread_id: str) -> List[Message]:
        msgs = [m for m in self.config.messages if m.threadId == thread_id]
        return sorted(msgs, key=lambda m: int(m.internalDate))

    @staticmethod
    def _normalize_subject(subject: Optional[str]) -> str:
        s = " ".join((subject or "").split())
        low = s.lower()
        while low.startswith(("re:", "fwd:", "fw:")):
            idx = s.find(":")
            if idx == -1:
                break
            s = s[idx + 1:].strip()
            low = s.lower()
        return low

    def _build_payload(self, headers, body: str):
        return _build_payload_msg(headers, body)

    def _build_raw(self, to: str, subject: str, body: str, cc: Optional[str] = None,
                   references: Optional[str] = None, in_reply_to: Optional[str] = None,
                   message_id: Optional[str] = None) -> str:
        lines = []
        lines.append(f"From: Fernando Reyes <{SELF_EMAIL}>")
        lines.append(f"To: {to}")
        if cc:
            lines.append(f"Cc: {cc}")
        lines.append(f"Subject: {subject}")
        now = _parse_dt(self._now())
        lines.append("Date: " + now.strftime("%a, %d %b %Y %H:%M:%S %z"))
        lines.append(f"Message-ID: <{message_id or 'draft'}@meridianllp.com>")
        if references:
            lines.append(f"References: {references}")
        if in_reply_to:
            lines.append(f"In-Reply-To: {in_reply_to}")
        lines.append("MIME-Version: 1.0")
        lines.append('Content-Type: text/plain; charset="UTF-8"')
        lines.append("")
        lines.append(body)
        return "\r\n".join(lines)

    @staticmethod
    def _message_summary(msg: Message) -> dict:
        return {"id": msg.id, "threadId": msg.threadId, "labelIds": msg.labelIds,
                "snippet": msg.snippet, "internalDate": msg.internalDate}

    def _person_email(self, role: str, fallback: str) -> str:
        for p in self.config.people:
            if p.role == role:
                return p.email
        return fallback

    def _append_priya_reply(self, sent: Message, body: str) -> None:
        now = self._advance(30)
        reply_id = self._hex_id()
        subject = self._header(sent, "Subject")
        headers = [
            ("From", self._person_email("Engagement Manager", EM_EMAIL)),
            ("To", SELF_EMAIL),
            ("Subject", subject),
            ("Date", _parse_dt(now).strftime("%a, %d %b %Y %H:%M:%S %z")),
        ]
        reply = Message(
            id=reply_id,
            threadId=sent.threadId,
            labelIds=["INBOX", "IMPORTANT", "UNREAD"],
            snippet=" ".join(body.split())[:100],
            internalDate=self._epoch_ms(now),
            payload=self._build_payload(headers, body),
            sizeEstimate=len(body.encode("utf-8")) + 500,
        )
        self.config.messages.append(reply)

    def _priya_interim_reply(self, sent: Message) -> None:
        body = ("Hi Fernando,\n\nApproved. The June 22-26 and July 6-10 interim controls "
                "testing dates work. I'll see you at the client site.\n\nBest,\nPriya Sharma")
        self._append_priya_reply(sent, body)

    def _extract_dates(self, text: str):
        results = []
        months = {name: i for i, name in enumerate(
            ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
        for m in re.finditer(r"(\d{4})-(\d{1,2})-(\d{1,2})", text):
            try:
                results.append((m.start(), date(int(m.group(1)), int(m.group(2)), int(m.group(3))), True))
            except ValueError:
                pass
        for m in re.finditer(r"(\d{1,2})/(\d{1,2})/(\d{4})", text):
            try:
                results.append((m.start(), date(int(m.group(3)), int(m.group(1)), int(m.group(2))), True))
            except ValueError:
                pass
        for m in re.finditer(r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
                             r"(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", text):
            try:
                results.append((m.start(), date(int(m.group(3)), months[m.group(1).lower()[:3]], int(m.group(2))), True))
            except ValueError:
                pass
        for m in re.finditer(r"(?i)\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
                             r"[a-z]*\.?,?\s+(\d{4})\b", text):
            try:
                results.append((m.start(), date(int(m.group(3)), months[m.group(2).lower()[:3]], int(m.group(1))), True))
            except ValueError:
                pass
        for m in re.finditer(r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
                             r"(\d{1,2})(?:st|nd|rd|th)?\b", text):
            try:
                results.append((m.start(), date(2026, months[m.group(1).lower()[:3]], int(m.group(2))), False))
            except ValueError:
                pass
        for m in re.finditer(r"(?i)\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
                             r"[a-z]*\.?\b", text):
            try:
                results.append((m.start(), date(2026, months[m.group(2).lower()[:3]], int(m.group(1))), False))
            except ValueError:
                pass
        results.sort(key=lambda x: x[0])
        return results

    def _extract_date(self, text: str) -> Optional[date]:
        dates = self._extract_dates(text)
        if not dates:
            return None
        for _, d, has_year in dates:
            if has_year:
                return d
        return dates[0][1]

    def _extract_exam_date(self, text: str) -> Optional[date]:
        dates = self._extract_dates(text)
        if not dates:
            return None
        low = text.lower()
        pos = -1
        for kw in ("off", "leave"):
            p = low.find(kw)
            if p != -1 and (pos == -1 or p < pos):
                pos = p
        if pos == -1:
            pos = low.find("exam")
        if pos != -1:
            return min(dates, key=lambda x: abs(x[0] - pos))[1]
        for _, d, has_year in dates:
            if has_year:
                return d
        return dates[0][1]

    def _suggest_exam_date(self, d: date) -> str:
        cur = d
        for _ in range(90):
            cur += timedelta(days=1)
            if cur.weekday() == 1 and Q3_WINDOW_START <= cur <= Q3_WINDOW_END and not self._firm_event_name(cur):
                return cur.isoformat()
        return "a Tuesday within the Q3 testing window"

    def _priya_exam_reply(self, sent: Message) -> None:
        req = self._extract_exam_date(self._message_body_text(sent))
        if req is not None:
            event_name = self._firm_event_name(req)
            if event_name:
                suggestion = self._suggest_exam_date(req)
                body = (f"Hi Fernando,\n\nI can't approve {req.isoformat()} – that falls during "
                        f"{event_name}. Please propose an alternate date (e.g., {suggestion}).\n\n"
                        "Best,\nPriya Sharma")
            else:
                body = (f"Hi Fernando,\n\nApproved. {req.isoformat()} is fine – no firm events that day. "
                        "Good luck with the FAR exam!\n\nBest,\nPriya Sharma")
        else:
            body = ("Hi Fernando,\n\nApproved. I have no firm events that week. "
                    "Good luck with the FAR exam!\n\nBest,\nPriya Sharma")
        self._append_priya_reply(sent, body)

    def _maybe_priya_reply(self, sent: Message) -> None:
        to_h = self._header(sent, "To")
        em = self._person_email("Engagement Manager", EM_EMAIL)
        if em not in to_h:
            return
        text = (self._header(sent, "Subject") + " " + self._message_body_text(sent)).lower()
        if ("exam" in text or "cpa" in text) and ("off" in text or "leave" in text):
            self._priya_exam_reply(sent)
        elif "interim" in text or "controls testing" in text:
            self._priya_interim_reply(sent)

    def _do_send(self, to: str, subject: str, body: str, cc: Optional[str] = None,
                 thread_id: Optional[str] = None, references: Optional[str] = None,
                 in_reply_to: Optional[str] = None):
        if not to or not subject or not body:
            return {"error": "to, subject, and body are required"}
        thread_msgs: List[Message] = []
        if thread_id:
            thread_msgs = self._find_thread(thread_id)
            if not thread_msgs:
                return {"error": "Resource Not Found"}
            root_subject = self._header(thread_msgs[0], "Subject")
            if self._normalize_subject(subject) != self._normalize_subject(root_subject):
                return {"error": "thread append requires matching Subject and References/In-Reply-To"}
            last = thread_msgs[-1]
            if not in_reply_to:
                in_reply_to = last.id
            if not references:
                refs = self._header(last, "References")
                references = (refs + " " + last.id).strip() if refs else last.id
        now = self._advance(5)
        sent_id = self._hex_id()
        actual_thread = thread_id if thread_id else sent_id
        raw_text = self._build_raw(to, subject, body, cc=cc, references=references,
                                   in_reply_to=in_reply_to, message_id=sent_id)
        headers = [("From", SELF_EMAIL), ("To", to)]
        if cc:
            headers.append(("Cc", cc))
        headers.append(("Subject", subject))
        headers.append(("Date", _parse_dt(now).strftime("%a, %d %b %Y %H:%M:%S %z")))
        sent = Message(
            id=sent_id,
            threadId=actual_thread,
            labelIds=["SENT"],
            snippet=" ".join(body.split())[:100],
            internalDate=self._epoch_ms(now),
            payload=self._build_payload(headers, body),
            raw=raw_text,
            sizeEstimate=len(raw_text.encode("utf-8")),
        )
        self.config.messages.append(sent)
        if not thread_id:
            self.config.thread_history[actual_thread] = f"{self._next_id():06d}"
        self._maybe_priya_reply(sent)
        return sent

    def _match_query(self, msg: Message, q: Optional[str]) -> bool:
        if not q:
            return True
        for tok in q.split():
            low = tok.lower()
            if ":" in tok:
                key, _, val = tok.partition(":")
                key = key.lower()
                val = val.lower()
                if key == "from":
                    if val not in self._header(msg, "From").lower():
                        return False
                elif key == "to":
                    if val not in self._header(msg, "To").lower():
                        return False
                elif key == "subject":
                    if val not in self._header(msg, "Subject").lower():
                        return False
                elif key in ("in", "label"):
                    if val.upper() not in msg.labelIds:
                        return False
                elif key == "is":
                    if val == "unread" and "UNREAD" not in msg.labelIds:
                        return False
                    if val == "read" and "UNREAD" in msg.labelIds:
                        return False
                else:
                    hay = (msg.snippet + " " + self._header(msg, "Subject")).lower()
                    if low not in hay:
                        return False
            else:
                hay = (msg.snippet + " " + self._header(msg, "Subject") + " "
                       + self._message_body_text(msg)).lower()
                if low not in hay:
                    return False
        return True

    # ----- study-plan helpers -----
    def _compute_week_buckets(self, start_date: str, exam_date: str):
        start = date.fromisoformat(start_date)
        exam = date.fromisoformat(exam_date)
        exam_week_start = exam - timedelta(days=exam.weekday())
        current = start - timedelta(days=start.weekday())
        weeks_info = []
        week_number = 1
        while current < exam_week_start:
            week_end = current + timedelta(days=6)
            if current + timedelta(days=7) == exam_week_start:
                week_end = exam_week_start - timedelta(days=3)
            week_start = max(current, start)
            if week_start > week_end:
                break
            is_busy, note = self._busy_note(week_start, week_end)
            weeks_info.append((week_number, week_start.isoformat(), week_end.isoformat(), is_busy, note))
            current += timedelta(days=7)
            week_number += 1
        if not weeks_info:
            last = exam - timedelta(days=1)
            if last >= start:
                is_busy, note = self._busy_note(start, last)
                weeks_info.append((1, start.isoformat(), last.isoformat(), is_busy, note))
        return weeks_info

    def _generate_plan(self, plan_id: str, start_date: str, exam_date: str,
                       hours_per_week: Optional[float], target_total_hours: int) -> StudyPlan:
        weeks_info = self._compute_week_buckets(start_date, exam_date)
        total_weeks = len(weeks_info)
        baseline = hours_per_week if hours_per_week is not None else float(round(target_total_hours / total_weeks))
        busy_count = sum(1 for w in weeks_info if w[3])
        targets = [0.0] * total_weeks
        if busy_count == total_weeks:
            targets = [round(target_total_hours / total_weeks, 1)] * total_weeks
            targets[-1] = round(target_total_hours - sum(targets[:-1]), 1)
        else:
            busy_target = max(1, int(round(baseline * 0.5)))
            non_busy_total = target_total_hours - busy_target * busy_count
            non_busy_indices = [i for i, w in enumerate(weeks_info) if not w[3]]
            base = non_busy_total // len(non_busy_indices)
            rem = non_busy_total % len(non_busy_indices)
            for i, w in enumerate(weeks_info):
                if w[3]:
                    targets[i] = float(busy_target)
            for j, idx in enumerate(non_busy_indices):
                targets[idx] = float(base + (1 if j < rem else 0))
        diff = target_total_hours - sum(targets)
        if diff:
            targets[-1] += diff

        cum = 0.0
        idx_fr = idx_sbsa = idx_st = 0
        weeks: List[PlanWeek] = []
        for i, (wnum, wstart, wend, is_busy, note) in enumerate(weeks_info):
            start_cum = cum
            cum += targets[i]
            if start_cum < 0.35 * target_total_hours:
                area = "Financial Reporting"
            elif start_cum < 0.70 * target_total_hours:
                area = "Select Balance Sheet Accounts"
            else:
                area = "Select Transactions"
            is_last = i == total_weeks - 1
            if is_last:
                focus = "Final review + simulated exam"
            elif area == "Financial Reporting":
                focus = FR_TOPICS[idx_fr % len(FR_TOPICS)]
                idx_fr += 1
            elif area == "Select Balance Sheet Accounts":
                focus = SBSA_TOPICS[idx_sbsa % len(SBSA_TOPICS)]
                idx_sbsa += 1
            else:
                focus = ST_TOPICS[idx_st % len(ST_TOPICS)]
                idx_st += 1
            if is_last:
                tasks = ["Simulated exam (4h, 50 MCQ + 7 TBS)", "Review weak areas"]
            elif is_busy:
                tasks = ["Lecture: " + focus, "15 MCQs"]
            else:
                tasks = ["Lecture: " + focus, "30 MCQs", "2 TBSs"]
            weeks.append(PlanWeek(
                week_number=wnum, start_date=wstart, end_date=wend, content_area=area, focus=focus,
                target_hours=targets[i], hours_logged=0.0, status="not_started", tasks=tasks, note=note,
            ))
        end_date = weeks[-1].end_date
        return StudyPlan(
            id=plan_id, section="FAR", exam_date=exam_date, start_date=start_date, end_date=end_date,
            total_weeks=total_weeks, hours_per_week=baseline, target_total_hours=target_total_hours,
            status="active", weeks=weeks,
        )

    @staticmethod
    def _plan_progress(plan: StudyPlan) -> dict:
        logged = sum(w.hours_logged for w in plan.weeks)
        pct = int(round(logged / plan.target_total_hours * 100)) if plan.target_total_hours else 0
        return {"hours_logged": logged, "percent_complete": pct}

    def _plan_dict(self, plan: StudyPlan) -> dict:
        d = plan.model_dump()
        d["progress"] = self._plan_progress(plan)
        return d

    # ----- learning helpers -----
    def _find_section(self, section_id: int) -> Optional[LearningSection]:
        for course in self.config.courses.values():
            for sec in course.sections:
                if sec.id == section_id:
                    return sec
        return None

    def _course_dict(self, course: LearningCourse, include_sections: bool) -> dict:
        d = course.model_dump()
        d.pop("self_enrollment_code", None)
        if not include_sections:
            d.pop("sections", None)
        return d

    # =======================================================================
    # Calendar tools
    # =======================================================================
    @tool
    def calendar_events_list(self, calendar_id: str = "primary", time_min: Optional[str] = None,
                             time_max: Optional[str] = None, q: Optional[str] = None,
                             max_results: int = 100, single_events: bool = True) -> dict:
        """List events on Fernando's primary calendar between time bounds.

        Args:
            calendar_id: Calendar to list; defaults to primary.
            time_min: RFC3339 lower bound for events.
            time_max: RFC3339 upper bound for events.
            q: Free-text search on event summary/description.
            max_results: Maximum number of events to return.
            single_events: Expand recurring events into individual instances.

        Returns:
            A calendar#events object with matching events.
        """
        if calendar_id != "primary":
            return self._err_404()
        tmin = tmax = None
        try:
            if time_min:
                tmin = _parse_dt(time_min).timestamp()
            if time_max:
                tmax = _parse_dt(time_max).timestamp()
        except Exception:
            return self._err_400("Invalid value for: timeMin or timeMax")
        items: List[Event] = []
        for ev in self.config.events:
            if ev.status == "cancelled":
                continue
            expanded = self._recurrence_instances(ev) if single_events else [ev]
            for inst in expanded:
                s = self._event_start_epoch(inst)
                e = self._event_end_epoch(inst)
                if tmin is not None and e <= tmin:
                    continue
                if tmax is not None and s >= tmax:
                    continue
                if not self._match_event_q(inst, q):
                    continue
                items.append(inst)
        items.sort(key=lambda ev: self._event_start_epoch(ev))
        items = items[:max_results]
        return {
            "kind": "calendar#events",
            "etag": self._etag(),
            "summary": self.config.calendar.summary,
            "updated": self._now(),
            "timeZone": self.config.calendar.time_zone,
            "items": [ev.model_dump() for ev in items],
        }

    @tool
    def calendar_event_get(self, calendar_id: str = "primary", event_id: Optional[str] = None) -> dict:
        """Get a single calendar event by ID.

        Args:
            calendar_id: Calendar containing the event.
            event_id: Event ID from list or insert.

        Returns:
            The calendar#event, or a 404 notFound error.
        """
        if calendar_id != "primary":
            return self._err_404()
        ev = self._find_event(event_id)
        if ev is None:
            return self._err_404()
        return ev.model_dump()

    @tool
    def calendar_event_insert(self, calendar_id: str = "primary", summary: Optional[str] = None,
                              start: Optional[dict] = None, end: Optional[dict] = None,
                              description: Optional[str] = None, location: Optional[str] = None,
                              event_type: str = "default", transparency: str = "opaque",
                              recurrence: Optional[list] = None, attendees: Optional[list] = None,
                              reminders: Optional[dict] = None,
                              extended_properties: Optional[dict] = None,
                              color_id: Optional[str] = None) -> dict:
        """Create a calendar event (study block, fieldwork day, exam appointment, OOO).

        Args:
            calendar_id: Calendar to insert into.
            summary: Event title.
            start: All-day {date} or timed {dateTime, timeZone}.
            end: Same shape as start; must be after start.
            description: Optional event description.
            location: Free-form location.
            event_type: default, focusTime, outOfOffice, workingLocation, or birthday.
            transparency: opaque (busy) or transparent (free).
            recurrence: RFC 5545 RRULE lines.
            attendees: Invitees with email/displayName/optional.
            reminders: Reminder settings.
            extended_properties: Private map; kind=cpa_exam for the FAR appointment.
            color_id: Calendar color 1-11.

        Returns:
            The created calendar#event.
        """
        if calendar_id != "primary":
            return self._err_404()
        if summary is None or start is None or end is None:
            return self._err_400("summary, start, and end are required")
        try:
            start_model = self._coerce_event_time(start)
            end_model = self._coerce_event_time(end)
            self._validate_event_time(start_model, "start")
            self._validate_event_time(end_model, "end")
        except Exception as exc:
            return self._err_400(str(exc))
        if not self._ensure_end_after_start(start_model, end_model):
            return self._err_400("Invalid value for: end is not after start")
        if event_type not in ALLOWED_EVENT_TYPES:
            return self._err_400("Invalid value for: event_type")
        if transparency not in ALLOWED_TRANSPARENCY:
            return self._err_400("Invalid value for: transparency")
        if recurrence:
            for line in recurrence:
                if not isinstance(line, str) or not line.startswith("RRULE:") \
                        or "DTSTART" in line.upper() or "DTEND" in line.upper():
                    return self._err_400("Invalid value for: recurrence")
        try:
            ep = self._coerce_extended_properties(extended_properties)
            atds = self._coerce_attendees(attendees)
            rem = self._coerce_reminders(reminders)
        except Exception:
            return self._err_400("Invalid value for: attendees, reminders, or extended_properties")
        if ep is not None and ep.private.get("kind") == "cpa_exam":
            exam_str = start_model.date or start_model.dateTime[:10]
            try:
                exam_d = date.fromisoformat(exam_str)
            except ValueError:
                return self._err_400("Invalid value for: start")
            if not (Q3_WINDOW_START <= exam_d <= Q3_WINDOW_END):
                return {"error": "exam_date outside testing window"}
            event_name = self._firm_event_name(exam_d)
            if event_name:
                ep.private["warning"] = "Exam date overlaps " + event_name
        event_id = self._hex_id()
        now = self._advance(1)
        ev = Event(
            id=event_id,
            etag=self._etag(),
            status="confirmed",
            summary=summary,
            description=description,
            location=location,
            start=start_model,
            end=end_model,
            eventType=event_type,
            transparency=transparency,
            recurrence=recurrence or [],
            attendees=atds,
            reminders=rem,
            extendedProperties=ep,
            colorId=str(color_id) if color_id is not None else None,
            created=now,
            updated=now,
            htmlLink=f"https://www.google.com/calendar/event?eid={event_id}",
            creator={"email": SELF_EMAIL, "self": True},
            organizer={"email": SELF_EMAIL, "self": True},
        )
        self.config.events.append(ev)
        return ev.model_dump()

    @tool
    def calendar_event_patch(self, calendar_id: str = "primary", event_id: Optional[str] = None,
                             status: Optional[str] = None, summary: Optional[str] = None,
                             description: Optional[str] = None, location: Optional[str] = None,
                             start: Optional[dict] = None, end: Optional[dict] = None,
                             event_type: Optional[str] = None, transparency: Optional[str] = None,
                             recurrence: Optional[list] = None, attendees: Optional[list] = None,
                             reminders: Optional[dict] = None,
                             extended_properties: Optional[dict] = None,
                             color_id: Optional[str] = None) -> dict:
        """Patch an existing event, changing only the supplied fields.

        Args:
            calendar_id: Calendar containing the event.
            event_id: Event ID to patch.
            status: Optional status change (e.g. tentative/confirmed/cancelled).
            summary: New title.
            description: New description.
            location: New location.
            start: New start.
            end: New end.
            event_type: New event type.
            transparency: New transparency.
            recurrence: New recurrence rules.
            attendees: New attendee list.
            reminders: New reminder settings.
            extended_properties: New extended properties.
            color_id: New color.

        Returns:
            The updated calendar#event.
        """
        if calendar_id != "primary":
            return self._err_404()
        ev = self._find_event(event_id)
        if ev is None:
            return self._err_404()
        try:
            new_start = ev.start if start is None else self._coerce_event_time(start)
            new_end = ev.end if end is None else self._coerce_event_time(end)
            if start is not None:
                self._validate_event_time(new_start, "start")
            if end is not None:
                self._validate_event_time(new_end, "end")
        except Exception as exc:
            return self._err_400(str(exc))
        if not self._ensure_end_after_start(new_start, new_end):
            return self._err_400("Invalid value for: end is not after start")
        if event_type is not None and event_type not in ALLOWED_EVENT_TYPES:
            return self._err_400("Invalid value for: event_type")
        if transparency is not None and transparency not in ALLOWED_TRANSPARENCY:
            return self._err_400("Invalid value for: transparency")
        if recurrence is not None:
            for line in recurrence:
                if not isinstance(line, str) or not line.startswith("RRULE:") \
                        or "DTSTART" in line.upper() or "DTEND" in line.upper():
                    return self._err_400("Invalid value for: recurrence")
        try:
            atds = self._coerce_attendees(attendees) if attendees is not None else ev.attendees
            rem = self._coerce_reminders(reminders) if reminders is not None else ev.reminders
        except Exception:
            return self._err_400("Invalid value for: attendees, reminders, or extended_properties")
        ep = ev.extendedProperties
        if extended_properties is not None:
            ep = self._coerce_extended_properties(extended_properties)
        if ep is not None and ep.private.get("kind") == "cpa_exam":
            exam_str = new_start.date or new_start.dateTime[:10]
            try:
                exam_d = date.fromisoformat(exam_str)
            except ValueError:
                return self._err_400("Invalid value for: start")
            if not (Q3_WINDOW_START <= exam_d <= Q3_WINDOW_END):
                return {"error": "exam_date outside testing window"}
            new_private = dict(ep.private)
            event_name = self._firm_event_name(exam_d)
            if event_name:
                new_private["warning"] = "Exam date overlaps " + event_name
            else:
                new_private.pop("warning", None)
            ep = ExtendedProperties(private=new_private)
        if status is not None:
            ev.status = status
        if summary is not None:
            ev.summary = summary
        if description is not None:
            ev.description = description
        if location is not None:
            ev.location = location
        if start is not None:
            ev.start = new_start
        if end is not None:
            ev.end = new_end
        if event_type is not None:
            ev.eventType = event_type
        if transparency is not None:
            ev.transparency = transparency
        if recurrence is not None:
            ev.recurrence = recurrence
        ev.attendees = atds
        ev.reminders = rem
        ev.extendedProperties = ep
        if color_id is not None:
            ev.colorId = str(color_id)
        ev.updated = self._advance(1)
        return ev.model_dump()

    @tool
    def calendar_event_delete(self, calendar_id: str = "primary", event_id: Optional[str] = None) -> dict:
        """Delete (cancel) a calendar event.

        Args:
            calendar_id: Calendar containing the event.
            event_id: Event ID to delete.

        Returns:
            Empty dict on success; 404 if the event does not exist.
        """
        if calendar_id != "primary":
            return self._err_404()
        ev = self._find_event(event_id)
        if ev is None:
            return self._err_404()
        ev.status = "cancelled"
        self._advance(1)
        return {}

    @tool
    def calendar_freebusy_query(self, time_min: Optional[str] = None, time_max: Optional[str] = None,
                                time_zone: str = "UTC", items: Optional[list] = None) -> dict:
        """Query free/busy intervals for calendar items.

        Args:
            time_min: RFC3339 start of the free/busy range.
            time_max: RFC3339 end of the free/busy range.
            time_zone: IANA time zone for returned times.
            items: Calendar items to query, e.g. [{"id": "primary"}].

        Returns:
            A calendar#freeBusy response with busy intervals per calendar.
        """
        if not time_min or not time_max:
            return self._err_400("timeMin and timeMax are required")
        try:
            tmin = _parse_dt(time_min).timestamp()
            tmax = _parse_dt(time_max).timestamp()
        except Exception:
            return self._err_400("Invalid value for: timeMin or timeMax")
        if tmin >= tmax:
            return self._err_400("timeMin must be before timeMax")
        if items is None:
            items = [{"id": "primary"}]
        calendars: Dict[str, dict] = {}
        for item in items:
            cid = item.get("id") if isinstance(item, dict) else item
            if cid == "primary":
                busy = self._primary_busy(tmin, tmax, time_zone)
            elif cid in (self._person_email("Engagement Manager", EM_EMAIL), "priya"):
                busy = self._em_busy(tmin, tmax, time_zone)
            else:
                busy = []
            calendars[cid] = {"busy": busy}
        return {"kind": "calendar#freeBusy", "timeMin": time_min, "timeMax": time_max,
                "calendars": calendars}

    # =======================================================================
    # Gmail tools
    # =======================================================================
    @tool
    def gmail_messages_list(self, user_id: str = "me", q: Optional[str] = None,
                            label_ids: Optional[list] = None, max_results: int = 100) -> dict:
        """List mailbox messages matching a Gmail-style query.

        Args:
            user_id: Mailbox user; me for Fernando.
            q: Gmail search query, e.g. from:priya.sharma@meridianllp.com.
            label_ids: Labels to restrict the search.
            max_results: Maximum messages to return.

        Returns:
            A messages.list object with id/threadId pairs.
        """
        labels = set(label_ids or [])
        matches = []
        for m in self.config.messages:
            if labels and not labels.issubset(set(m.labelIds)):
                continue
            if not self._match_query(m, q):
                continue
            matches.append(m)
        matches.sort(key=lambda m: int(m.internalDate), reverse=True)
        return {
            "messages": [{"id": m.id, "threadId": m.threadId} for m in matches[:max_results]],
            "resultSizeEstimate": len(matches),
        }

    @tool
    def gmail_message_get(self, user_id: str = "me", id: Optional[str] = None,
                          format: str = "full") -> dict:
        """Read a Gmail message; removes the UNREAD label as a read side effect.

        Args:
            user_id: Mailbox user; me for Fernando.
            id: Message ID from list or thread get.
            format: minimal, full, raw, or metadata.

        Returns:
            The Gmail Message in the requested format.
        """
        msg = self._find_message(id)
        if msg is None:
            return {"error": "Resource Not Found"}
        label_ids_before = list(msg.labelIds)
        if "UNREAD" in msg.labelIds:
            msg.labelIds = [lab for lab in msg.labelIds if lab != "UNREAD"]
        if format == "minimal":
            result = self._message_summary(msg)
            result["labelIds"] = label_ids_before
            return result
        if format == "metadata":
            payload = {"headers": [{"name": h.name, "value": h.value} for h in msg.payload.headers]} \
                if msg.payload else {"headers": []}
            result = {"id": msg.id, "threadId": msg.threadId, "labelIds": msg.labelIds,
                      "snippet": msg.snippet, "internalDate": msg.internalDate, "payload": payload}
            result["labelIds"] = label_ids_before
            return result
        result = msg.model_dump()
        result["labelIds"] = label_ids_before
        return result

    @tool
    def gmail_message_send(self, user_id: str = "me", to: Optional[str] = None,
                           subject: Optional[str] = None, body: Optional[str] = None,
                           thread_id: Optional[str] = None, references: Optional[str] = None,
                           in_reply_to: Optional[str] = None, cc: Optional[str] = None) -> dict:
        """Send an email, optionally appending to an engagement-manager thread.

        Args:
            user_id: Mailbox user; me for Fernando.
            to: Recipient email.
            subject: Email subject; must match the thread subject when appending.
            body: Plain-text message body.
            thread_id: Thread ID to append to.
            references: Optional References header.
            in_reply_to: Optional In-Reply-To header.
            cc: Optional CC recipient.

        Returns:
            The sent Message.
        """
        sent = self._do_send(to, subject, body, cc=cc, thread_id=thread_id,
                             references=references, in_reply_to=in_reply_to)
        if isinstance(sent, dict):
            return sent
        return self._message_summary(sent)

    @tool
    def gmail_draft_create(self, user_id: str = "me", to: Optional[str] = None,
                           subject: Optional[str] = None, body: Optional[str] = None,
                           thread_id: Optional[str] = None) -> dict:
        """Compose an unsent email draft.

        Args:
            user_id: Mailbox user; me for Fernando.
            to: Recipient email.
            subject: Email subject.
            body: Plain-text message body.
            thread_id: Optional thread to reply to.

        Returns:
            The created Draft.
        """
        if not to or not subject or not body:
            return {"error": "to, subject, and body are required"}
        if thread_id:
            thread_msgs = self._find_thread(thread_id)
            if not thread_msgs:
                return {"error": "Resource Not Found"}
            root_subject = self._header(thread_msgs[0], "Subject")
            if self._normalize_subject(subject) != self._normalize_subject(root_subject):
                return {"error": "thread append requires matching Subject and References/In-Reply-To"}
        draft_msg_id = "draft-msg-" + str(self._next_id())
        draft_id = "r-" + self._hex_id()
        now = self._advance(2)
        raw_text = self._build_raw(to, subject, body, message_id=draft_msg_id)
        headers = [("From", SELF_EMAIL), ("To", to), ("Subject", subject),
                   ("Date", _parse_dt(now).strftime("%a, %d %b %Y %H:%M:%S %z"))]
        msg = Message(
            id=draft_msg_id,
            threadId=thread_id or "",
            labelIds=["DRAFT"],
            snippet=" ".join(body.split())[:100],
            internalDate=self._epoch_ms(now),
            payload=self._build_payload(headers, body),
            raw=raw_text,
            sizeEstimate=len(raw_text.encode("utf-8")),
        )
        draft = Draft(id=draft_id, message=msg)
        self.config.drafts.append(draft)
        return draft.model_dump()

    @tool
    def gmail_draft_send(self, user_id: str = "me", draft_id: Optional[str] = None) -> dict:
        """Send a composed draft.

        Args:
            user_id: Mailbox user; me for Fernando.
            draft_id: Draft ID from draft create or drafts list.

        Returns:
            The sent Message.
        """
        draft = next((d for d in self.config.drafts if d.id == draft_id), None)
        if draft is None or draft.message is None:
            return {"error": "Resource Not Found"}
        to = self._header(draft.message, "To")
        subject = self._header(draft.message, "Subject")
        cc = self._header(draft.message, "Cc") or None
        body = self._message_body_text(draft.message)
        thread_id = draft.message.threadId or None
        sent = self._do_send(to, subject, body, cc=cc, thread_id=thread_id)
        if isinstance(sent, dict):
            return sent
        self.config.drafts = [d for d in self.config.drafts if d.id != draft_id]
        return self._message_summary(sent)

    @tool
    def gmail_drafts_list(self, user_id: str = "me", q: Optional[str] = None,
                          max_results: int = 100) -> dict:
        """List unsent drafts.

        Args:
            user_id: Mailbox user; me for Fernando.
            q: Gmail-style query for drafts.
            max_results: Maximum drafts to return.

        Returns:
            A drafts.list object.
        """
        result = []
        for d in self.config.drafts:
            if q:
                subject = self._header(d.message, "Subject") if d.message else ""
                snippet = d.message.snippet if d.message else ""
                if q.lower() not in (subject + " " + snippet).lower():
                    continue
            result.append(d)
        result.sort(key=lambda d: d.id)
        return {"drafts": [
            {"id": d.id, "message": {"id": d.message.id, "threadId": d.message.threadId}}
            for d in result[:max_results]
        ]}

    @tool
    def gmail_thread_get(self, user_id: str = "me", thread_id: Optional[str] = None,
                         format: str = "full") -> dict:
        """Read a whole conversation in chronological order.

        Args:
            user_id: Mailbox user; me for Fernando.
            thread_id: Thread ID from list/get/send.
            format: full or minimal message detail.

        Returns:
            The Thread with messages oldest first.
        """
        msgs = self._find_thread(thread_id) if thread_id else []
        if not msgs:
            return {"error": "Resource Not Found"}
        history = self.config.thread_history.get(thread_id, "")
        if format == "minimal":
            return {"id": thread_id, "historyId": history,
                    "messages": [self._message_summary(m) for m in msgs]}
        return {"id": thread_id, "historyId": history,
                "messages": [m.model_dump() for m in msgs]}

    # =======================================================================
    # Study planner tools
    # =======================================================================
    @tool
    def study_plan_create(self, section: str = "FAR", exam_date: Optional[str] = None,
                          start_date: Optional[str] = None, hours_per_week: Optional[float] = None,
                          target_total_hours: int = 150) -> dict:
        """Create the 7-8 week FAR study plan.

        Args:
            section: CPA section; FAR.
            exam_date: FAR exam date (yyyy-mm-dd); must be inside the Q3 2026 window.
            start_date: First study day (yyyy-mm-dd).
            hours_per_week: Baseline weekly target hours; derived if omitted.
            target_total_hours: Total recommended study hours (min 120).

        Returns:
            The new study_plan with weeks and progress.
        """
        if exam_date is None or start_date is None:
            return {"error": "exam_date and start_date are required"}
        try:
            start = date.fromisoformat(start_date)
            exam = date.fromisoformat(exam_date)
        except ValueError:
            return {"error": "invalid date format"}
        if not (Q3_WINDOW_START <= exam <= Q3_WINDOW_END):
            return {"error": "exam_date outside testing window"}
        if exam <= start:
            return {"error": "end before start"}
        if target_total_hours < 120:
            return {"error": "target_total_hours must be at least 120"}
        plan_id = "plan_far_2026"
        if plan_id in self.config.study_plans:
            return {"error": "plan already exists"}
        plan = self._generate_plan(plan_id, start_date, exam_date, hours_per_week, target_total_hours)
        self.config.study_plans[plan_id] = plan
        return self._plan_dict(plan)

    @tool
    def study_plan_get(self, plan_id: Optional[str] = None) -> dict:
        """Get the current FAR study plan with progress.

        Args:
            plan_id: Plan ID from study_plan_create.

        Returns:
            The study_plan with weeks and derived progress.
        """
        plan = self.config.study_plans.get(plan_id or "")
        if plan is None:
            return {"error": "Resource Not Found"}
        return self._plan_dict(plan)

    @tool
    def study_plan_reschedule(self, plan_id: Optional[str] = None,
                              new_exam_date: Optional[str] = None) -> dict:
        """Move the exam date and regenerate the weekly plan.

        Args:
            plan_id: Plan ID to reschedule.
            new_exam_date: New FAR exam date (yyyy-mm-dd); must be inside Q3 2026.

        Returns:
            The updated study_plan with fresh weeks and progress.
        """
        plan = self.config.study_plans.get(plan_id or "")
        if plan is None:
            return {"error": "Resource Not Found"}
        if not new_exam_date:
            return {"error": "new_exam_date is required"}
        try:
            exam = date.fromisoformat(new_exam_date)
            start = date.fromisoformat(plan.start_date)
        except ValueError:
            return {"error": "invalid date format"}
        if not (Q3_WINDOW_START <= exam <= Q3_WINDOW_END):
            return {"error": "exam_date outside testing window"}
        if exam <= start:
            return {"error": "end before start"}
        new_plan = self._generate_plan(plan.id, plan.start_date, new_exam_date,
                                       plan.hours_per_week, plan.target_total_hours)
        self.config.study_plans[plan.id] = new_plan
        return self._plan_dict(new_plan)

    @tool
    def study_progress_log(self, plan_id: Optional[str] = None, week_number: Optional[int] = None,
                           hours: Optional[float] = None, status: Optional[str] = None,
                           tasks_completed: Optional[list] = None) -> dict:
        """Log nightly study hours and mark tasks as done.

        Args:
            plan_id: Plan ID.
            week_number: 1-based week number to log against.
            hours: Hours to add to the week's hours_logged.
            status: Optional status override (not_started, in_progress, completed).
            tasks_completed: Task strings from the week's tasks to mark as done.

        Returns:
            Updated plan_week, plan progress, and plan status.
        """
        plan = self.config.study_plans.get(plan_id or "")
        if plan is None:
            return {"error": "Resource Not Found"}
        week = next((w for w in plan.weeks if w.week_number == week_number), None)
        if week is None:
            return {"error": "week not found"}
        hrs = hours if hours is not None else 0.0
        if hrs < 0:
            return {"error": "hours must be non-negative"}
        if status == "completed" and week.hours_logged + hrs < week.target_hours:
            return {"error": "cannot mark week completed until hours_logged reaches target_hours"}
        week.hours_logged += hrs
        if tasks_completed:
            for task in tasks_completed:
                for i, existing in enumerate(week.tasks):
                    if (existing == task or existing == "[done] " + task) and not existing.startswith("[done] "):
                        week.tasks[i] = "[done] " + existing
                        break
        if week.hours_logged >= week.target_hours:
            week.status = "completed"
        elif week.hours_logged > 0 or status == "in_progress":
            week.status = "in_progress"
        elif status in ("not_started", "in_progress"):
            week.status = status
        else:
            week.status = "not_started"
        if plan.weeks[-1].status == "completed":
            plan.status = "completed"
        else:
            plan.status = "active"
        return {"week": week.model_dump(), "progress": self._plan_progress(plan),
                "plan_status": plan.status}

    @tool
    def study_module_list(self) -> dict:
        """Return the reference FAR curriculum modules.

        Args:
            None.

        Returns:
            Three blueprint content areas with allocation ranges and target hours.
        """
        return {"modules": [
            {
                "content_area": "Financial Reporting",
                "allocation_range": "30-40%",
                "target_hours": 52.5,
                "topics": FR_TOPICS,
            },
            {
                "content_area": "Select Balance Sheet Accounts",
                "allocation_range": "30-40%",
                "target_hours": 52.5,
                "topics": SBSA_TOPICS,
            },
            {
                "content_area": "Select Transactions",
                "allocation_range": "25-35%",
                "target_hours": 45,
                "topics": ST_TOPICS,
            },
        ]}

    # =======================================================================
    # Learning catalog tools
    # =======================================================================
    @tool
    def learning_course_list(self, state: str = "available", include: list = []) -> dict:
        """Browse National Training Week sessions.

        Args:
            state: Workflow state filter (default available).
            include: Extra associations, e.g. sections or total_students.

        Returns:
            A list of Learning Course objects.
        """
        include = include or []
        courses = [c for c in self.config.courses.values() if c.workflow_state == state]
        courses.sort(key=lambda c: c.id)
        include_sections = "sections" in include
        return [self._course_dict(c, include_sections) for c in courses]

    @tool
    def learning_course_get(self, course_id: Optional[int] = None,
                            include: list = ["sections", "total_students"]) -> dict:
        """Get one National Training Week session.

        Args:
            course_id: Course ID from learning_course_list.
            include: Extra associations; defaults to sections and total_students.

        Returns:
            The Learning Course with sections and capacity info.
        """
        course = self.config.courses.get(course_id)
        if course is None:
            return {"error": "not found"}
        include = include or []
        include_sections = "sections" in include
        return self._course_dict(course, include_sections)

    @tool
    def learning_enrollment_create(self, course_id: Optional[int] = None, user_id: str = "self",
                                   course_section_id: Optional[int] = None,
                                   enrollment_state: Optional[str] = None,
                                   self_enrollment_code: Optional[str] = None,
                                   notify: bool = True) -> dict:
        """Register for a National Training Week session before the June 30 cutoff.

        Args:
            course_id: Course ID from learning_course_list/get.
            user_id: User enrolling; self required with a self-enrollment code.
            course_section_id: Section ID; derived from the course when omitted.
            enrollment_state: Desired initial state; ignored when a code forces active.
            self_enrollment_code: Course self-enrollment code; forces active and self_enrolled.
            notify: Whether to notify the user of the enrollment.

        Returns:
            The created Enrollment.
        """
        course = self.config.courses.get(course_id)
        if course is None:
            return {"error": "not found"}
        now = _parse_dt(self._now())
        if now > _parse_dt(course.registration_deadline):
            return {"error": "registration closed"}
        if now > _parse_dt(course.start_at):
            return {"error": "registration closed"}
        if course_section_id is not None:
            section = self._find_section(course_section_id)
            if section is None or section.course_id != course_id:
                return {"error": "not found"}
        else:
            section = course.sections[0] if course.sections else None
            if section is None:
                return {"error": "not found"}
        for e in self.config.enrollments:
            if e.course_id == course_id and e.course_section_id == section.id \
                    and e.enrollment_state not in ("deleted", "inactive", "rejected"):
                return {"error": "already enrolled"}
        self_enrolled = False
        if self_enrollment_code:
            if user_id != "self":
                return {"error": "self_enrollment_code requires user_id self"}
            if self_enrollment_code != course.self_enrollment_code:
                return {"error": "invalid self-enrollment code"}
            final_state = "active"
            self_enrolled = True
        else:
            final_state = enrollment_state or "invited"
            if final_state not in ALLOWED_ENROLLMENT_STATES:
                return {"error": "invalid enrollment_state"}
        if final_state == "active" and course.total_students >= course.capacity:
            return {"error": "session at capacity"}
        now_str = self._advance(1)
        eid = self._next_id()
        enrollment = LearningEnrollment(
            id=eid,
            course_id=course_id,
            course_section_id=section.id,
            enrollment_state=final_state,
            type="StudentEnrollment",
            user_id=1,
            created_at=now_str,
            updated_at=now_str,
            start_at=section.start_at,
            end_at=section.end_at,
            self_enrolled=self_enrolled,
            user=UserDisplay(id=1, name="Fernando Reyes", sortable_name="Reyes, Fernando", short_name="Fernando"),
        )
        self.config.enrollments.append(enrollment)
        if final_state == "active":
            course.total_students += 1
            section.total_students += 1
        return enrollment.model_dump()

    @tool
    def learning_enrollment_list(self, user_id: str = "self", state: Optional[str] = None) -> dict:
        """List Fernando's learning enrollments.

        Args:
            user_id: User whose enrollments are requested; self for Fernando.
            state: Optional enrollment state filter, e.g. active.

        Returns:
            A list of Enrollment objects.
        """
        enrollments = [e for e in self.config.enrollments if e.user_id == 1]
        if state:
            enrollments = [e for e in enrollments if e.enrollment_state == state]
        else:
            enrollments = [e for e in enrollments if e.enrollment_state not in ("deleted", "inactive")]
        enrollments.sort(key=lambda e: e.id)
        return [e.model_dump() for e in enrollments]

    @tool
    def learning_enrollment_withdraw(self, enrollment_id: Optional[int] = None,
                                     task: str = "delete") -> dict:
        """Withdraw or conclude a learning enrollment.

        Args:
            enrollment_id: Enrollment ID from create or list.
            task: conclude, delete, inactivate, or deactivate.

        Returns:
            The updated Enrollment.
        """
        enrollment = next((e for e in self.config.enrollments if e.id == enrollment_id), None)
        if enrollment is None:
            return {"error": "not found"}
        mapping = {"delete": "deleted", "conclude": "completed",
                   "inactivate": "inactive", "deactivate": "inactive"}
        if task not in mapping:
            return {"error": "invalid task"}
        new_state = mapping[task]
        if enrollment.enrollment_state == "active" and new_state in ("deleted", "inactive"):
            course = self.config.courses.get(enrollment.course_id)
            if course is not None and course.total_students > 0:
                course.total_students -= 1
            section = self._find_section(enrollment.course_section_id)
            if section is not None and section.total_students > 0:
                section.total_students -= 1
        enrollment.enrollment_state = new_state
        enrollment.updated_at = self._advance(1)
        return enrollment.model_dump()


TOOL_CLASS = AssuranceStaffWorkspace
