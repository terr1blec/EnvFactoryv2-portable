"""Deadline-driven cookout coordination for the Trailblazers & Smoke Ring Crew.

Three faithful surfaces mirror how the organizer actually coordinates:
  * WhatsApp Cloud API group thread (replies, polls, reactions),
  * Google Calendar v3 event (RSVP source of truth + headcount lock),
  * Google Sheets v4 menu/sign-up spreadsheet (live SUMIF quantity math).

Workflow: check replies, chase stragglers, lock the headcount, finalize menu
quantities, and verify the grocery list before Friday 2026-08-21 18:00 CT.
"""

import base64
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Deterministic helpers (no wall clock, no hash(), no random)
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _parse_ts(value: str) -> datetime:
    """Parse an RFC3339 timestamp into an aware datetime."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _fmt_num(value):
    """Render integral floats as ints so 24.0 displays as 24."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _wamid(label: str) -> str:
    """Deterministic WhatsApp-style message id: wamid.<base64url>."""
    raw = base64.urlsafe_b64encode(label.encode("utf-8")).decode("ascii")
    return "wamid." + raw


def _is_single_emoji(value: str) -> bool:
    """Accept a single (possibly multi-codepoint) emoji character."""
    if not isinstance(value, str) or value != value.strip() or not value:
        return False
    if len(value) > 16:
        return False
    return any(ord(ch) > 0x2FFF for ch in value)


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class ThreadOwner(BaseModel):
    """Organizer contact stored on the thread container."""

    name: str = Field(..., description="Owner display name")
    phone: str = Field(..., description="Owner WhatsApp wa_id in E.164 format")


class ThreadParticipant(BaseModel):
    """One crew member in the group thread roster."""

    name: str = Field(..., description="Display name")
    phone: str = Field(..., description="WhatsApp wa_id in E.164 format")
    affiliation: Literal["organizer", "smoke_ring", "trailblazers"] = Field(
        ..., description="Crew affiliation"
    )
    role: Literal["admin", "member"] = Field(..., description="Group role")


class Thread(BaseModel):
    """Pre-existing WhatsApp group container holding the roster and message log."""

    id: str = Field(default="g_trailblazers_smoke_ring", description="Environment thread id")
    name: str = Field(
        default="Trailblazers & Smoke Ring Crew",
        description="Group title (at most 256 chars)",
    )
    description: str = Field(
        default="Saturday cookout — headcount + menu",
        description="Group purpose text",
    )
    owner: ThreadOwner = Field(
        default_factory=lambda: ThreadOwner(name="Jordan Alvarez", phone="+15550142201"),
        description="Group admin (the organizer)",
    )
    participants: List[ThreadParticipant] = Field(
        default_factory=list, description="13 crew members as participants"
    )
    created_at: str = Field(
        default="2026-08-10T12:00:00-05:00", description="RFC3339 group creation time"
    )
    last_activity: str = Field(
        default="2026-08-19T08:00:00-05:00",
        description="RFC3339 time of the newest message",
    )


class TextContent(BaseModel):
    """WhatsApp text payload."""

    body: str = Field(..., description="Message body (at most 4096 chars)")


class PollQuestion(BaseModel):
    """WhatsApp poll question payload."""

    text: str = Field(..., description="Question text (at most 100 chars)")


class PollOption(BaseModel):
    """WhatsApp poll option payload."""

    id: str = Field(..., description="Option id string, e.g. '1'")
    description: str = Field(..., description="Option text (at most 100 chars)")


class PollContent(BaseModel):
    """WhatsApp poll payload."""

    question: PollQuestion = Field(..., description="Poll question")
    options: List[PollOption] = Field(..., description="Poll options (2-12)")


class ReactionContent(BaseModel):
    """WhatsApp reaction payload."""

    message_id: str = Field(..., description="Target message id")
    emoji: str = Field(..., description="Single emoji")


class ContextContent(BaseModel):
    """WhatsApp reply-to context payload."""

    message_id: str = Field(..., description="Replied-to message id")


class ReactionEntry(BaseModel):
    """One derived reaction on a message (one entry per author)."""

    emoji: str = Field(..., description="Emoji character")
    author: str = Field(..., description="Display name who reacted")
    added_at: str = Field(..., description="RFC3339 time the reaction was added")


class Message(BaseModel):
    """Faithful WhatsApp Cloud API message object inside the thread."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(..., description="WhatsApp message id in wamid.<base64url> format")
    index: int = Field(..., ge=1, description="Monotonic thread position")
    author: str = Field(..., description="Resolved display name; 'you' for the organizer")
    from_: Optional[str] = Field(
        default=None, alias="from", description="Sender wa_id in E.164 format"
    )
    timestamp: str = Field(..., description="RFC3339 message time")
    type: Literal["text", "poll", "reaction"] = Field(
        ..., description="Content type (media/templates excluded)"
    )
    text: Optional[TextContent] = Field(default=None, description="Text content")
    poll: Optional[PollContent] = Field(default=None, description="Poll content")
    reaction: Optional[ReactionContent] = Field(default=None, description="Reaction content")
    context: Optional[ContextContent] = Field(
        default=None, description="Reply-to context; must reference an existing message"
    )
    reactions: List[ReactionEntry] = Field(
        default_factory=list, description="Derived reactions, one entry per author"
    )


class PollVote(BaseModel):
    """Simulated inbound WhatsApp poll vote (WhatsApp exposes no GET for tallies)."""

    message_id: str = Field(..., description="The poll message this vote belongs to")
    voter: str = Field(..., description="Crew member display name who voted")
    option_id: str = Field(..., description="Selected poll option id, e.g. '1'")
    voted_at: str = Field(..., description="RFC3339 time the vote was cast")


class EventDateTime(BaseModel):
    """Google Calendar start/end datetime."""

    dateTime: str = Field(..., description="RFC3339 date-time")
    timeZone: str = Field(..., description="IANA time zone")


class EventPerson(BaseModel):
    """Google Calendar creator/organizer person."""

    model_config = ConfigDict(populate_by_name=True)

    id: Optional[str] = Field(default=None, description="Calendar resource id")
    email: str = Field(..., description="Email address")
    displayName: str = Field(default="", description="Display name")
    self_: Optional[bool] = Field(
        default=False, alias="self", description="Whether this is the calendar owner"
    )


class CalendarAttendee(BaseModel):
    """Google Calendar event attendee."""

    id: Optional[str] = Field(default=None, description="Attendee resource id")
    email: str = Field(..., description="Email address")
    displayName: Optional[str] = Field(default=None, description="Display name")
    responseStatus: Literal["needsAction", "declined", "tentative", "accepted"] = Field(
        default="needsAction", description="RSVP response status"
    )
    additionalGuests: Optional[int] = Field(
        default=None, ge=0, description="Number of additional guests"
    )
    optional: Optional[bool] = Field(default=None, description="Optional attendee flag")


class ExtendedProperties(BaseModel):
    """Google Calendar extended properties (private values must be strings)."""

    private: Dict[str, str] = Field(
        default_factory=dict, description="Private extended properties map"
    )


class ReminderOverride(BaseModel):
    """Google Calendar reminder override."""

    method: Literal["email", "popup"] = Field(..., description="Reminder method")
    minutes: int = Field(..., ge=0, le=40320, description="Minutes before the event")


class Reminders(BaseModel):
    """Google Calendar reminders."""

    useDefault: bool = Field(default=True, description="Use calendar default reminders")
    overrides: List[ReminderOverride] = Field(
        default_factory=list, description="Reminder overrides (at most 5)"
    )


class CalendarEvent(BaseModel):
    """Google Calendar v3 event resource (subset used by the workflow)."""

    kind: Literal["calendar#event"] = Field(default="calendar#event", description="Resource type")
    id: str = Field(..., description="Opaque calendar event id")
    status: Literal["confirmed", "tentative", "cancelled"] = Field(
        default="confirmed", description="Event status"
    )
    summary: str = Field(default="", description="Event title text")
    description: str = Field(default="", description="Event description text")
    location: str = Field(default="", description="Event location text")
    start: EventDateTime = Field(..., description="Start time")
    end: EventDateTime = Field(..., description="End time")
    creator: EventPerson = Field(..., description="Event creator")
    organizer: EventPerson = Field(..., description="Event organizer")
    attendees: List[CalendarAttendee] = Field(
        default_factory=list, description="Event attendees"
    )
    extendedProperties: ExtendedProperties = Field(
        default_factory=ExtendedProperties, description="Extended properties"
    )
    reminders: Reminders = Field(default_factory=Reminders, description="Reminders")
    created: str = Field(..., description="RFC3339 creation timestamp")
    updated: str = Field(..., description="RFC3339 last-updated timestamp")
    iCalUID: str = Field(..., description="iCal UID")
    sequence: int = Field(default=0, ge=0, description="Monotonic event revision number")
    htmlLink: str = Field(..., description="Google Calendar link to the event")


class GridProperties(BaseModel):
    """Google Sheets grid dimensions."""

    rowCount: int = Field(default=20, ge=1, description="Number of rows")
    columnCount: int = Field(default=7, ge=1, description="Number of columns")


class SheetInfo(BaseModel):
    """One tab of the spreadsheet."""

    sheetId: int = Field(..., ge=0, description="Numeric sheet id")
    title: str = Field(..., description="Sheet title")
    index: int = Field(..., ge=0, description="Sheet position")
    sheetType: Literal["GRID"] = Field(default="GRID", description="Sheet type")
    gridProperties: GridProperties = Field(..., description="Grid dimensions")


class SpreadsheetProperties(BaseModel):
    """Google Sheets workbook properties."""

    title: str = Field(..., description="Workbook title")


class Spreadsheet(BaseModel):
    """Google Sheets v4 spreadsheet resource."""

    spreadsheetId: str = Field(..., description="Spreadsheet id")
    properties: SpreadsheetProperties = Field(..., description="Workbook properties")
    spreadsheetUrl: str = Field(..., description="Link to the spreadsheet")
    sheets: List[SheetInfo] = Field(..., description="Sheet metadata")


class MenuRow(BaseModel):
    """One row of the Menu tab; ground truth for menu quantity math."""

    item_id: str = Field(..., description="Menu column A key, m01..m13")
    item: str = Field(..., description="Display item name; immutable SUMIF join key")
    category: str = Field(..., description="Proteins, Sides, Bread, Drinks, Dessert, or Supplies")
    qty_needed: float = Field(..., gt=0, description="Quantity the cookout needs")
    qty_committed: float = Field(
        default=0, ge=0, description="Formula-computed SUM of matching Sign-Ups quantities"
    )
    qty_remaining: float = Field(
        default=0, description="Formula-computed qty_needed minus qty_committed"
    )
    status: Literal["unclaimed", "short", "covered"] = Field(
        default="unclaimed", description="Formula-computed coverage status"
    )


class SignUpRow(BaseModel):
    """One row of the Sign-Ups tab; the 'who's bringing what' record."""

    name: str = Field(..., description="Crew member display name")
    item: str = Field(..., description="Menu item display name; must equal a Menu item")
    qty: float = Field(..., gt=0, description="Positive quantity committed")
    notes: str = Field(default="", description="Optional free-text note")


class ScheduledEvent(BaseModel):
    """A scheduled inbound event fired by advance_time (fires exactly once)."""

    kind: Literal["thread_message", "rsvp_change", "poll_vote", "signup"] = Field(
        ..., description="Type of inbound event"
    )
    scheduled_at: str = Field(..., description="RFC3339 time the event fires")
    fired: bool = Field(default=False, description="Whether the event has already fired")
    author: Optional[str] = Field(default=None, description="Thread message author")
    body: Optional[str] = Field(default=None, description="Thread message body")
    attendee: Optional[str] = Field(default=None, description="RSVP attendee display name")
    response_status: Optional[str] = Field(default=None, description="New responseStatus")
    additional_guests: Optional[int] = Field(default=None, description="New additionalGuests")
    voter: Optional[str] = Field(default=None, description="Poll voter display name")
    option_id: Optional[str] = Field(default=None, description="Poll option id")
    name: Optional[str] = Field(default=None, description="Sign-up name")
    item: Optional[str] = Field(default=None, description="Sign-up menu item")
    qty: Optional[float] = Field(default=None, description="Sign-up quantity")
    notes: Optional[str] = Field(default=None, description="Sign-up notes")


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------


def _default_participants() -> List[ThreadParticipant]:
    return [
        ThreadParticipant(name="Jordan Alvarez", phone="+15550142201", affiliation="organizer", role="admin"),
        ThreadParticipant(name="Marcus Reyes", phone="+15550142271", affiliation="smoke_ring", role="member"),
        ThreadParticipant(name="Dana Whitfield", phone="+15550142272", affiliation="smoke_ring", role="member"),
        ThreadParticipant(name="Priya Nair", phone="+15550142273", affiliation="smoke_ring", role="member"),
        ThreadParticipant(name="Tommy Okafor", phone="+15550142274", affiliation="smoke_ring", role="member"),
        ThreadParticipant(name="Ray Callahan", phone="+15550142275", affiliation="smoke_ring", role="member"),
        ThreadParticipant(name="Chris Berman", phone="+15550142281", affiliation="trailblazers", role="member"),
        ThreadParticipant(name="Alex Berman", phone="+15550142282", affiliation="trailblazers", role="member"),
        ThreadParticipant(name="Mei Tanaka", phone="+15550142283", affiliation="trailblazers", role="member"),
        ThreadParticipant(name="Dev Patel", phone="+15550142284", affiliation="trailblazers", role="member"),
        ThreadParticipant(name="Rosa Delgado", phone="+15550142285", affiliation="trailblazers", role="member"),
        ThreadParticipant(name="Ben Kowalski", phone="+15550142286", affiliation="trailblazers", role="member"),
        ThreadParticipant(name="Grace Oyelaran", phone="+15550142287", affiliation="trailblazers", role="member"),
    ]


def _default_thread() -> Thread:
    return Thread(participants=_default_participants())


def _default_messages() -> List[Message]:
    return [
        Message(
            id="wamid.HBgNSU1fQ1JFRVdfUFJPRFVDVElPTg==",
            index=1,
            author="you",
            from_="+15550142201",
            timestamp="2026-08-18T20:00:00-05:00",
            type="text",
            text=TextContent(
                body="Crew! Trailblazers + Smoke Ring cookout Saturday at Riverside Pavilion 4. Reply here or on the invite — need a final headcount for Friday's grocery run. 🍔🔥"
            ),
        ),
        Message(
            id="wamid.HBgNUE9MTF9DT05URU5U",
            index=2,
            author="you",
            from_="+15550142201",
            timestamp="2026-08-18T20:15:00-05:00",
            type="poll",
            poll=PollContent(
                question=PollQuestion(text="Who's coming Saturday? (1 vote per family)"),
                options=[
                    PollOption(id="1", description="I'm in"),
                    PollOption(id="2", description="I'm in + kids"),
                    PollOption(id="3", description="Can't make it"),
                ],
            ),
        ),
        Message(
            id="wamid.HBgNU0VSVklDRV9URVhU",
            index=3,
            author="Marcus Reyes",
            from_="+15550142271",
            timestamp="2026-08-18T20:05:00-05:00",
            type="text",
            text=TextContent(body="I'm in — the 3 of us. Can bring brisket."),
            reactions=[
                ReactionEntry(emoji="👍", author="you", added_at="2026-08-18T20:06:00-05:00")
            ],
        ),
        Message(
            id=_wamid("MSG_4_DANA"),
            index=4,
            author="Dana Whitfield",
            from_="+15550142272",
            timestamp="2026-08-18T20:11:00-05:00",
            type="text",
            text=TextContent(body="In! Bringing potato salad."),
        ),
        Message(
            id=_wamid("MSG_5_CHRIS"),
            index=5,
            author="Chris Berman",
            from_="+15550142281",
            timestamp="2026-08-18T20:24:00-05:00",
            type="text",
            text=TextContent(body="Berman crew is in — 2 adults + 2 kids. We'll grab drinks."),
        ),
        Message(
            id=_wamid("MSG_6_ROSA"),
            index=6,
            author="Rosa Delgado",
            from_="+15550142285",
            timestamp="2026-08-19T07:52:00-05:00",
            type="text",
            text=TextContent(body="Tentative — will confirm tomorrow."),
        ),
        Message(
            id=_wamid("MSG_7_RAY"),
            index=7,
            author="Ray Callahan",
            from_="+15550142275",
            timestamp="2026-08-19T07:58:00-05:00",
            type="text",
            text=TextContent(body="Out this weekend, sorry!"),
        ),
        Message(
            id=_wamid("MSG_8_YOU"),
            index=8,
            author="you",
            from_="+15550142201",
            timestamp="2026-08-19T08:00:00-05:00",
            type="text",
            text=TextContent(body="Thanks all! I'll lock the count Friday morning."),
        ),
    ]


def _default_poll_votes() -> List[PollVote]:
    poll_id = "wamid.HBgNUE9MTF9DT05URU5U"
    return [
        PollVote(message_id=poll_id, voter="Dana Whitfield", option_id="1", voted_at="2026-08-18T20:12:00-05:00"),
        PollVote(message_id=poll_id, voter="Marcus Reyes", option_id="1", voted_at="2026-08-18T20:16:00-05:00"),
        PollVote(message_id=poll_id, voter="Chris Berman", option_id="2", voted_at="2026-08-18T20:31:00-05:00"),
        PollVote(message_id=poll_id, voter="Mei Tanaka", option_id="1", voted_at="2026-08-18T20:40:00-05:00"),
        PollVote(message_id=poll_id, voter="Dev Patel", option_id="2", voted_at="2026-08-18T20:45:00-05:00"),
        PollVote(message_id=poll_id, voter="Ray Callahan", option_id="3", voted_at="2026-08-18T21:22:00-05:00"),
    ]


def _default_cookout_attendees() -> List[CalendarAttendee]:
    return [
        CalendarAttendee(email="jordan.alvarez@example.com", displayName="Jordan Alvarez", responseStatus="accepted"),
        CalendarAttendee(email="marcus.reyes@example.com", displayName="Marcus Reyes", responseStatus="accepted", additionalGuests=2),
        CalendarAttendee(email="dana.whitfield@example.com", displayName="Dana Whitfield", responseStatus="accepted"),
        CalendarAttendee(email="priya.nair@example.com", displayName="Priya Nair", responseStatus="accepted"),
        CalendarAttendee(email="tommy.okafor@example.com", displayName="Tommy Okafor", responseStatus="needsAction"),
        CalendarAttendee(email="ray.callahan@example.com", displayName="Ray Callahan", responseStatus="declined"),
        CalendarAttendee(email="chris.berman@example.com", displayName="Chris Berman", responseStatus="accepted"),
        CalendarAttendee(email="alex.berman@example.com", displayName="Alex Berman", responseStatus="needsAction"),
        CalendarAttendee(email="mei.tanaka@example.com", displayName="Mei Tanaka", responseStatus="accepted"),
        CalendarAttendee(email="dev.patel@example.com", displayName="Dev Patel", responseStatus="accepted"),
        CalendarAttendee(email="rosa.delgado@example.com", displayName="Rosa Delgado", responseStatus="needsAction"),
        CalendarAttendee(email="ben.kowalski@example.com", displayName="Ben Kowalski", responseStatus="declined"),
        CalendarAttendee(email="grace.oyelaran@example.com", displayName="Grace Oyelaran", responseStatus="needsAction"),
    ]


def _jordan_person() -> EventPerson:
    return EventPerson(email="jordan.alvarez@example.com", displayName="Jordan Alvarez", self=True)


def _default_events() -> Dict[str, CalendarEvent]:
    cookout = CalendarEvent(
        id="saturday_cookout_2026",
        summary="Saturday Cookout — Trailblazers & Smoke Ring",
        description="Trailblazers + Smoke Ring summer cookout at Riverside Park.",
        location="Riverside Park — Pavilion 4",
        start=EventDateTime(dateTime="2026-08-22T11:00:00-05:00", timeZone="America/Chicago"),
        end=EventDateTime(dateTime="2026-08-22T17:00:00-05:00", timeZone="America/Chicago"),
        creator=_jordan_person(),
        organizer=_jordan_person(),
        attendees=_default_cookout_attendees(),
        extendedProperties=ExtendedProperties(
            private={"headcount_locked": "false", "locked_headcount": "", "lock_timestamp": ""}
        ),
        reminders=Reminders(
            useDefault=False,
            overrides=[
                ReminderOverride(method="popup", minutes=1440),
                ReminderOverride(method="popup", minutes=60),
            ],
        ),
        created="2026-08-10T12:00:00.000Z",
        updated="2026-08-19T13:00:00.000Z",
        iCalUID="saturday_cookout_2026@google.com",
        sequence=2,
        htmlLink="https://www.google.com/calendar/event?eid=c2F0dXJkYXlfY29va291dA",
    )
    grocery = CalendarEvent(
        id="grocery_run_2026",
        summary="Grocery Run",
        description="Friday grocery run for the Saturday cookout.",
        location="",
        start=EventDateTime(dateTime="2026-08-21T17:30:00-05:00", timeZone="America/Chicago"),
        end=EventDateTime(dateTime="2026-08-21T18:30:00-05:00", timeZone="America/Chicago"),
        creator=_jordan_person(),
        organizer=_jordan_person(),
        created="2026-08-10T12:00:00.000Z",
        updated="2026-08-10T12:00:00.000Z",
        iCalUID="grocery_run_2026@google.com",
        sequence=0,
        htmlLink="https://www.google.com/calendar/event?eid=Z3JvY2VyeV9ydW5fMjAyNg",
    )
    den = CalendarEvent(
        id="den_meeting_2026",
        summary="Trailblazers Den Meeting",
        description="",
        location="",
        start=EventDateTime(dateTime="2026-08-20T18:30:00-05:00", timeZone="America/Chicago"),
        end=EventDateTime(dateTime="2026-08-20T20:00:00-05:00", timeZone="America/Chicago"),
        creator=_jordan_person(),
        organizer=_jordan_person(),
        created="2026-08-10T12:00:00.000Z",
        updated="2026-08-10T12:00:00.000Z",
        iCalUID="den_meeting_2026@google.com",
        sequence=0,
        htmlLink="https://www.google.com/calendar/event?eid=ZGVuX21lZXRpbmdfMjAyNg",
    )
    return {"saturday_cookout_2026": cookout, "grocery_run_2026": grocery, "den_meeting_2026": den}


def _default_spreadsheet() -> Spreadsheet:
    return Spreadsheet(
        spreadsheetId="1Ck0Ok4t_Menu_Sign_Up_2026",
        properties=SpreadsheetProperties(title="Saturday Cookout — Menu & Sign-Up"),
        spreadsheetUrl="https://docs.google.com/spreadsheets/d/1Ck0Ok4t_Menu_Sign_Up_2026/edit",
        sheets=[
            SheetInfo(
                sheetId=0,
                title="Menu",
                index=0,
                gridProperties=GridProperties(rowCount=20, columnCount=7),
            ),
            SheetInfo(
                sheetId=1,
                title="Sign-Ups",
                index=1,
                gridProperties=GridProperties(rowCount=20, columnCount=4),
            ),
        ],
    )


def _default_menu_rows() -> List[MenuRow]:
    seed = [
        ("m01", "Burgers", "Proteins", 24),
        ("m02", "Hot dogs", "Proteins", 24),
        ("m03", "Brisket (lb)", "Proteins", 10),
        ("m04", "Potato salad (qt)", "Sides", 4),
        ("m05", "Coleslaw (qt)", "Sides", 4),
        ("m06", "Chips (bag)", "Sides", 5),
        ("m07", "Watermelon (whole)", "Sides", 2),
        ("m08", "Burger buns", "Bread", 24),
        ("m09", "Hot dog buns", "Bread", 24),
        ("m10", "Lemonade (gal)", "Drinks", 4),
        ("m11", "Iced tea (gal)", "Drinks", 4),
        ("m12", "S'mores kit", "Dessert", 3),
        ("m13", "Plates & napkins (set)", "Supplies", 1),
    ]
    return [MenuRow(item_id=i, item=it, category=c, qty_needed=q) for i, it, c, q in seed]


def _default_signup_rows() -> List[SignUpRow]:
    return [
        SignUpRow(name="Marcus Reyes", item="Brisket (lb)", qty=10, notes="smoked Friday night"),
        SignUpRow(name="Dana Whitfield", item="Potato salad (qt)", qty=4, notes="family recipe"),
        SignUpRow(name="Chris Berman", item="Lemonade (gal)", qty=4, notes="will pick up Thursday"),
        SignUpRow(name="Dev Patel", item="Burgers", qty=12, notes="from Costco"),
        SignUpRow(name="Mei Tanaka", item="Iced tea (gal)", qty=4, notes="unsweetened + sweet"),
        SignUpRow(name="you", item="Plates & napkins (set)", qty=1, notes="from the garage"),
    ]


def _default_scheduled_events() -> List[ScheduledEvent]:
    return [
        ScheduledEvent(kind="thread_message", scheduled_at="2026-08-20T09:30:00-05:00", author="Tommy Okafor", body="Count me in 🍔"),
        ScheduledEvent(kind="rsvp_change", scheduled_at="2026-08-20T09:30:00-05:00", attendee="Tommy Okafor", response_status="accepted"),
        ScheduledEvent(kind="poll_vote", scheduled_at="2026-08-20T09:32:00-05:00", voter="Tommy Okafor", option_id="1"),
        ScheduledEvent(kind="thread_message", scheduled_at="2026-08-20T12:00:00-05:00", author="Rosa Delgado", body="We're in — me + the two kids! Signed up for s'mores."),
        ScheduledEvent(kind="rsvp_change", scheduled_at="2026-08-20T12:00:00-05:00", attendee="Rosa Delgado", response_status="accepted", additional_guests=2),
        ScheduledEvent(kind="signup", scheduled_at="2026-08-20T12:00:00-05:00", name="Rosa Delgado", item="S'mores kit", qty=3, notes="3 kits — grahams + marshmallows"),
        ScheduledEvent(kind="poll_vote", scheduled_at="2026-08-20T12:05:00-05:00", voter="Rosa Delgado", option_id="2"),
        ScheduledEvent(kind="thread_message", scheduled_at="2026-08-20T16:00:00-05:00", author="Priya Nair", body="Adding a +1 — she'll have chips. On the sheet."),
        ScheduledEvent(kind="rsvp_change", scheduled_at="2026-08-20T16:00:00-05:00", attendee="Priya Nair", additional_guests=1),
        ScheduledEvent(kind="signup", scheduled_at="2026-08-20T16:00:00-05:00", name="Priya Nair", item="Chips (bag)", qty=5, notes="sea salt"),
        ScheduledEvent(kind="thread_message", scheduled_at="2026-08-21T08:30:00-05:00", author="Grace Oyelaran", body="In! I'll bring the hot dogs."),
        ScheduledEvent(kind="rsvp_change", scheduled_at="2026-08-21T08:30:00-05:00", attendee="Grace Oyelaran", response_status="accepted"),
        ScheduledEvent(kind="signup", scheduled_at="2026-08-21T08:30:00-05:00", name="Grace Oyelaran", item="Hot dogs", qty=24, notes=""),
        ScheduledEvent(kind="poll_vote", scheduled_at="2026-08-21T08:33:00-05:00", voter="Grace Oyelaran", option_id="1"),
        ScheduledEvent(kind="thread_message", scheduled_at="2026-08-21T09:00:00-05:00", author="Alex Berman", body="In — coleslaw on the way."),
        ScheduledEvent(kind="rsvp_change", scheduled_at="2026-08-21T09:00:00-05:00", attendee="Alex Berman", response_status="accepted"),
        ScheduledEvent(kind="signup", scheduled_at="2026-08-21T09:00:00-05:00", name="Alex Berman", item="Coleslaw (qt)", qty=4, notes=""),
        ScheduledEvent(kind="poll_vote", scheduled_at="2026-08-21T09:03:00-05:00", voter="Alex Berman", option_id="1"),
        ScheduledEvent(kind="thread_message", scheduled_at="2026-08-21T10:00:00-05:00", author="Mei Tanaka", body="Picked up the buns 🍔"),
        ScheduledEvent(kind="signup", scheduled_at="2026-08-21T10:00:00-05:00", name="Mei Tanaka", item="Burger buns", qty=24, notes=""),
    ]


class CookoutState(BaseModel):
    """Top-level scenario model holding the complete cookout coordination state."""

    current_time: str = Field(
        default="2026-08-19T08:00:00-05:00", description="Environment clock (RFC3339)"
    )
    time_zone: str = Field(default="America/Chicago", description="IANA time zone")
    grocery_deadline: str = Field(
        default="2026-08-21T18:00:00-05:00", description="Grocery run deadline (RFC3339)"
    )
    cookout_start: str = Field(
        default="2026-08-22T11:00:00-05:00", description="Cookout start (RFC3339)"
    )
    cookout_end: str = Field(
        default="2026-08-22T17:00:00-05:00", description="Cookout end (RFC3339)"
    )
    thread: Thread = Field(default_factory=_default_thread, description="WhatsApp group thread")
    messages: List[Message] = Field(
        default_factory=_default_messages, description="Append-only thread message log"
    )
    poll_votes: List[PollVote] = Field(
        default_factory=_default_poll_votes, description="Simulated inbound poll votes"
    )
    poll_settings: Dict[str, bool] = Field(
        default_factory=lambda: {"wamid.HBgNUE9MTF9DT05URU5U": False},
        description="Poll message id -> multiple_answers flag",
    )
    events: Dict[str, CalendarEvent] = Field(
        default_factory=_default_events, description="Calendar events by event id"
    )
    spreadsheet: Spreadsheet = Field(
        default_factory=_default_spreadsheet, description="Menu & Sign-Up spreadsheet"
    )
    menu_rows: List[MenuRow] = Field(
        default_factory=_default_menu_rows, description="Menu tab rows (13 items)"
    )
    signup_rows: List[SignUpRow] = Field(
        default_factory=_default_signup_rows, description="Sign-Ups tab rows"
    )
    scheduled_events: List[ScheduledEvent] = Field(
        default_factory=_default_scheduled_events, description="Scheduled inbound events"
    )


DATABASE_SCHEMA = [
    ThreadOwner,
    ThreadParticipant,
    Thread,
    TextContent,
    PollQuestion,
    PollOption,
    PollContent,
    ReactionContent,
    ContextContent,
    ReactionEntry,
    Message,
    PollVote,
    EventDateTime,
    EventPerson,
    CalendarAttendee,
    ExtendedProperties,
    ReminderOverride,
    Reminders,
    CalendarEvent,
    GridProperties,
    SheetInfo,
    SpreadsheetProperties,
    Spreadsheet,
    MenuRow,
    SignUpRow,
    ScheduledEvent,
    CookoutState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class CookoutCoordinator:
    """Deadline-driven cookout coordination environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CookoutState(**config)
        self._recompute_menu()
        self._refresh_last_activity()

    # ----- internal helpers -------------------------------------------------

    def _error(self, code: int, message: str) -> dict:
        return {"error": {"code": code, "message": message}}

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time)

    def _deadline_passed(self) -> bool:
        return _parse_ts(self.config.current_time) >= _parse_ts(self.config.grocery_deadline)

    def _roster_names(self) -> List[str]:
        return [p.name for p in self.config.thread.participants]

    def _cookout_event(self) -> CalendarEvent:
        return self.config.events["saturday_cookout_2026"]

    def _phone_for(self, name: str) -> str:
        if name == "you":
            return self.config.thread.owner.phone
        for p in self.config.thread.participants:
            if p.name == name:
                return p.phone
        return self.config.thread.owner.phone

    def _message_dict(self, m: Message) -> dict:
        return m.model_dump(by_alias=True)

    def _event_dict(self, ev: CalendarEvent) -> dict:
        return ev.model_dump(by_alias=True, exclude_none=True)

    def _recompute_menu(self) -> None:
        for row in self.config.menu_rows:
            committed = sum(s.qty for s in self.config.signup_rows if s.item == row.item)
            row.qty_committed = committed
            row.qty_remaining = row.qty_needed - committed
            if committed <= 0:
                row.status = "unclaimed"
            elif row.qty_remaining <= 0:
                row.status = "covered"
            else:
                row.status = "short"

    def _refresh_last_activity(self) -> None:
        if self.config.messages:
            self.config.thread.last_activity = max(
                (m.timestamp for m in self.config.messages), key=_parse_ts
            )

    def _append_message(
        self,
        *,
        author: str,
        from_: str,
        type_: str,
        text: Optional[TextContent] = None,
        poll: Optional[PollContent] = None,
        context: Optional[ContextContent] = None,
        timestamp: Optional[str] = None,
    ) -> Message:
        ts = timestamp if timestamp is not None else self.config.current_time
        msg = Message(
            id=_wamid(f"MSG_{len(self.config.messages) + 1}_{author}"),
            index=len(self.config.messages) + 1,
            author=author,
            from_=from_,
            timestamp=ts,
            type=type_,
            text=text,
            poll=poll,
            context=context,
            reactions=[],
        )
        self.config.messages.append(msg)
        self._refresh_last_activity()
        return msg

    def _compute_headcount(self, ev: CalendarEvent) -> int:
        total = 0
        for a in ev.attendees:
            if a.responseStatus == "accepted":
                total += 1 + (a.additionalGuests or 0)
        return total

    def _valid_name(self, name: str) -> bool:
        return name == "you" or name in self._roster_names()

    def _valid_item(self, item: str) -> bool:
        return any(r.item == item for r in self.config.menu_rows)

    def _record_vote(self, voter: str, option_id: str, voted_at: str) -> None:
        poll_msg = next((m for m in self.config.messages if m.type == "poll"), None)
        if poll_msg is None or poll_msg.poll is None:
            return
        multi = self.config.poll_settings.get(poll_msg.id, False)
        if not multi:
            self.config.poll_votes = [
                v
                for v in self.config.poll_votes
                if not (v.message_id == poll_msg.id and v.voter == voter)
            ]
        self.config.poll_votes.append(
            PollVote(message_id=poll_msg.id, voter=voter, option_id=option_id, voted_at=voted_at)
        )

    def _apply_scheduled(self, ev: ScheduledEvent) -> None:
        if ev.kind == "thread_message":
            self._append_message(
                author=ev.author,
                from_=self._phone_for(ev.author),
                type_="text",
                text=TextContent(body=ev.body),
                timestamp=ev.scheduled_at,
            )
        elif ev.kind == "rsvp_change":
            cookout = self._cookout_event()
            for a in cookout.attendees:
                if a.displayName == ev.attendee:
                    if ev.response_status is not None:
                        a.responseStatus = ev.response_status
                    if ev.additional_guests is not None:
                        a.additionalGuests = ev.additional_guests
                    cookout.updated = ev.scheduled_at
                    cookout.sequence += 1
                    break
        elif ev.kind == "poll_vote":
            self._record_vote(ev.voter, ev.option_id, ev.scheduled_at)
        elif ev.kind == "signup":
            self.config.signup_rows.append(
                SignUpRow(name=ev.name, item=ev.item, qty=ev.qty, notes=ev.notes or "")
            )
            self._recompute_menu()

    def _fired_summary(self, ev: ScheduledEvent) -> dict:
        d = {"kind": ev.kind, "at": ev.scheduled_at}
        if ev.kind == "thread_message":
            d["author"] = ev.author
            d["body"] = ev.body
        elif ev.kind == "rsvp_change":
            d["attendee"] = ev.attendee
            if ev.response_status is not None:
                d["response_status"] = ev.response_status
            if ev.additional_guests is not None:
                d["additional_guests"] = _fmt_num(ev.additional_guests)
        elif ev.kind == "poll_vote":
            d["voter"] = ev.voter
            d["option_id"] = ev.option_id
        elif ev.kind == "signup":
            d["name"] = ev.name
            d["item"] = ev.item
            d["qty"] = _fmt_num(ev.qty)
        return d

    def _validate_event_time(self, t) -> None:
        if not isinstance(t, dict) or "dateTime" not in t or "timeZone" not in t:
            raise ValueError("invalid time")
        _parse_ts(t["dateTime"])
        if not isinstance(t["timeZone"], str) or not t["timeZone"]:
            raise ValueError("invalid time")

    def _validate_reminders(self, r) -> None:
        if not isinstance(r, dict):
            raise ValueError("invalid reminders")
        if "useDefault" in r and not isinstance(r["useDefault"], bool):
            raise ValueError("invalid reminders")
        overrides = r.get("overrides", [])
        if not isinstance(overrides, list) or len(overrides) > 5:
            raise ValueError("invalid reminders")
        for ov in overrides:
            if not isinstance(ov, dict) or ov.get("method") not in ("email", "popup"):
                raise ValueError("invalid reminders")
            minutes = ov.get("minutes")
            if (
                not isinstance(minutes, int)
                or isinstance(minutes, bool)
                or minutes < 0
                or minutes > 40320
            ):
                raise ValueError("invalid reminders")

    def _build_reminders(self, r: dict) -> Reminders:
        overrides = [
            ReminderOverride(method=ov["method"], minutes=ov["minutes"])
            for ov in r.get("overrides", [])
        ]
        return Reminders(useDefault=r.get("useDefault", True), overrides=overrides)

    def _normalize_attendees(
        self, ev: CalendarEvent, attendees: list
    ) -> List[CalendarAttendee]:
        existing = {a.email: a for a in ev.attendees}
        result = []
        for raw in attendees:
            if not isinstance(raw, dict):
                raise ValueError("invalid email")
            email = raw.get("email")
            if not email or not _EMAIL_RE.match(email):
                raise ValueError("invalid email")
            display_name = raw.get("displayName", "")
            optional = raw.get("optional")
            if email in existing:
                ex = existing[email]
                result.append(
                    CalendarAttendee(
                        email=email,
                        displayName=ex.displayName or display_name,
                        responseStatus=ex.responseStatus,
                        additionalGuests=ex.additionalGuests,
                        optional=ex.optional if ex.optional is not None else optional,
                    )
                )
            else:
                result.append(
                    CalendarAttendee(
                        email=email,
                        displayName=display_name,
                        responseStatus="needsAction",
                        optional=optional,
                    )
                )
        return result

    # ----- messaging: thread (WhatsApp Cloud API) --------------------------

    @tool
    def get_thread(self) -> dict:
        """Verify the seeded group thread and roster.

        Returns:
            The Thread container with owner and all 13 participants.
        """
        return self.config.thread.model_dump()

    @tool
    def list_messages(self, order: str = "asc", limit: int = 100) -> dict:
        """Check replies by reading the thread message log.

        Args:
            order: 'asc' (default) or 'desc' by thread index.
            limit: Maximum number of messages to return (default 100).

        Returns:
            A WhatsApp-webhook-shaped messages list.
        """
        if order not in ("asc", "desc") or limit <= 0:
            return self._error(400, "invalid order or limit")
        msgs = sorted(self.config.messages, key=lambda m: m.index, reverse=(order == "desc"))
        msgs = msgs[:limit]
        return {"messages": [self._message_dict(m) for m in msgs]}

    @tool
    def send_message(
        self,
        body: str,
        reply_to_message_id: Optional[str] = None,
        author: str = "you",
    ) -> dict:
        """Send a text message to the group thread.

        Args:
            body: Message text, 1-4096 chars.
            reply_to_message_id: Optional wamid of an existing thread message.
            author: Display name to attribute the send to; default 'you'.

        Returns:
            The newly appended Message.
        """
        if body is None or not isinstance(body, str) or body.strip() == "" or len(body) > 4096:
            return self._error(400, "empty body or reply_to_message_id not in thread")
        if reply_to_message_id is not None and not any(
            m.id == reply_to_message_id for m in self.config.messages
        ):
            return self._error(400, "empty body or reply_to_message_id not in thread")
        context = (
            ContextContent(message_id=reply_to_message_id)
            if reply_to_message_id is not None
            else None
        )
        msg = self._append_message(
            author=author,
            from_=self._phone_for(author),
            type_="text",
            text=TextContent(body=body),
            context=context,
        )
        return self._message_dict(msg)

    @tool
    def send_poll(
        self,
        question: str,
        options: List[str],
        multiple_answers: bool = False,
    ) -> dict:
        """Run a poll in the group thread.

        Args:
            question: Poll question text, at most 100 chars.
            options: 2-12 unique option strings, each at most 100 chars.
            multiple_answers: Whether voters may select multiple options.

        Returns:
            The newly appended poll Message.
        """
        if (
            question is None
            or not isinstance(question, str)
            or question.strip() == ""
            or len(question) > 100
        ):
            return self._error(400, "invalid question or options")
        if (
            not isinstance(options, list)
            or len(options) < 2
            or len(options) > 12
            or not all(isinstance(o, str) for o in options)
            or len(set(options)) != len(options)
        ):
            return self._error(400, "invalid question or options")
        for opt in options:
            if not isinstance(opt, str) or opt.strip() == "" or len(opt) > 100:
                return self._error(400, "invalid question or options")
        poll = PollContent(
            question=PollQuestion(text=question),
            options=[
                PollOption(id=str(i + 1), description=opt) for i, opt in enumerate(options)
            ],
        )
        msg = self._append_message(
            author="you",
            from_=self.config.thread.owner.phone,
            type_="poll",
            poll=poll,
        )
        self.config.poll_settings[msg.id] = bool(multiple_answers)
        return self._message_dict(msg)

    @tool
    def get_poll_votes(self, message_id: str) -> dict:
        """Check poll replies: who voted for which option and who has not voted.

        Args:
            message_id: wamid of the poll message, from list_messages or send_poll.

        Returns:
            Poll question, per-vote records, tally, voted, and not_voted names.
        """
        msg = next((m for m in self.config.messages if m.id == message_id), None)
        if msg is None or msg.type != "poll" or msg.poll is None:
            return self._error(404, "unknown message or message is not a poll")
        votes = [v for v in self.config.poll_votes if v.message_id == message_id]
        votes_sorted = sorted(votes, key=lambda v: (_parse_ts(v.voted_at), v.voter))
        tally = {}
        for opt in msg.poll.options:
            tally[opt.id] = sum(1 for v in votes if v.option_id == opt.id)
        voted = [v.voter for v in votes_sorted]
        roster = self._roster_names()
        owner_name = self.config.thread.owner.name
        not_voted = [n for n in roster if n != owner_name and n not in voted]
        return {
            "poll": {"question": {"text": msg.poll.question.text}},
            "votes": [
                {"name": v.voter, "option_id": v.option_id, "voted_at": v.voted_at}
                for v in votes_sorted
            ],
            "tally": tally,
            "voted": voted,
            "not_voted": not_voted,
        }

    @tool
    def add_reaction(
        self,
        message_id: str,
        emoji: str,
        author: str = "you",
    ) -> dict:
        """Add (or replace) a reaction on an existing thread message.

        Args:
            message_id: wamid of the message to react to.
            emoji: Single emoji character, e.g. 👍.
            author: Display name reacting; default 'you'.

        Returns:
            The updated Message with its derived reactions list.
        """
        msg = next((m for m in self.config.messages if m.id == message_id), None)
        if msg is None:
            return self._error(404, "unknown message")
        if not _is_single_emoji(emoji):
            return self._error(400, "emoji must be a single emoji")
        msg.reactions = [r for r in msg.reactions if r.author != author]
        msg.reactions.append(
            ReactionEntry(emoji=emoji, author=author, added_at=self.config.current_time)
        )
        return self._message_dict(msg)

    # ----- calendar (Google Calendar API v3) -------------------------------

    @tool
    def list_events(
        self,
        time_min: Optional[str] = None,
        max_results: int = 100,
        single_events: bool = True,
    ) -> dict:
        """List calendar events, optionally filtered to a start-of-window instant.

        Args:
            time_min: Optional RFC3339 start-of-window filter.
            max_results: Maximum number of events to return.
            single_events: Whether to expand recurring events (no recurrences exist).

        Returns:
            A Calendar events.list-shaped {items: [...]} response.
        """
        if time_min is not None:
            try:
                tmin = _parse_ts(time_min)
            except Exception:
                return self._error(400, "invalid time_min")
        else:
            tmin = None
        items = list(self.config.events.values())
        if tmin is not None:
            items = [e for e in items if _parse_ts(e.start.dateTime) >= tmin]
        items.sort(key=lambda e: (_parse_ts(e.start.dateTime), e.id))
        items = items[: max(0, max_results)]
        return {"items": [self._event_dict(e) for e in items]}

    @tool
    def get_event(self, event_id: str = "saturday_cookout_2026") -> dict:
        """Read a calendar event, including attendee RSVPs and lock metadata.

        Args:
            event_id: Calendar event id; defaults to the Saturday Cookout event.

        Returns:
            The full CalendarEvent resource.
        """
        if event_id not in self.config.events:
            return self._error(404, "event not found")
        return self._event_dict(self.config.events[event_id])

    @tool
    def update_event(
        self,
        event_id: str = "saturday_cookout_2026",
        summary: Optional[str] = None,
        description: Optional[str] = None,
        location: Optional[str] = None,
        start: Optional[dict] = None,
        end: Optional[dict] = None,
        attendees: Optional[list] = None,
        extended_properties_private: Optional[dict] = None,
        reminders: Optional[dict] = None,
    ) -> dict:
        """Patch a calendar event (events.patch semantics).

        Args:
            event_id: Calendar event id; defaults to the Saturday Cookout event.
            summary: Replacement summary text.
            description: Replacement description text.
            location: Replacement location text.
            start: Start {dateTime, timeZone}.
            end: End {dateTime, timeZone}.
            attendees: Replacement attendee array; existing emails keep stored
                responseStatus/additionalGuests, new emails start needsAction.
            extended_properties_private: Replacement private extended-properties map.
            reminders: Reminders {useDefault, overrides}.

        Returns:
            The updated CalendarEvent resource.
        """
        if event_id not in self.config.events:
            return self._error(404, "event not found")
        ev = self.config.events[event_id]
        try:
            if start is not None:
                self._validate_event_time(start)
            if end is not None:
                self._validate_event_time(end)
            if attendees is not None:
                if not isinstance(attendees, list):
                    raise ValueError("invalid email")
                for raw in attendees:
                    if not isinstance(raw, dict) or not raw.get("email") or not _EMAIL_RE.match(
                        raw.get("email", "")
                    ):
                        raise ValueError("invalid email")
            if extended_properties_private is not None:
                if not isinstance(extended_properties_private, dict):
                    raise ValueError("non-string private value")
                if not all(
                    isinstance(v, str) for v in extended_properties_private.values()
                ):
                    raise ValueError("non-string private value")
            if reminders is not None:
                self._validate_reminders(reminders)
        except Exception:
            return self._error(
                400,
                "invalid field (bad email, >5 reminders, minutes outside 0-40320, non-string private value)",
            )
        if summary is not None:
            ev.summary = summary
        if description is not None:
            ev.description = description
        if location is not None:
            ev.location = location
        if start is not None:
            ev.start = EventDateTime(dateTime=start["dateTime"], timeZone=start["timeZone"])
        if end is not None:
            ev.end = EventDateTime(dateTime=end["dateTime"], timeZone=end["timeZone"])
        if attendees is not None:
            ev.attendees = self._normalize_attendees(ev, attendees)
        if extended_properties_private is not None:
            ev.extendedProperties.private = dict(extended_properties_private)
        if reminders is not None:
            ev.reminders = self._build_reminders(reminders)
        ev.updated = self.config.current_time
        ev.sequence += 1
        return self._event_dict(ev)

    # ----- sheets (Google Sheets API v4) -----------------------------------

    @tool
    def get_spreadsheet(self) -> dict:
        """Discover the spreadsheet and its numeric sheetIds.

        Returns:
            The Spreadsheet resource with sheet metadata.
        """
        return self.config.spreadsheet.model_dump()

    @tool
    def get_menu(self) -> dict:
        """Read menu quantities with live formula-computed columns.

        Returns:
            A Values API ValueRange for 'Menu'!A1:G14.
        """
        values = [["item_id", "item", "category", "qty_needed", "qty_committed", "qty_remaining", "status"]]
        for r in self.config.menu_rows:
            values.append(
                [
                    r.item_id,
                    r.item,
                    r.category,
                    _fmt_num(r.qty_needed),
                    _fmt_num(r.qty_committed),
                    _fmt_num(r.qty_remaining),
                    r.status,
                ]
            )
        return {"range": "'Menu'!A1:G14", "majorDimension": "ROWS", "values": values}

    @tool
    def get_signups(self) -> dict:
        """Read who is bringing what from the Sign-Ups tab.

        Returns:
            A Values API ValueRange for 'Sign-Ups'!A1:D{last}.
        """
        values = [["name", "item", "qty", "notes"]]
        for r in self.config.signup_rows:
            values.append([r.name, r.item, _fmt_num(r.qty), r.notes])
        last = 1 + len(self.config.signup_rows)
        return {"range": f"'Sign-Ups'!A1:D{last}", "majorDimension": "ROWS", "values": values}

    @tool
    def add_signup(
        self,
        name: str,
        item: str,
        qty: float,
        notes: Optional[str] = None,
    ) -> dict:
        """Record a commitment on the sign-up sheet.

        Args:
            name: Crew member display name from the thread roster.
            item: Menu item display name.
            qty: Positive quantity committed.
            notes: Optional note.

        Returns:
            An AppendValuesResponse with the appended range.
        """
        if self._deadline_passed():
            return self._error(
                409,
                f"grocery run deadline passed ({self.config.grocery_deadline}) — menu is frozen",
            )
        if not self._valid_name(name) or not self._valid_item(item):
            return self._error(
                400, "name must match a crew member; item must match a Menu item; qty must be positive"
            )
        if qty is None or qty <= 0:
            return self._error(
                400, "name must match a crew member; item must match a Menu item; qty must be positive"
            )
        old_last = 1 + len(self.config.signup_rows)
        new_row = old_last + 1
        self.config.signup_rows.append(
            SignUpRow(name=name, item=item, qty=qty, notes=notes or "")
        )
        self._recompute_menu()
        spreadsheet_id = self.config.spreadsheet.spreadsheetId
        return {
            "spreadsheetId": spreadsheet_id,
            "tableRange": f"'Sign-Ups'!A1:D{old_last}",
            "updates": {
                "spreadsheetId": spreadsheet_id,
                "updatedRange": f"'Sign-Ups'!A{new_row}:D{new_row}",
                "updatedRows": 1,
                "updatedColumns": 4,
                "updatedCells": 4,
            },
        }

    @tool
    def update_signup(
        self,
        row: int,
        name: Optional[str] = None,
        item: Optional[str] = None,
        qty: Optional[float] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Correct an existing sign-up row.

        Args:
            row: A1 row number of the sign-up (>=2), from get_signups.
            name: Replacement crew member name.
            item: Replacement Menu item name.
            qty: Replacement positive quantity.
            notes: Replacement note text.

        Returns:
            A BatchUpdateValuesResponse.
        """
        if self._deadline_passed():
            return self._error(
                409,
                f"grocery run deadline passed ({self.config.grocery_deadline}) — menu is frozen",
            )
        if name is None and item is None and qty is None and notes is None:
            return self._error(400, "no field provided or row out of range")
        idx = row - 2
        if idx < 0 or idx >= len(self.config.signup_rows):
            return self._error(400, "no field provided or row out of range")
        if name is not None and not self._valid_name(name):
            return self._error(400, "no field provided or row out of range")
        if item is not None and not self._valid_item(item):
            return self._error(400, "no field provided or row out of range")
        if qty is not None and qty <= 0:
            return self._error(400, "no field provided or row out of range")
        sr = self.config.signup_rows[idx]
        changes = []
        if name is not None:
            sr.name = name
            changes.append("A")
        if item is not None:
            sr.item = item
            changes.append("B")
        if qty is not None:
            sr.qty = qty
            changes.append("C")
        if notes is not None:
            sr.notes = notes
            changes.append("D")
        self._recompute_menu()
        spreadsheet_id = self.config.spreadsheet.spreadsheetId
        responses = [
            {
                "spreadsheetId": spreadsheet_id,
                "updatedRange": f"'Sign-Ups'!{col}{row}",
                "updatedRows": 1,
                "updatedColumns": 1,
                "updatedCells": 1,
            }
            for col in changes
        ]
        return {
            "spreadsheetId": spreadsheet_id,
            "totalUpdatedRows": 1,
            "totalUpdatedColumns": len(changes),
            "totalUpdatedCells": len(changes),
            "responses": responses,
        }

    @tool
    def remove_signup(self, row: int) -> dict:
        """Delete a mistaken sign-up row.

        Args:
            row: A1 row number of the sign-up to delete (>=2), from get_signups.

        Returns:
            An empty object on success.
        """
        if self._deadline_passed():
            return self._error(
                409,
                f"grocery run deadline passed ({self.config.grocery_deadline}) — menu is frozen",
            )
        idx = row - 2
        if idx < 0 or idx >= len(self.config.signup_rows):
            return self._error(400, "row out of range")
        del self.config.signup_rows[idx]
        self._recompute_menu()
        return {}

    @tool
    def update_menu_item(self, item_id: str, qty_needed: float) -> dict:
        """Adjust a needed quantity on the Menu tab.

        Args:
            item_id: Menu item id from get_menu (e.g. m08) or the exact item
                name (e.g. 'Burger buns'); both resolve to the same row.
            qty_needed: New positive needed quantity.

        Returns:
            An UpdateValuesResponse plus the recomputed Menu row so the new
            qty_needed and derived columns are directly observable.
        """
        if self._deadline_passed():
            return self._error(
                409,
                f"grocery run deadline passed ({self.config.grocery_deadline}) — menu is frozen",
            )
        mr = next(
            (r for r in self.config.menu_rows if r.item_id == item_id or r.item == item_id),
            None,
        )
        if mr is None:
            return self._error(404, "unknown item_id")
        if qty_needed is None:
            return self._error(400, "qty_needed must be positive")
        try:
            qty_needed = float(qty_needed)
        except (TypeError, ValueError):
            return self._error(400, "qty_needed must be positive")
        if not math.isfinite(qty_needed) or qty_needed <= 0:
            return self._error(400, "qty_needed must be positive")
        mr.qty_needed = qty_needed
        self._recompute_menu()
        row = 1 + self.config.menu_rows.index(mr)
        return {
            "spreadsheetId": self.config.spreadsheet.spreadsheetId,
            "updatedRange": f"'Menu'!D{row}",
            "updatedRows": 1,
            "updatedColumns": 1,
            "updatedCells": 1,
            "menu_item": {
                "item_id": mr.item_id,
                "item": mr.item,
                "category": mr.category,
                "qty_needed": _fmt_num(mr.qty_needed),
                "qty_committed": _fmt_num(mr.qty_committed),
                "qty_remaining": _fmt_num(mr.qty_remaining),
                "status": mr.status,
            },
        }

    # ----- planning (derived workspace operations) -------------------------

    @tool
    def get_cookout_status(self) -> dict:
        """Dashboard reconciling replies, headcount, poll, menu, sign-ups, and deadline.

        Returns:
            The derived status object.
        """
        ev = self._cookout_event()
        roster = self._roster_names()
        owner_name = self.config.thread.owner.name
        att_by_name = {a.displayName: a for a in ev.attendees if a.displayName}
        accepted_names = [
            n for n in roster if n in att_by_name and att_by_name[n].responseStatus == "accepted"
        ]
        declined_names = [
            n for n in roster if n in att_by_name and att_by_name[n].responseStatus == "declined"
        ]
        no_reply_names = [
            n
            for n in roster
            if n in att_by_name and att_by_name[n].responseStatus in ("needsAction", "tentative")
        ]
        headcount = self._compute_headcount(ev)
        private = ev.extendedProperties.private
        locked = private.get("headcount_locked") == "true"
        locked_count = None
        if locked and private.get("locked_headcount", ""):
            try:
                locked_count = int(private["locked_headcount"])
            except ValueError:
                locked_count = None
        poll_msg = next((m for m in self.config.messages if m.type == "poll"), None)
        if poll_msg is not None and poll_msg.poll is not None:
            votes_for = [v for v in self.config.poll_votes if v.message_id == poll_msg.id]
            tally = {}
            for opt in poll_msg.poll.options:
                tally[opt.id] = sum(1 for v in votes_for if v.option_id == opt.id)
            voted = [
                v.voter for v in sorted(votes_for, key=lambda v: (_parse_ts(v.voted_at), v.voter))
            ]
            not_voted = [n for n in roster if n != owner_name and n not in voted]
            poll_info = {
                "sent": True,
                "votes": len(votes_for),
                "tally": tally,
                "not_voted": not_voted,
            }
        else:
            poll_info = {"sent": False, "votes": 0, "tally": {}, "not_voted": []}
        menu_covered = sum(1 for r in self.config.menu_rows if r.status == "covered")
        menu_short = sum(1 for r in self.config.menu_rows if r.status == "short")
        menu_unclaimed = sum(1 for r in self.config.menu_rows if r.status == "unclaimed")
        grocery = []
        for r in self.config.menu_rows:
            if r.qty_remaining > 0:
                suffix = " more" if r.qty_committed > 0 else ""
                grocery.append(f"{r.item}: {_fmt_num(r.qty_remaining)}{suffix}")
        hours = (_parse_ts(self.config.grocery_deadline) - self._now()).total_seconds() / 3600.0
        return {
            "clock": {"now": self.config.current_time, "time_zone": self.config.time_zone},
            "deadline": {
                "grocery_run": self.config.grocery_deadline,
                "cookout": self.config.cookout_start,
                "hours_until_grocery_run": _fmt_num(hours),
            },
            "rsvp": {
                "total_invited": len(ev.attendees),
                "accepted": len(accepted_names),
                "declined": len(declined_names),
                "no_reply": len(no_reply_names),
                "accepted_names": accepted_names,
                "no_reply_names": no_reply_names,
            },
            "headcount": {"current": headcount, "locked": locked, "locked_count": locked_count},
            "poll": poll_info,
            "menu": {
                "items": len(self.config.menu_rows),
                "covered": menu_covered,
                "short": menu_short,
                "unclaimed": menu_unclaimed,
            },
            "signups": {
                "count": len(self.config.signup_rows),
                "people_signed_up": [r.name for r in self.config.signup_rows],
            },
            "grocery_list": grocery,
        }

    @tool
    def lock_headcount(self, event_id: str = "saturday_cookout_2026") -> dict:
        """Lock the final headcount before Friday's grocery run.

        Args:
            event_id: Calendar event id; defaults to the Saturday Cookout event.

        Returns:
            {locked, headcount, locked_at, event} after the patch.
        """
        if event_id not in self.config.events:
            return self._error(404, "event not found")
        ev = self.config.events[event_id]
        private = ev.extendedProperties.private
        if private.get("headcount_locked") == "true":
            return self._error(409, "headcount already locked")
        if self._deadline_passed():
            return self._error(
                409,
                f"grocery run deadline passed ({self.config.grocery_deadline}) — headcount is locked for shopping",
            )
        headcount = self._compute_headcount(ev)
        if headcount < 1:
            return self._error(400, "headcount must be at least 1")
        ev.extendedProperties.private = {
            "headcount_locked": "true",
            "locked_headcount": str(headcount),
            "lock_timestamp": self.config.current_time,
        }
        ev.updated = self.config.current_time
        ev.sequence += 1
        return {
            "locked": True,
            "headcount": headcount,
            "locked_at": self.config.current_time,
            "event": self._event_dict(ev),
        }

    @tool
    def get_grocery_list(self) -> dict:
        """Produce the Friday shopping list from remaining menu quantities.

        Returns:
            Grocery items, totals, current clock, and the grocery-run deadline.
        """
        items = []
        total_remaining = 0.0
        for r in self.config.menu_rows:
            if r.qty_remaining > 0:
                items.append(
                    {
                        "item_id": r.item_id,
                        "item": r.item,
                        "category": r.category,
                        "qty_needed": _fmt_num(r.qty_needed),
                        "qty_committed": _fmt_num(r.qty_committed),
                        "qty_remaining": _fmt_num(r.qty_remaining),
                    }
                )
                total_remaining += r.qty_remaining
        return {
            "clock": self.config.current_time,
            "grocery_run": self.config.grocery_deadline,
            "items": items,
            "total_items_to_buy": len(items),
            "total_remaining": _fmt_num(total_remaining),
        }

    @tool
    def advance_time(self, hours: float) -> dict:
        """Advance the environment clock and fire scheduled inbound replies.

        Args:
            hours: Positive number of hours to advance the environment clock.

        Returns:
            {now, fired} with each fired event summary.
        """
        if hours is None or hours <= 0:
            return self._error(400, "hours must be a positive number")
        new_dt = self._now() + timedelta(hours=hours)
        pending = []
        for i, ev in enumerate(self.config.scheduled_events):
            if not ev.fired and _parse_ts(ev.scheduled_at) <= new_dt:
                pending.append((i, ev))
        pending.sort(key=lambda pair: (_parse_ts(pair[1].scheduled_at), pair[0]))
        fired = []
        for i, ev in pending:
            self.config.scheduled_events[i].fired = True
            self._apply_scheduled(ev)
            fired.append(self._fired_summary(ev))
        self.config.current_time = new_dt.isoformat()
        self._refresh_last_activity()
        return {"now": self.config.current_time, "fired": fired}


TOOL_CLASS = CookoutCoordinator
