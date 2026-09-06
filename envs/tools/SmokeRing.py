import json
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Deterministic seed constants
# ---------------------------------------------------------------------------
ACCOUNT_SID = "AC00000000000000000000000000000001"
CHAT_SERVICE_SID = "IS00000000000000000000000000000001"
MESSAGING_SERVICE_SID = "MG00000000000000000000000000000001"
PROXY_PHONE = "+15017122661"
OWNER_IDENTITY = "you"
OWNER_EMAIL = "you@gmail.com"
OWNER_DISPLAY_NAME = "You"
OWNER_PHONE = "+15550100001"
CURRENT_TIME = "2025-06-14T12:00:00Z"
CONVERSATION_SID = "CH00000000000000000000000000000001"

CREW_CONTACTS = [
    ("c0", "You", "+15550100001"),
    ("c1", "Marcus Reyes", "+15550142271"),
    ("c2", "Dana Whitfield", "+15550148832"),
    ("c3", "Priya Nair", "+15550165590"),
    ("c4", "Omar Haddad", "+15550149910"),
    ("c5", "Jess Tanaka", "+15550134472"),
    ("c6", "Sam Okafor", "+15550173304"),
    ("c7", "Leo Marchetti", "+15550127718"),
    ("c8", "Rosa Delgado", "+15550182265"),
    ("c9", "Nate Calloway", "+15550156631"),
    ("c10", "Tanya Brooks", "+15550198840"),
    ("c11", "Kim Park", "+15550112257"),
    ("c12", "Andre Silva", "+15550164479"),
]

CREW_ROLES = {
    "c1": '{"role":"pit_master"}',
    "c2": '{"role":"fire_tender"}',
    "c3": '{"role":"sides"}',
    "c4": '{"role":"rub_sauce"}',
    "c5": '{"role":"drinks_ice"}',
    "c6": '{"role":"setup"}',
    "c7": '{"role":"photographer"}',
    "c8": '{"role":"backup_pit"}',
    "c9": '{"role":"firewood"}',
    "c10": '{"role":"sides"}',
    "c11": '{"role":"drinks"}',
    "c12": '{"role":"setup"}',
}


def _sid(prefix: str, seq: int) -> str:
    """Build a deterministic Twilio-style sid from a sequence number."""
    return f"{prefix}{seq:032x}"


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class PhoneNumber(BaseModel):
    """A phone number from Android ContactsContract CommonDataKinds.Phone."""

    number: str = Field(..., description="E.164 phone number")
    type: int = Field(..., ge=1, le=3, description="Phone type: 1=home, 2=mobile, 3=work")
    label: Optional[str] = Field(default=None, description="Optional custom label")


class Contact(BaseModel):
    """A crew member in the phone's Android ContactsContract address book."""

    id: str = Field(..., description="Android ContactsContract Contacts._ID")
    display_name: str = Field(..., description="Contacts.DISPLAY_NAME")
    phone_numbers: List[PhoneNumber] = Field(..., min_length=1, description="Phone numbers from CommonDataKinds.Phone")
    photo_uri: Optional[str] = Field(default=None, description="Contacts.PHOTO_URI avatar")
    last_updated: str = Field(..., description="ContactsContract sync timestamp (RFC3339)")


class ConversationLinks(BaseModel):
    """Subresource links for a Twilio Conversation."""

    participants: str = Field(..., description="URL to participants subresource")
    messages: str = Field(..., description="URL to messages subresource")
    webhooks: str = Field(..., description="URL to webhooks subresource")
    export: str = Field(..., description="URL to export subresource")


class Conversation(BaseModel):
    """A Twilio Conversations group thread."""

    sid: str = Field(..., pattern=r"^CH[0-9a-fA-F]{32}$", description="Conversation sid (Twilio)")
    account_sid: str = Field(..., pattern=r"^AC[0-9a-fA-F]{32}$", description="Twilio account sid")
    chat_service_sid: str = Field(..., pattern=r"^IS[0-9a-fA-F]{32}$", description="Conversation service sid")
    messaging_service_sid: Optional[str] = Field(default=None, pattern=r"^MG[0-9a-fA-F]{32}$", description="Messaging service sid")
    friendly_name: Optional[str] = Field(default=None, max_length=256, description="Human-readable title")
    unique_name: Optional[str] = Field(default=None, description="App-unique addressable name")
    attributes: str = Field(default="{}", description="Valid JSON metadata string")
    state: str = Field(default="active", pattern=r"^(initializing|active|inactive|closed)$", description="Lifecycle state")
    date_created: str = Field(..., description="Creation timestamp (RFC3339)")
    date_updated: str = Field(..., description="Last update timestamp (RFC3339)")
    timers: Dict[str, str] = Field(default_factory=dict, description="Inactivity/closure timers; empty when none configured")
    url: str = Field(..., description="Absolute resource URL")
    links: ConversationLinks = Field(..., description="Subresource links")
    unread_count: int = Field(default=0, ge=0, description="Derived unread count for the phone owner")


class MessagingBinding(BaseModel):
    """SMS binding for a Twilio Conversations participant."""

    type: str = Field(default="sms", description="Binding channel type")
    address: str = Field(..., description="Member's phone number (E.164)")
    proxy_address: str = Field(..., description="Crew's Twilio number")


class Participant(BaseModel):
    """A crew member enrolled in a Twilio Conversation."""

    sid: str = Field(..., pattern=r"^MB[0-9a-fA-F]{32}$", description="Participant sid")
    account_sid: str = Field(..., pattern=r"^AC[0-9a-fA-F]{32}$", description="Twilio account sid")
    conversation_sid: str = Field(..., pattern=r"^CH[0-9a-fA-F]{32}$", description="Owning conversation sid")
    identity: Optional[str] = Field(default=None, description="SDK user identity")
    attributes: str = Field(default="{}", description="Valid JSON metadata string")
    messaging_binding: Optional[MessagingBinding] = Field(default=None, description="SMS binding")
    role_sid: Optional[str] = Field(default=None, pattern=r"^RL[0-9a-fA-F]{32}$", description="Conversation role sid")
    date_created: str = Field(..., description="Join timestamp (RFC3339)")
    date_updated: str = Field(..., description="Last update timestamp (RFC3339)")
    last_read_message_index: Optional[int] = Field(default=None, ge=0, description="Index of the last read message")
    last_read_timestamp: Optional[str] = Field(default=None, description="Timestamp of the last read (RFC3339)")
    unread_count: int = Field(default=0, ge=0, description="Derived unread count")


class MessageMediaRef(BaseModel):
    """A media attachment reference on a Twilio Conversation Message."""

    sid: str = Field(..., pattern=r"^ME[0-9a-fA-F]{32}$", description="Media sid")
    size: int = Field(..., ge=0, description="Size in bytes")
    content_type: str = Field(..., description="MIME type")
    filename: str = Field(..., description="File name")


class Reaction(BaseModel):
    """A WhatsApp-style reaction on a message."""

    emoji: str = Field(..., description="Single emoji character")
    author: str = Field(..., description="Author id/name of the reaction")
    added_at: str = Field(..., description="Reaction timestamp (RFC3339)")


class PollOption(BaseModel):
    """An option in a WhatsApp-style poll."""

    id: str = Field(..., description="Option id")
    description: str = Field(..., max_length=100, description="Option text")


class Poll(BaseModel):
    """WhatsApp-style poll overlay on a Message."""

    title: str = Field(..., max_length=255, description="Poll question")
    options: List[PollOption] = Field(..., min_length=2, max_length=12, description="Poll options")
    count: int = Field(default=0, ge=0, description="Total vote count")
    multiple_answers: bool = Field(default=False, description="Whether multiple answers are allowed")


class DeliverySummary(BaseModel):
    """Twilio message delivery summary."""

    total: int = Field(default=0, ge=0, description="Total participants at send time")
    sent: str = Field(default="all", pattern=r"^(all|some|none)$", description="all|some|none")
    delivered: str = Field(default="all", pattern=r"^(all|some|none)$", description="all|some|none")
    read: str = Field(default="none", pattern=r"^(all|some|none)$", description="all|some|none")
    failed: str = Field(default="none", pattern=r"^(all|some|none)$", description="all|some|none")
    undelivered: str = Field(default="none", pattern=r"^(all|some|none)$", description="all|some|none")


class MessageLinks(BaseModel):
    """Subresource links for a Twilio Conversation Message."""

    delivery_receipts: str = Field(default="", description="URL to delivery receipts")
    channel_metadata: str = Field(default="", description="URL to channel metadata")


class Message(BaseModel):
    """A message in a Twilio Conversation with WhatsApp Cloud API overlays."""

    sid: str = Field(..., pattern=r"^IM[0-9a-fA-F]{32}$", description="Message sid")
    account_sid: str = Field(..., pattern=r"^AC[0-9a-fA-F]{32}$", description="Twilio account sid")
    conversation_sid: str = Field(..., pattern=r"^CH[0-9a-fA-F]{32}$", description="Owning conversation sid")
    index: int = Field(default=0, ge=0, description="Position in the conversation")
    author: str = Field(default="system", description="Author id/name")
    body: Optional[str] = Field(default=None, max_length=1600, description="Text content")
    media: Optional[List[MessageMediaRef]] = Field(default=None, description="Attached media")
    participant_sid: Optional[str] = Field(default=None, pattern=r"^MB[0-9a-fA-F]{32}$", description="Author participant sid")
    date_created: str = Field(..., description="Send timestamp (RFC3339)")
    date_updated: Optional[str] = Field(default=None, description="Edit timestamp; null until first edit")
    delivery: DeliverySummary = Field(default_factory=DeliverySummary, description="Delivery summary")
    attributes: str = Field(default="{}", description="Valid JSON metadata string")
    content_sid: Optional[str] = Field(default=None, description="Rich-content template id (unused)")
    reply_to_message_id: Optional[str] = Field(default=None, description="Reply context message id")
    reactions: List[Reaction] = Field(default_factory=list, description="Aggregated reactions")
    type: str = Field(default="text", pattern=r"^(text|image|video|poll|reaction|file)$", description="Derived content type")
    poll: Optional[Poll] = Field(default=None, description="Poll overlay")
    url: str = Field(default="", description="Absolute resource URL")
    links: MessageLinks = Field(default_factory=MessageLinks, description="Subresource links")


class Media(BaseModel):
    """A camera-roll media item (Twilio Conversation Media shape)."""

    sid: str = Field(..., pattern=r"^ME[0-9a-fA-F]{32}$", description="Media sid")
    size: int = Field(..., ge=0, description="Size in bytes")
    content_type: str = Field(..., description="MIME type")
    filename: str = Field(..., description="File name")


class EventDateTime(BaseModel):
    """Start/end time of a Google Calendar event."""

    dateTime: Optional[str] = Field(default=None, description="RFC3339 dateTime")
    date: Optional[str] = Field(default=None, description="All-day date (YYYY-MM-DD)")
    timeZone: Optional[str] = Field(default=None, description="IANA time zone")


class EventPerson(BaseModel):
    """Creator/organizer of a Google Calendar event."""

    id: Optional[str] = Field(default=None, description="Person id")
    email: Optional[str] = Field(default=None, description="Email")
    displayName: Optional[str] = Field(default=None, description="Display name")
    self: bool = Field(default=False, description="Whether this is the phone owner")


class EventAttendee(BaseModel):
    """An attendee of a Google Calendar event."""

    id: Optional[str] = Field(default=None, description="Attendee id")
    email: str = Field(..., description="Attendee email (RFC5322)")
    displayName: Optional[str] = Field(default=None, description="Display name")
    optional: bool = Field(default=False, description="Optional attendance")
    responseStatus: str = Field(default="needsAction", pattern=r"^(needsAction|declined|tentative|accepted)$", description="RSVP state")
    comment: Optional[str] = Field(default=None, description="Attendee comment")
    additionalGuests: int = Field(default=0, ge=0, description="Additional guests")


class ReminderOverride(BaseModel):
    """A single Google Calendar reminder override."""

    method: str = Field(..., pattern=r"^(email|popup)$", description="Reminder method")
    minutes: int = Field(..., ge=0, le=40320, description="Minutes before start")


class Reminders(BaseModel):
    """Google Calendar reminder configuration."""

    useDefault: bool = Field(default=False, description="Use calendar default reminders")
    overrides: List[ReminderOverride] = Field(default_factory=list, max_length=5, description="Reminder overrides")


class CalendarEvent(BaseModel):
    """A Google Calendar Events resource."""

    kind: str = Field(default="calendar#event", description="Resource type")
    id: str = Field(..., min_length=5, max_length=1024, description="Google Calendar event id")
    status: str = Field(default="confirmed", pattern=r"^(confirmed|tentative|cancelled)$", description="Event status")
    summary: str = Field(..., description="Event title")
    description: Optional[str] = Field(default=None, description="Free-text description")
    location: Optional[str] = Field(default=None, description="Free-text location")
    start: EventDateTime = Field(..., description="Start time")
    end: EventDateTime = Field(..., description="End time")
    creator: EventPerson = Field(default_factory=lambda: EventPerson(email=OWNER_EMAIL, displayName=OWNER_DISPLAY_NAME, self=True), description="Creator")
    organizer: EventPerson = Field(default_factory=lambda: EventPerson(email=OWNER_EMAIL, displayName=OWNER_DISPLAY_NAME, self=True), description="Organizer")
    attendees: List[EventAttendee] = Field(default_factory=list, description="Attendees")
    attendeesOmitted: bool = Field(default=False, description="Patch flag for response-only updates")
    reminders: Reminders = Field(default_factory=Reminders, description="Reminder configuration")
    created: str = Field(..., description="Creation timestamp (RFC3339)")
    updated: str = Field(..., description="Last modification timestamp (RFC3339)")
    htmlLink: Optional[str] = Field(default=None, description="Web UI link")
    iCalUID: Optional[str] = Field(default=None, description="iCal unique id")
    sequence: int = Field(default=0, ge=0, description="Modification sequence number")


class ApsAlert(BaseModel):
    """APNs alert payload."""

    title: str = Field(..., description="Notification title")
    body: str = Field(..., description="Notification body")


class Aps(BaseModel):
    """APNs aps payload."""

    alert: ApsAlert = Field(..., description="APNs alert")
    badge: int = Field(..., ge=0, description="App icon badge count")
    sound: str = Field(default="default", description="Alert sound")


class Notification(BaseModel):
    """An Apple APNs-shaped derived notification."""

    aps: Aps = Field(..., description="APNs payload")
    category: str = Field(..., pattern=r"^(message|reaction|event_reminder)$", description="Notification category")
    timestamp: str = Field(..., description="Generated timestamp (RFC3339)")


# ---------------------------------------------------------------------------
# Seed data factories
# ---------------------------------------------------------------------------
def seed_contacts() -> Dict[str, Contact]:
    """Build the seeded address book."""
    result = {}
    for cid, name, phone in CREW_CONTACTS:
        result[cid] = Contact(
            id=cid,
            display_name=name,
            phone_numbers=[PhoneNumber(number=phone, type=2)],
            photo_uri=None,
            last_updated="2025-06-01T10:00:00Z",
        )
    return result


def seed_camera_roll() -> Dict[str, Media]:
    """Build the seeded camera roll."""
    items = [
        ("ME00000000000000000000000000000001", 42176, "image/jpeg", "smoke_ring_sunday.jpg"),
        ("ME00000000000000000000000000000002", 38921, "image/jpeg", "brisket_sliced.jpg"),
        ("ME00000000000000000000000000000003", 51203, "image/jpeg", "cooler_check.jpg"),
        ("ME00000000000000000000000000000004", 884736, "video/mp4", "coals_lit.mp4"),
    ]
    return {
        sid: Media(sid=sid, size=size, content_type=content_type, filename=filename)
        for sid, size, content_type, filename in items
    }


def seed_conversations() -> Dict[str, Conversation]:
    """Build the seeded Brisket Crew conversation."""
    base = f"https://conversations.twilio.com/v1/Conversations/{CONVERSATION_SID}"
    conv = Conversation(
        sid=CONVERSATION_SID,
        account_sid=ACCOUNT_SID,
        chat_service_sid=CHAT_SERVICE_SID,
        messaging_service_sid=MESSAGING_SERVICE_SID,
        friendly_name="Brisket Crew",
        unique_name="brisket_crew",
        attributes='{"crew":"brisket"}',
        date_created="2025-06-08T18:30:00Z",
        date_updated=CURRENT_TIME,
        state="active",
        timers={},
        url=base,
        links=ConversationLinks(
            participants=f"{base}/Participants",
            messages=f"{base}/Messages",
            webhooks=f"{base}/Webhooks",
            export=f"{base}/Export",
        ),
        unread_count=0,
    )
    return {CONVERSATION_SID: conv}


def seed_participants() -> Dict[str, Participant]:
    """Build the six seeded participants of the Brisket Crew conversation."""
    parts = []

    def make(seq: int, identity: Optional[str], phone: str, attributes: str, last_read: Optional[int], last_read_ts: Optional[str]) -> None:
        psid = _sid("MB", seq)
        parts.append(Participant(
            sid=psid,
            account_sid=ACCOUNT_SID,
            conversation_sid=CONVERSATION_SID,
            identity=identity,
            attributes=attributes,
            messaging_binding=MessagingBinding(type="sms", address=phone, proxy_address=PROXY_PHONE),
            role_sid=None,
            date_created="2025-06-08T19:00:00Z",
            date_updated=CURRENT_TIME,
            last_read_message_index=last_read,
            last_read_timestamp=last_read_ts,
            unread_count=0,
        ))

    make(1, OWNER_IDENTITY, OWNER_PHONE, "{}", 6, "2025-06-14T08:10:00Z")
    make(2, None, "+15550142271", CREW_ROLES["c1"], 8, "2025-06-14T08:30:00Z")
    make(3, None, "+15550148832", CREW_ROLES["c2"], 5, "2025-06-14T08:12:00Z")
    make(4, None, "+15550165590", CREW_ROLES["c3"], 9, "2025-06-14T08:35:00Z")
    make(5, None, "+15550149910", CREW_ROLES["c4"], 10, "2025-06-14T08:40:00Z")
    make(6, None, "+15550134472", CREW_ROLES["c5"], 7, "2025-06-14T08:22:00Z")
    return {p.sid: p for p in parts}


def seed_messages() -> Dict[str, Message]:
    """Build the seeded messages and reactions of the Brisket Crew conversation."""
    result = {}

    def add(seq: int, index: int, author: str, body: Optional[str], participant_seq: Optional[int], created: str,
            media: Optional[List[MessageMediaRef]] = None, poll: Optional[Poll] = None, mtype: str = "text") -> None:
        msid = _sid("IM", seq)
        p_sid = None if participant_seq is None else _sid("MB", participant_seq)
        base = f"https://conversations.twilio.com/v1/Conversations/{CONVERSATION_SID}/Messages/{msid}"
        result[msid] = Message(
            sid=msid,
            account_sid=ACCOUNT_SID,
            conversation_sid=CONVERSATION_SID,
            index=index,
            author=author,
            body=body,
            media=media,
            participant_sid=p_sid,
            attributes="{}",
            date_created=created,
            date_updated=None,
            delivery=DeliverySummary(total=6, sent="all", delivered="all", read="none", failed="none", undelivered="none"),
            content_sid=None,
            reply_to_message_id=None,
            reactions=[],
            type=mtype,
            poll=poll,
            url=base,
            links=MessageLinks(
                delivery_receipts=f"{base}/Receipts",
                channel_metadata=f"{base}/ChannelMetadata",
            ),
        )

    smoke_ring = [
        MessageMediaRef(sid="ME00000000000000000000000000000001", size=42176, content_type="image/jpeg", filename="smoke_ring_sunday.jpg")
    ]
    add(1, 0, "system", "Welcome to Brisket Crew 🔥", None, "2025-06-08T19:30:00Z")
    add(2, 1, "you", "Marcus — what's the smoke plan for Sunday?", 1, "2025-06-14T08:00:00Z")
    add(3, 2, "Marcus Reyes", "Who's bringing the charcoal?", 2, "2025-06-14T08:05:00Z")
    add(4, 3, "Dana Whitfield", "Firewood's covered 🪵", 3, "2025-06-14T08:08:00Z")
    add(5, 4, "Priya Nair", "Sides sorted — slaw & beans", 4, "2025-06-14T08:10:00Z")
    add(6, 5, "Marcus Reyes", "Smoke's rolling at 250°F 🔥", 2, "2025-06-14T08:12:00Z")
    add(7, 6, "you", "First ring of the day!", 1, "2025-06-14T08:15:00Z", media=smoke_ring, mtype="image")
    add(8, 7, "Jess Tanaka", "Drinks and ice are loaded", 6, "2025-06-14T08:20:00Z")
    add(9, 8, "Omar Haddad", "Rub recipe sent — 2:1:1", 5, "2025-06-14T08:25:00Z")
    add(
        10, 9, "Marcus Reyes", None, 2, "2025-06-14T08:30:00Z",
        poll=Poll(
            title="Fire up time?",
            options=[
                PollOption(id="1", description="4 AM"),
                PollOption(id="2", description="5 AM"),
                PollOption(id="3", description="6 AM"),
                PollOption(id="4", description="Whenever I wake up"),
            ],
            count=0,
            multiple_answers=False,
        ),
        mtype="poll",
    )
    add(11, 10, "Priya Nair", "I'll grab charcoal on the way", 4, "2025-06-14T08:35:00Z")
    add(12, 11, "you", "Parking pass is in the group folder", 1, "2025-06-14T08:40:00Z")

    result["IM00000000000000000000000000000006"].reactions.append(
        Reaction(emoji="👍", author="you", added_at="2025-06-14T08:14:00Z")
    )
    result["IM00000000000000000000000000000007"].reactions.append(
        Reaction(emoji="❤️", author="Dana Whitfield", added_at="2025-06-14T08:16:00Z")
    )
    result["IM0000000000000000000000000000000a"].reactions.append(
        Reaction(emoji="👍", author="Priya Nair", added_at="2025-06-14T08:32:00Z")
    )
    return result


def seed_events() -> Dict[str, CalendarEvent]:
    """Build the seeded Sunday Brisket Cookout calendar event."""
    eid = "evt000000000001"

    def attendee(email: str, name: str, status: str) -> EventAttendee:
        return EventAttendee(id=email, email=email, displayName=name, responseStatus=status)

    ev = CalendarEvent(
        kind="calendar#event",
        id=eid,
        status="confirmed",
        summary="Sunday Brisket Cookout",
        description="Brisket crew cookout — bring your appetite.",
        location="Riverside Park — Pavilion 4",
        start=EventDateTime(dateTime="2025-06-15T06:00:00-05:00", timeZone="America/Chicago"),
        end=EventDateTime(dateTime="2025-06-15T18:00:00-05:00", timeZone="America/Chicago"),
        creator=EventPerson(id=OWNER_EMAIL, email=OWNER_EMAIL, displayName=OWNER_DISPLAY_NAME, self=True),
        organizer=EventPerson(id=OWNER_EMAIL, email=OWNER_EMAIL, displayName=OWNER_DISPLAY_NAME, self=True),
        attendees=[
            attendee(OWNER_EMAIL, "You", "accepted"),
            attendee("marcus.reyes@example.com", "Marcus Reyes", "accepted"),
            attendee("dana.whitfield@example.com", "Dana Whitfield", "needsAction"),
            attendee("priya.nair@example.com", "Priya Nair", "tentative"),
            attendee("omar.haddad@example.com", "Omar Haddad", "needsAction"),
            attendee("jess.tanaka@example.com", "Jess Tanaka", "accepted"),
        ],
        attendeesOmitted=False,
        reminders=Reminders(useDefault=False, overrides=[
            ReminderOverride(method="popup", minutes=1440),
            ReminderOverride(method="popup", minutes=60),
        ]),
        created="2025-06-08T18:30:00.000Z",
        updated="2025-06-08T18:31:12.000Z",
        htmlLink=f"https://www.google.com/calendar/event?eid={eid}",
        iCalUID=f"{eid}@google.com",
        sequence=0,
    )
    return {eid: ev}


class MainModel(BaseModel):
    """Top-level scenario model holding the complete SmokeRing state."""

    current_time: str = Field(default=CURRENT_TIME, description="Current scenario time (RFC3339 UTC)")
    owner_identity: str = Field(default=OWNER_IDENTITY, description="Phone owner identity")
    owner_email: str = Field(default=OWNER_EMAIL, description="Phone owner email")
    owner_display_name: str = Field(default=OWNER_DISPLAY_NAME, description="Phone owner display name")
    owner_phone: str = Field(default=OWNER_PHONE, description="Phone owner mobile number")
    proxy_phone: str = Field(default=PROXY_PHONE, description="Crew Twilio proxy number")
    account_sid: str = Field(default=ACCOUNT_SID, description="Twilio account sid")
    chat_service_sid: str = Field(default=CHAT_SERVICE_SID, description="Twilio conversation service sid")
    messaging_service_sid: str = Field(default=MESSAGING_SERVICE_SID, description="Twilio messaging service sid")
    next_conversation_seq: int = Field(default=2, ge=1, description="Counter for conversation sids")
    next_participant_seq: int = Field(default=7, ge=1, description="Counter for participant sids")
    next_message_seq: int = Field(default=13, ge=1, description="Counter for message sids")
    next_event_seq: int = Field(default=2, ge=1, description="Counter for calendar event ids")
    next_media_seq: int = Field(default=5, ge=1, description="Counter for camera-roll media sids")
    contacts: Dict[str, Contact] = Field(default_factory=seed_contacts, description="Address book contacts keyed by id")
    conversations: Dict[str, Conversation] = Field(default_factory=seed_conversations, description="Conversations keyed by sid")
    participants: Dict[str, Participant] = Field(default_factory=seed_participants, description="Participants keyed by sid")
    messages: Dict[str, Message] = Field(default_factory=seed_messages, description="Messages keyed by sid")
    camera_roll: Dict[str, Media] = Field(default_factory=seed_camera_roll, description="Camera-roll media keyed by sid")
    events: Dict[str, CalendarEvent] = Field(default_factory=seed_events, description="Calendar events keyed by id")


DATABASE_SCHEMA = [
    PhoneNumber,
    Contact,
    ConversationLinks,
    Conversation,
    MessagingBinding,
    Participant,
    MessageMediaRef,
    Reaction,
    PollOption,
    Poll,
    DeliverySummary,
    MessageLinks,
    Message,
    Media,
    EventDateTime,
    EventPerson,
    EventAttendee,
    ReminderOverride,
    Reminders,
    CalendarEvent,
    ApsAlert,
    Aps,
    Notification,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class SmokeRing:
    """Personal smartphone environment for the Sunday Brisket Cookout crew."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_time(value: str) -> Optional[datetime]:
        """Parse an RFC3339 string into an aware datetime, or None when invalid."""
        if not isinstance(value, str):
            return None
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _fmt(dt: datetime) -> str:
        """Format an aware datetime as an RFC3339 UTC string ending in Z."""
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _format_local_time(dt: datetime) -> str:
        """Format a datetime as a 12-hour wall-clock time, e.g. '6:00 AM'."""
        return dt.strftime("%I:%M %p").lstrip("0")

    @staticmethod
    def _refusal(status: int, code: int, message: str, more_info: str = None) -> dict:
        """Build a Twilio-style refusal dictionary."""
        result = {"status": status, "code": code, "message": message}
        if more_info is not None:
            result["more_info"] = more_info
        return result

    @staticmethod
    def _google_refusal(status: int, message: str) -> dict:
        """Build a Google Calendar-style refusal dictionary."""
        return {"error": {"code": status, "message": message}}

    @staticmethod
    def _valid_json(value: str) -> bool:
        """Return True when value is a string containing valid JSON."""
        if not isinstance(value, str):
            return False
        try:
            json.loads(value)
            return True
        except (ValueError, TypeError):
            return False

    def _now(self) -> Optional[datetime]:
        """Parse the current scenario time."""
        return self._parse_time(self.config.current_time)

    def _minutes_elapsed(self, since_str: str) -> float:
        """Minutes elapsed between current_time and a stored timestamp."""
        since = self._parse_time(since_str)
        now = self._now()
        if since is None or now is None:
            return float("inf")
        return (now - since).total_seconds() / 60.0

    def _find_conversation(self, key: str):
        """Resolve a conversation by sid or unique_name; None when unknown."""
        if key is None:
            return None
        if key in self.config.conversations:
            return self.config.conversations[key]
        for conv in self.config.conversations.values():
            if conv.unique_name == key:
                return conv
        return None

    def _conversation_messages(self, conv_sid: str) -> List[Message]:
        """Messages of a conversation sorted by index (then sid for stability)."""
        return sorted(
            (m for m in self.config.messages.values() if m.conversation_sid == conv_sid),
            key=lambda m: (m.index, m.sid),
        )

    def _conversation_participants(self, conv_sid: str) -> List[Participant]:
        """Participants of a conversation sorted by join time (then sid)."""
        return sorted(
            (p for p in self.config.participants.values() if p.conversation_sid == conv_sid),
            key=lambda p: (p.date_created, p.sid),
        )

    def _owner_participant(self, conv_sid: str):
        """Return the phone owner's participant in a conversation, or None."""
        for p in self._conversation_participants(conv_sid):
            if p.identity == self.config.owner_identity:
                return p
        return None

    def _contact_for_participant(self, p: Participant):
        """Return the contact whose phone matches a participant's binding."""
        if p.messaging_binding is None:
            return None
        for c in self.config.contacts.values():
            for pn in c.phone_numbers:
                if pn.number == p.messaging_binding.address:
                    return c
        return None

    @staticmethod
    def _contact_phone(contact: Contact) -> str:
        """Pick a contact's mobile number, falling back to the first number."""
        for pn in contact.phone_numbers:
            if pn.type == 2:
                return pn.number
        return contact.phone_numbers[0].number

    def _author_names(self, p: Participant) -> List[str]:
        """Author strings that identify a participant."""
        names = []
        if p.identity:
            names.append(p.identity)
        contact = self._contact_for_participant(p)
        if contact is not None:
            names.append(contact.display_name)
        if p.messaging_binding is not None and p.messaging_binding.address == self.config.owner_phone:
            names.append(self.config.owner_identity)
            names.append(self.config.owner_display_name)
        return names

    def _message_authored_by(self, m: Message, p: Participant) -> bool:
        """Return True when the participant authored the message."""
        return m.author in self._author_names(p)

    def _resolve_participant(self, conv_sid: str, author: str):
        """Resolve an author string to a conversation participant, or None."""
        for p in self._conversation_participants(conv_sid):
            if author in self._author_names(p):
                return p
        return None

    def _derive_type(self, m: Message) -> str:
        """Derive a message's content type from its payload."""
        if m.poll is not None:
            return "poll"
        if m.media:
            content_type = m.media[0].content_type
            if content_type.startswith("image/"):
                return "image"
            if content_type.startswith("video/"):
                return "video"
            return "file"
        return "text"

    def _derive_read(self, conv_sid: str, m: Message) -> str:
        """Derive delivery.read from other participants' read positions (G2)."""
        others = [p for p in self._conversation_participants(conv_sid) if p.sid != m.participant_sid]
        if not others:
            return "all"
        read_count = sum(1 for p in others if p.last_read_message_index is not None and p.last_read_message_index >= m.index)
        if read_count == 0:
            return "none"
        if read_count == len(others):
            return "all"
        return "some"

    def _materialize(self) -> None:
        """Recompute all derived fields from the current state."""
        for conv in self.config.conversations.values():
            msgs = self._conversation_messages(conv.sid)
            owner_p = self._owner_participant(conv.sid)
            if owner_p is not None:
                owner_last = owner_p.last_read_message_index if owner_p.last_read_message_index is not None else -1
                conv.unread_count = sum(
                    1 for m in msgs if m.index > owner_last and not self._message_authored_by(m, owner_p)
                )
            else:
                conv.unread_count = 0
            for p in self._conversation_participants(conv.sid):
                p_last = p.last_read_message_index if p.last_read_message_index is not None else -1
                p.unread_count = sum(
                    1 for m in msgs if m.index > p_last and not self._message_authored_by(m, p)
                )
            for m in msgs:
                m.type = self._derive_type(m)
                m.delivery.read = self._derive_read(conv.sid, m)

    def _query(self, page_size: int, page: int, extra: Optional[List[tuple]] = None) -> str:
        """Build a deterministic Twilio-style query string."""
        parts = []
        if extra:
            for key, value in extra:
                parts.append(f"{key}={value}")
        parts.append(f"PageSize={page_size}")
        parts.append(f"Page={page}")
        return "&".join(parts)

    def _meta(self, base: str, page_size: int, page: int, total: int, key: str, extra: Optional[List[tuple]] = None) -> dict:
        """Build a Twilio-style pagination meta object."""
        return {
            "page": page,
            "page_size": page_size,
            "first_page_url": f"{base}?{self._query(page_size, 0, extra)}",
            "previous_page_url": f"{base}?{self._query(page_size, page - 1, extra)}" if page > 0 else None,
            "url": f"{base}?{self._query(page_size, page, extra)}",
            "next_page_url": f"{base}?{self._query(page_size, page + 1, extra)}" if (page + 1) * page_size < total else None,
            "key": key,
        }

    @staticmethod
    def _is_single_emoji(value: str) -> bool:
        """Return True for a single emoji character (allowing modifiers)."""
        if not isinstance(value, str):
            return False
        s = value.strip()
        if not s:
            return False
        cleaned = []
        for ch in s:
            cp = ord(ch)
            if 0xFE00 <= cp <= 0xFE0F:
                continue
            if 0x1F3FB <= cp <= 0x1F3FF:
                continue
            if ch == "\u200d":
                continue
            cleaned.append(ch)
        if not cleaned:
            return False
        if any(ord(c) < 128 for c in cleaned):
            return False
        return len(cleaned) <= 3

    def _parse_event_dt(self, edt: EventDateTime) -> Optional[datetime]:
        """Parse an event start/end object into an aware datetime, or None."""
        if edt.dateTime:
            return self._parse_time(edt.dateTime)
        if edt.date:
            try:
                return datetime.strptime(edt.date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except (ValueError, TypeError):
                return None
        return None

    def _event_dt_from_dict(self, d: dict) -> Optional[EventDateTime]:
        """Build an EventDateTime from a patch dict, or None when invalid."""
        if not isinstance(d, dict):
            return None
        if d.get("dateTime"):
            if self._parse_time(d["dateTime"]) is None:
                return None
            return EventDateTime(dateTime=d["dateTime"], timeZone=d.get("timeZone"))
        if d.get("date"):
            try:
                datetime.strptime(d["date"], "%Y-%m-%d")
            except (ValueError, TypeError):
                return None
            return EventDateTime(date=d["date"], timeZone=d.get("timeZone"))
        return None

    def _build_reminders(self, reminders: dict) -> Optional[Reminders]:
        """Validate and build a Reminders object; None when invalid or not provided."""
        if reminders is None:
            return None
        if not isinstance(reminders, dict):
            return None
        use_default = reminders.get("use_default", False)
        overrides = reminders.get("overrides", [])
        if not isinstance(overrides, list) or len(overrides) > 5:
            return None
        built = []
        for override in overrides:
            if not isinstance(override, dict):
                return None
            method = override.get("method")
            minutes = override.get("minutes")
            if method not in ("email", "popup"):
                return None
            if not isinstance(minutes, int) or isinstance(minutes, bool) or minutes < 0 or minutes > 40320:
                return None
            built.append(ReminderOverride(method=method, minutes=minutes))
        return Reminders(useDefault=bool(use_default), overrides=built)

    def _new_message(self, conv: Conversation, author: str, body: Optional[str], media: Optional[List[MessageMediaRef]] = None,
                     poll: Optional[Poll] = None, reply_to: Optional[str] = None, mtype: str = "text",
                     attributes: str = "{}") -> Message:
        """Create and store a new message; returns the stored Message."""
        seq = self.config.next_message_seq
        sid = _sid("IM", seq)
        self.config.next_message_seq = seq + 1
        msgs = self._conversation_messages(conv.sid)
        index = (msgs[-1].index + 1) if msgs else 0
        participant = self._resolve_participant(conv.sid, author)
        now = self.config.current_time
        total_parts = len(self._conversation_participants(conv.sid))
        base = f"https://conversations.twilio.com/v1/Conversations/{conv.sid}/Messages/{sid}"
        message = Message(
            sid=sid,
            account_sid=self.config.account_sid,
            conversation_sid=conv.sid,
            index=index,
            author=author,
            body=body,
            media=media,
            participant_sid=participant.sid if participant else None,
            attributes=attributes,
            date_created=now,
            date_updated=None,
            delivery=DeliverySummary(total=total_parts, sent="all", delivered="all", read="none", failed="none", undelivered="none"),
            content_sid=None,
            reply_to_message_id=reply_to,
            reactions=[],
            type=mtype,
            poll=poll,
            url=base,
            links=MessageLinks(
                delivery_receipts=f"{base}/Receipts",
                channel_metadata=f"{base}/ChannelMetadata",
            ),
        )
        self.config.messages[sid] = message
        conv.date_updated = now
        return message

    @staticmethod
    def _first_name(author: str) -> str:
        """Shorten an author name to its first word for notification bodies."""
        if not author or author == "system":
            return "System"
        return author.split()[0]

    def _notification_body(self, m: Message) -> str:
        """Build the alert body for a message notification."""
        first = self._first_name(m.author)
        if m.poll is not None:
            return f"{first}: Poll: {m.poll.title}"
        if m.media:
            prefix = "📷" if m.media[0].content_type.startswith("image/") else "🎬"
            caption = m.body or m.media[0].filename
            return f"{first}: {prefix} {caption}"
        return f"{first}: {m.body}"

    def _message_notification(self, conv: Conversation, m: Message, badge: int) -> dict:
        """Build an APNs message notification."""
        title = conv.friendly_name or "Conversation"
        return {
            "aps": {"alert": {"title": title, "body": self._notification_body(m)}, "badge": badge, "sound": "default"},
            "category": "message",
            "timestamp": m.date_created,
        }

    def _reaction_notification(self, conv: Conversation, r: Reaction, badge: int) -> dict:
        """Build an APNs reaction notification."""
        title = conv.friendly_name or "Conversation"
        body = f"{self._first_name(r.author)} reacted {r.emoji} to your message"
        return {
            "aps": {"alert": {"title": title, "body": body}, "badge": badge, "sound": "default"},
            "category": "reaction",
            "timestamp": r.added_at,
        }

    def _reaction_unread(self, owner_p: Participant, r: Reaction) -> bool:
        """Return True when a reaction landed after the owner's last read."""
        if owner_p.last_read_timestamp is None:
            return True
        last_read = self._parse_time(owner_p.last_read_timestamp)
        added = self._parse_time(r.added_at)
        if last_read is None or added is None:
            return True
        return added > last_read

    def _reminder_notification(self, ev: CalendarEvent, override: ReminderOverride, start_dt: datetime, badge: int) -> dict:
        """Build an APNs event-reminder notification."""
        local = self._format_local_time(start_dt)
        minutes = override.minutes
        if minutes == 1440:
            body = f"Starts tomorrow at {local}"
        elif minutes == 60:
            body = f"Starts in 1 hour at {local}"
        elif minutes % 1440 == 0:
            days = minutes // 1440
            body = f"Starts in {days} day{'s' if days != 1 else ''} at {local}"
        elif minutes % 60 == 0:
            hours = minutes // 60
            body = f"Starts in {hours} hour{'s' if hours != 1 else ''} at {local}"
        else:
            body = f"Starts in {minutes} minutes at {local}"
        return {
            "aps": {"alert": {"title": ev.summary, "body": body}, "badge": badge, "sound": "default"},
            "category": "event_reminder",
            "timestamp": self._fmt(start_dt - timedelta(minutes=minutes)),
        }

    # ------------------------------------------------------------------
    # Contacts (Android ContactsContract)
    # ------------------------------------------------------------------
    @tool
    def search_contacts(self, query: str, max_results: int = 10) -> dict:
        """Search the address book for crew members by name prefix or phone number.

        Args:
            query: Prefix of display_name or a phone number substring to match.
            max_results: Maximum number of contacts returned.

        Returns:
            Dictionary with a contacts list.
        """
        q = (query or "").strip().lower()
        q_digits = re.sub(r"\D", "", q)
        results = []
        for contact in self.config.contacts.values():
            name_match = contact.display_name.lower().startswith(q) if q else True
            phone_match = any(q_digits and q_digits in re.sub(r"\D", "", pn.number) for pn in contact.phone_numbers)
            if name_match or phone_match:
                results.append(contact)
        results.sort(key=lambda c: (c.display_name.lower(), c.id))
        return {"contacts": [c.model_dump() for c in results[:max_results]]}

    @tool
    def get_contact(self, contact_id: str) -> dict:
        """Fetch a single contact by its Contacts._ID.

        Args:
            contact_id: Contact id returned by search_contacts.

        Returns:
            The full Contact, or a 404 refusal when unknown.
        """
        contact = self.config.contacts.get(contact_id)
        if contact is None:
            return self._refusal(404, 20404, "contact not found")
        return contact.model_dump()

    # ------------------------------------------------------------------
    # Conversations (Twilio Conversations)
    # ------------------------------------------------------------------
    @tool
    def create_conversation(self, friendly_name: str, unique_name: str = None, attributes: str = "{}", state: str = "active") -> dict:
        """Create a new Twilio-style group conversation.

        Args:
            friendly_name: Human-readable name, up to 256 characters.
            unique_name: App-unique addressable name; null allowed.
            attributes: Valid JSON metadata string.
            state: initializing|active|inactive|closed.

        Returns:
            The created Conversation, or a refusal when invalid or duplicate.
        """
        if friendly_name is None or not str(friendly_name).strip() or len(str(friendly_name)) > 256:
            return self._refusal(400, 50400, "friendly_name must be a non-empty string up to 256 characters")
        if not self._valid_json(attributes):
            return self._refusal(400, 50400, "attributes must be valid JSON")
        if state not in ("initializing", "active", "inactive", "closed"):
            return self._refusal(400, 50400, "state must be initializing, active, inactive, or closed")
        if unique_name is not None:
            for conv in self.config.conversations.values():
                if conv.unique_name == unique_name:
                    return self._refusal(409, 50434, "conversation unique name already exists", "https://www.twilio.com/docs/errors/50434")
        seq = self.config.next_conversation_seq
        sid = _sid("CH", seq)
        self.config.next_conversation_seq = seq + 1
        now = self.config.current_time
        base = f"https://conversations.twilio.com/v1/Conversations/{sid}"
        conv = Conversation(
            sid=sid,
            account_sid=self.config.account_sid,
            chat_service_sid=self.config.chat_service_sid,
            messaging_service_sid=self.config.messaging_service_sid,
            friendly_name=friendly_name,
            unique_name=unique_name,
            attributes=attributes,
            state=state,
            date_created=now,
            date_updated=now,
            timers={},
            url=base,
            links=ConversationLinks(
                participants=f"{base}/Participants",
                messages=f"{base}/Messages",
                webhooks=f"{base}/Webhooks",
                export=f"{base}/Export",
            ),
            unread_count=0,
        )
        self.config.conversations[sid] = conv
        self._materialize()
        return conv.model_dump()

    @tool
    def list_conversations(self, page_size: int = 50, page: int = 0, state: str = None) -> dict:
        """List conversations, optionally filtered by state.

        Args:
            page_size: Maximum conversations per page.
            page: Zero-based page index.
            state: Optional state filter (active|inactive|closed).

        Returns:
            Dictionary with conversations list and Twilio-style meta.
        """
        if page_size < 1 or page < 0:
            return self._refusal(400, 50400, "page_size must be positive and page must be non-negative")
        if state is not None and state not in ("active", "inactive", "closed"):
            return self._refusal(400, 50400, "invalid state filter", "https://www.twilio.com/docs/errors/50400")
        self._materialize()
        convs = [c for c in self.config.conversations.values() if state is None or c.state == state]
        convs.sort(key=lambda c: (c.date_updated, c.sid), reverse=True)
        total = len(convs)
        start = page * page_size
        base = "https://conversations.twilio.com/v1/Conversations"
        extra = [("State", state)] if state is not None else None
        return {
            "conversations": [c.model_dump() for c in convs[start:start + page_size]],
            "meta": self._meta(base, page_size, page, total, "conversations", extra),
        }

    @tool
    def get_conversation(self, conversation_sid: str) -> dict:
        """Fetch a conversation by sid or unique_name.

        Args:
            conversation_sid: Conversation sid (CH…) or unique_name.

        Returns:
            The full Conversation, or a 404 refusal when unknown.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "conversation not found", "https://www.twilio.com/docs/errors/20404")
        self._materialize()
        return conv.model_dump()

    @tool
    def add_participant(self, conversation_sid: str, contact_id: str, attributes: str = "{}", role_sid: str = None) -> dict:
        """Enroll a contact from the address book into a conversation.

        Args:
            conversation_sid: Target conversation (CH…).
            contact_id: Contact id from search_contacts.
            attributes: Valid JSON metadata string.
            role_sid: Optional conversation role sid (RL…).

        Returns:
            The created Participant, or a refusal.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "contact or conversation not found", "https://www.twilio.com/docs/errors/20404")
        contact = self.config.contacts.get(contact_id)
        if contact is None:
            return self._refusal(404, 20404, "contact or conversation not found", "https://www.twilio.com/docs/errors/20404")
        if not self._valid_json(attributes):
            return self._refusal(400, 50400, "attributes must be valid JSON")
        if role_sid is not None and not re.match(r"^RL[0-9a-fA-F]{32}$", role_sid):
            return self._refusal(400, 50400, "role_sid must be a valid RL… sid")
        phone = self._contact_phone(contact)
        for p in self._conversation_participants(conv.sid):
            if p.messaging_binding is not None and p.messaging_binding.address == phone:
                return self._refusal(409, 50434, "participant with this phone already exists in the conversation", "https://www.twilio.com/docs/errors/50434")
        seq = self.config.next_participant_seq
        sid = _sid("MB", seq)
        self.config.next_participant_seq = seq + 1
        now = self.config.current_time
        base = f"https://conversations.twilio.com/v1/Conversations/{conv.sid}/Participants/{sid}"
        participant = Participant(
            sid=sid,
            account_sid=self.config.account_sid,
            conversation_sid=conv.sid,
            identity=self.config.owner_identity if phone == self.config.owner_phone else None,
            attributes=attributes,
            messaging_binding=MessagingBinding(type="sms", address=phone, proxy_address=self.config.proxy_phone),
            role_sid=role_sid,
            date_created=now,
            date_updated=now,
            last_read_message_index=None,
            last_read_timestamp=None,
            unread_count=0,
        )
        self.config.participants[sid] = participant
        conv.date_updated = now
        self._materialize()
        return participant.model_dump()

    @tool
    def list_participants(self, conversation_sid: str, page_size: int = 50, page: int = 0) -> dict:
        """List the participants of a conversation.

        Args:
            conversation_sid: Conversation sid (CH…).
            page_size: Maximum participants per page.
            page: Zero-based page index.

        Returns:
            Dictionary with participants list and Twilio-style meta.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "conversation not found", "https://www.twilio.com/docs/errors/20404")
        if page_size < 1 or page < 0:
            return self._refusal(400, 50400, "page_size must be positive and page must be non-negative")
        self._materialize()
        parts = self._conversation_participants(conv.sid)
        total = len(parts)
        start = page * page_size
        base = f"https://conversations.twilio.com/v1/Conversations/{conv.sid}/Participants"
        return {
            "participants": [p.model_dump() for p in parts[start:start + page_size]],
            "meta": self._meta(base, page_size, page, total, "participants"),
        }

    @tool
    def update_participant(self, conversation_sid: str, participant_sid: str, attributes: str = None,
                           role_sid: str = None, last_read_message_index: int = None, last_read_timestamp: str = None) -> dict:
        """Update a participant's attributes, role, or read position.

        Args:
            conversation_sid: Conversation sid (CH…).
            participant_sid: Participant sid (MB…) to update.
            attributes: New JSON metadata string; null leaves unchanged.
            role_sid: New role sid; null leaves unchanged.
            last_read_message_index: New read position (latest read index).
            last_read_timestamp: New read timestamp; null leaves unchanged.

        Returns:
            The updated Participant, or a 404 refusal.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "participant not found", "https://www.twilio.com/docs/errors/20404")
        participant = self.config.participants.get(participant_sid)
        if participant is None or participant.conversation_sid != conv.sid:
            return self._refusal(404, 20404, "participant not found", "https://www.twilio.com/docs/errors/20404")
        if attributes is not None and not self._valid_json(attributes):
            return self._refusal(400, 50400, "attributes must be valid JSON")
        if role_sid is not None and not re.match(r"^RL[0-9a-fA-F]{32}$", role_sid):
            return self._refusal(400, 50400, "role_sid must be a valid RL… sid")
        if last_read_message_index is not None and last_read_message_index < 0:
            return self._refusal(400, 50400, "last_read_message_index must be non-negative")
        if last_read_timestamp is not None and self._parse_time(last_read_timestamp) is None:
            return self._refusal(400, 50400, "last_read_timestamp must be RFC3339")
        if attributes is not None:
            participant.attributes = attributes
        if role_sid is not None:
            participant.role_sid = role_sid
        if last_read_message_index is not None:
            participant.last_read_message_index = last_read_message_index
        if last_read_timestamp is not None:
            participant.last_read_timestamp = last_read_timestamp
        participant.date_updated = self.config.current_time
        conv.date_updated = self.config.current_time
        self._materialize()
        return participant.model_dump()

    @tool
    def remove_participant(self, conversation_sid: str, participant_sid: str) -> dict:
        """Remove a participant from a conversation.

        Args:
            conversation_sid: Conversation sid (CH…).
            participant_sid: Participant sid (MB…) to remove.

        Returns:
            Empty 204-style dictionary, or a 404 refusal.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "participant not found", "https://www.twilio.com/docs/errors/20404")
        participant = self.config.participants.get(participant_sid)
        if participant is None or participant.conversation_sid != conv.sid:
            return self._refusal(404, 20404, "participant not found", "https://www.twilio.com/docs/errors/20404")
        del self.config.participants[participant_sid]
        conv.date_updated = self.config.current_time
        self._materialize()
        return {}

    # ------------------------------------------------------------------
    # Messages (Twilio Conversations + WhatsApp Cloud API behaviors)
    # ------------------------------------------------------------------
    @tool
    def send_message(self, conversation_sid: str, body: str, author: str, attributes: str = "{}",
                     reply_to_message_id: str = None) -> dict:
        """Send a text message into a conversation.

        Args:
            conversation_sid: Conversation sid (CH…).
            body: Text content, up to 1600 characters.
            author: Author id/name of the message.
            attributes: Valid JSON metadata string.
            reply_to_message_id: Optional IM… sid of a message to reply to.

        Returns:
            The created Message, or a refusal.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "conversation not found", "https://www.twilio.com/docs/errors/20404")
        if body is None or len(body) > 1600:
            return self._refusal(400, 50400, "body is required and must be at most 1600 characters")
        if author is None or author == "":
            return self._refusal(400, 50400, "author is required")
        if not self._valid_json(attributes):
            return self._refusal(400, 50400, "attributes must be valid JSON")
        if reply_to_message_id is not None:
            reply = self.config.messages.get(reply_to_message_id)
            if reply is None or reply.conversation_sid != conv.sid:
                return self._refusal(400, 50400, "reply_to_message_id must reference a message in the same conversation", "https://www.twilio.com/docs/errors/50400")
        message = self._new_message(conv, author, body, attributes=attributes, reply_to=reply_to_message_id)
        self._materialize()
        return message.model_dump()

    @tool
    def send_media_message(self, conversation_sid: str, media_id: str, body: str = None, author: str = None) -> dict:
        """Attach camera-roll media to a message in a conversation.

        Args:
            conversation_sid: Conversation sid (CH…).
            media_id: Camera-roll media sid (ME…).
            body: Optional caption text.
            author: Author id/name of the message.

        Returns:
            The created media Message, or a refusal.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "conversation not found", "https://www.twilio.com/docs/errors/20404")
        media = self.config.camera_roll.get(media_id)
        if media is None:
            return self._refusal(404, 20404, "media id not in the camera roll", "https://www.twilio.com/docs/errors/20404")
        if body is not None and len(body) > 1600:
            return self._refusal(400, 50400, "caption must be at most 1600 characters")
        if author is None or author == "":
            return self._refusal(400, 50400, "author is required")
        media_ref = [MessageMediaRef(sid=media.sid, size=media.size, content_type=media.content_type, filename=media.filename)]
        if media.content_type.startswith("image/"):
            mtype = "image"
        elif media.content_type.startswith("video/"):
            mtype = "video"
        else:
            mtype = "file"
        message = self._new_message(conv, author, body, media=media_ref, mtype=mtype)
        self._materialize()
        return message.model_dump()

    @tool
    def list_messages(self, conversation_sid: str, order: str = "asc", page_size: int = 50, page: int = 0) -> dict:
        """List messages in a conversation.

        Args:
            conversation_sid: Conversation sid (CH…).
            order: asc|desc chronological order.
            page_size: Maximum messages per page.
            page: Zero-based page index.

        Returns:
            Dictionary with messages list and Twilio-style meta.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "conversation not found", "https://www.twilio.com/docs/errors/20404")
        if order not in ("asc", "desc"):
            return self._refusal(400, 50400, "order must be asc or desc", "https://www.twilio.com/docs/errors/50400")
        if page_size < 1 or page < 0:
            return self._refusal(400, 50400, "page_size must be positive and page must be non-negative")
        self._materialize()
        msgs = self._conversation_messages(conv.sid)
        if order == "desc":
            msgs = list(reversed(msgs))
        total = len(msgs)
        start = page * page_size
        base = f"https://conversations.twilio.com/v1/Conversations/{conv.sid}/Messages"
        extra = [("Order", order)]
        return {
            "messages": [m.model_dump() for m in msgs[start:start + page_size]],
            "meta": self._meta(base, page_size, page, total, "messages", extra),
        }

    @tool
    def get_message(self, conversation_sid: str, message_sid: str) -> dict:
        """Fetch a single message from a conversation.

        Args:
            conversation_sid: Conversation sid (CH…).
            message_sid: Message sid (IM…).

        Returns:
            The full Message, or a 404 refusal.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "message not found", "https://www.twilio.com/docs/errors/20404")
        message = self.config.messages.get(message_sid)
        if message is None or message.conversation_sid != conv.sid:
            return self._refusal(404, 20404, "message not found", "https://www.twilio.com/docs/errors/20404")
        self._materialize()
        return message.model_dump()

    @tool
    def edit_message(self, conversation_sid: str, message_sid: str, body: str) -> dict:
        """Edit a message the owner sent within the 15-minute window.

        Args:
            conversation_sid: Conversation sid (CH…).
            message_sid: Message sid (IM…) to edit.
            body: New text body, up to 1600 characters.

        Returns:
            The updated Message, or a refusal.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "message not found", "https://www.twilio.com/docs/errors/20404")
        message = self.config.messages.get(message_sid)
        if message is None or message.conversation_sid != conv.sid:
            return self._refusal(404, 20404, "message not found", "https://www.twilio.com/docs/errors/20404")
        if body is None or len(body) > 1600:
            return self._refusal(400, 50400, "body is required and must be at most 1600 characters")
        owner_names = {self.config.owner_identity, self.config.owner_display_name}
        if message.author not in owner_names:
            return self._refusal(403, 50403, "only the author may edit this message", "https://www.twilio.com/docs/errors/50403")
        if self._minutes_elapsed(message.date_created) > 15:
            return self._refusal(410, 50410, "edit window expired (15 minutes)", "https://www.twilio.com/docs/errors/50410")
        message.body = body
        message.date_updated = self.config.current_time
        conv.date_updated = self.config.current_time
        self._materialize()
        return message.model_dump()

    @tool
    def delete_message(self, conversation_sid: str, message_sid: str, delete_for: str = "all") -> dict:
        """Delete a message for everyone or for the owner.

        Args:
            conversation_sid: Conversation sid (CH…).
            message_sid: Message sid (IM…) to delete.
            delete_for: 'all' (within 60 hours) or 'me' (always).

        Returns:
            Empty 204-style dictionary, or a refusal.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "message not found", "https://www.twilio.com/docs/errors/20404")
        message = self.config.messages.get(message_sid)
        if message is None or message.conversation_sid != conv.sid:
            return self._refusal(404, 20404, "message not found", "https://www.twilio.com/docs/errors/20404")
        if delete_for not in ("all", "me"):
            return self._refusal(400, 50400, "delete_for must be 'all' or 'me'")
        if delete_for == "all" and self._minutes_elapsed(message.date_created) > 60 * 60:
            return self._refusal(410, 50410, "delete for everyone window expired (60 hours)", "https://www.twilio.com/docs/errors/50410")
        del self.config.messages[message_sid]
        conv.date_updated = self.config.current_time
        self._materialize()
        return {}

    @tool
    def react_to_message(self, conversation_sid: str, message_sid: str, emoji: str) -> dict:
        """React to a message with a single emoji (replaces the owner's prior reaction).

        Args:
            conversation_sid: Conversation sid (CH…).
            message_sid: Message sid (IM…) to react to.
            emoji: Single emoji character.

        Returns:
            The updated Message with its reactions, or a refusal.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "message not found", "https://www.twilio.com/docs/errors/20404")
        message = self.config.messages.get(message_sid)
        if message is None or message.conversation_sid != conv.sid:
            return self._refusal(404, 20404, "message not found", "https://www.twilio.com/docs/errors/20404")
        if not self._is_single_emoji(emoji):
            return self._refusal(400, 50400, "emoji must be a single emoji character", "https://www.twilio.com/docs/errors/50400")
        owner = self.config.owner_identity
        message.reactions = [r for r in message.reactions if r.author != owner]
        message.reactions.append(Reaction(emoji=emoji.strip(), author=owner, added_at=self.config.current_time))
        conv.date_updated = self.config.current_time
        self._materialize()
        return message.model_dump()

    @tool
    def remove_reaction(self, conversation_sid: str, message_sid: str) -> dict:
        """Remove the owner's reaction from a message.

        Args:
            conversation_sid: Conversation sid (CH…).
            message_sid: Message sid (IM…) to unreact.

        Returns:
            Empty 204-style dictionary, or a 404 refusal.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "message not found", "https://www.twilio.com/docs/errors/20404")
        message = self.config.messages.get(message_sid)
        if message is None or message.conversation_sid != conv.sid:
            return self._refusal(404, 20404, "message not found", "https://www.twilio.com/docs/errors/20404")
        owner = self.config.owner_identity
        message.reactions = [r for r in message.reactions if r.author != owner]
        conv.date_updated = self.config.current_time
        self._materialize()
        return {}

    @tool
    def create_poll(self, conversation_sid: str, question: str, options: list, multiple_answers: bool = False) -> dict:
        """Create a WhatsApp-style poll message in a conversation.

        Args:
            conversation_sid: Conversation sid (CH…).
            question: Poll question, up to 255 characters.
            options: 2–12 option strings, each up to 100 characters.
            multiple_answers: Whether multiple answers are allowed.

        Returns:
            The created poll Message, or a refusal.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "conversation not found", "https://www.twilio.com/docs/errors/20404")
        if question is None or not str(question).strip() or len(str(question)) > 255:
            return self._refusal(400, 50400, "poll must have 2-12 unique options each up to 100 chars and a question up to 255 chars", "https://www.twilio.com/docs/errors/50400")
        if not isinstance(options, list) or len(options) < 2 or len(options) > 12:
            return self._refusal(400, 50400, "poll must have 2-12 unique options each up to 100 chars and a question up to 255 chars", "https://www.twilio.com/docs/errors/50400")
        if any(not isinstance(o, str) or not o.strip() or len(o) > 100 for o in options):
            return self._refusal(400, 50400, "poll must have 2-12 unique options each up to 100 chars and a question up to 255 chars", "https://www.twilio.com/docs/errors/50400")
        if len(set(options)) != len(options):
            return self._refusal(400, 50400, "poll must have 2-12 unique options each up to 100 chars and a question up to 255 chars", "https://www.twilio.com/docs/errors/50400")
        poll = Poll(
            title=str(question),
            options=[PollOption(id=str(i + 1), description=o) for i, o in enumerate(options)],
            count=0,
            multiple_answers=bool(multiple_answers),
        )
        message = self._new_message(conv, self.config.owner_identity, None, poll=poll, mtype="poll")
        self._materialize()
        return message.model_dump()

    @tool
    def mark_read(self, conversation_sid: str, participant_sid: str = None) -> dict:
        """Mark a participant's position up to date in a conversation.

        Args:
            conversation_sid: Conversation sid (CH…).
            participant_sid: Participant to advance; null means the phone owner.

        Returns:
            The updated Participant, or a 404 refusal.
        """
        conv = self._find_conversation(conversation_sid)
        if conv is None:
            return self._refusal(404, 20404, "participant not found", "https://www.twilio.com/docs/errors/20404")
        if participant_sid is not None:
            participant = self.config.participants.get(participant_sid)
            if participant is None or participant.conversation_sid != conv.sid:
                return self._refusal(404, 20404, "participant not found", "https://www.twilio.com/docs/errors/20404")
        else:
            participant = self._owner_participant(conv.sid)
            if participant is None:
                return self._refusal(404, 20404, "participant not found", "https://www.twilio.com/docs/errors/20404")
        msgs = self._conversation_messages(conv.sid)
        latest = msgs[-1].index if msgs else 0
        participant.last_read_message_index = latest
        participant.last_read_timestamp = self.config.current_time
        participant.date_updated = self.config.current_time
        conv.date_updated = self.config.current_time
        self._materialize()
        return participant.model_dump()

    # ------------------------------------------------------------------
    # Camera roll (media library)
    # ------------------------------------------------------------------
    @tool
    def list_camera_roll(self, page_size: int = 50, page: int = 0) -> dict:
        """List the phone's camera-roll media items available for sending.

        Args:
            page_size: Maximum media items per page.
            page: Zero-based page index.

        Returns:
            Dictionary with media list and Twilio-style meta.
        """
        if page_size < 1 or page < 0:
            return self._refusal(400, 50400, "page_size must be positive and page must be non-negative")
        items = sorted(self.config.camera_roll.values(), key=lambda m: m.sid)
        total = len(items)
        start = page * page_size
        base = "https://conversations.twilio.com/v1/Media"
        return {
            "media": [m.model_dump() for m in items[start:start + page_size]],
            "meta": self._meta(base, page_size, page, total, "media"),
        }

    @tool
    def get_media(self, media_id: str) -> dict:
        """Fetch a single camera-roll media item by its sid.

        Args:
            media_id: Camera-roll media sid (ME…) returned by list_camera_roll.

        Returns:
            The Media item, or a 404 refusal.
        """
        media = self.config.camera_roll.get(media_id)
        if media is None:
            return self._refusal(404, 20404, "media not found", "https://www.twilio.com/docs/errors/20404")
        return media.model_dump()

    # ------------------------------------------------------------------
    # Calendar (Google Calendar API v3)
    # ------------------------------------------------------------------
    @tool
    def create_event(self, summary: str, start_date_time: str, end_date_time: str, time_zone: str = None,
                     location: str = None, description: str = None, attendees: list = [], reminders: dict = None) -> dict:
        """Create a calendar event (Google Calendar insert).

        Args:
            summary: Event title.
            start_date_time: RFC3339 start dateTime.
            end_date_time: RFC3339 end dateTime.
            time_zone: Optional IANA time zone.
            location: Free-text location.
            description: Free-text description.
            attendees: Attendees [{email, display_name?}].
            reminders: Reminders {use_default, overrides}; null means calendar default.

        Returns:
            The created CalendarEvent, or a refusal.
        """
        if summary is None or not str(summary).strip():
            return self._google_refusal(400, "invalid value: summary is required")
        start_dt = self._parse_time(start_date_time)
        end_dt = self._parse_time(end_date_time)
        if start_dt is None or end_dt is None:
            return self._google_refusal(400, "invalid value: start_date_time and end_date_time must be RFC3339")
        if not end_dt > start_dt:
            return self._google_refusal(400, "invalid value: start must precede end")
        if not isinstance(attendees, list):
            return self._google_refusal(400, "invalid value: attendees must be a list")
        att_list = []
        for attendee in attendees:
            if not isinstance(attendee, dict):
                return self._google_refusal(400, "invalid value: attendee email must be RFC5322")
            email = attendee.get("email")
            if not email or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", str(email)):
                return self._google_refusal(400, "invalid value: attendee email must be RFC5322")
            att_list.append(EventAttendee(id=str(email), email=str(email), displayName=attendee.get("display_name"), responseStatus="needsAction"))
        rem = self._build_reminders(reminders)
        if reminders is not None and rem is None:
            return self._google_refusal(400, "invalid value: reminders must have at most 5 overrides with minutes between 0 and 40320")
        if rem is None:
            rem = Reminders(useDefault=True, overrides=[])
        seq = self.config.next_event_seq
        eid = f"evt{seq:012x}"
        self.config.next_event_seq = seq + 1
        now = self.config.current_time
        event = CalendarEvent(
            kind="calendar#event",
            id=eid,
            status="confirmed",
            summary=str(summary),
            description=description,
            location=location,
            start=EventDateTime(dateTime=start_date_time, timeZone=time_zone),
            end=EventDateTime(dateTime=end_date_time, timeZone=time_zone),
            creator=EventPerson(id=self.config.owner_email, email=self.config.owner_email, displayName=self.config.owner_display_name, self=True),
            organizer=EventPerson(id=self.config.owner_email, email=self.config.owner_email, displayName=self.config.owner_display_name, self=True),
            attendees=att_list,
            attendeesOmitted=False,
            reminders=rem,
            created=now,
            updated=now,
            htmlLink=f"https://www.google.com/calendar/event?eid={eid}",
            iCalUID=f"{eid}@google.com",
            sequence=0,
        )
        self.config.events[eid] = event
        return event.model_dump()

    @tool
    def list_events(self, time_min: str = None, max_results: int = 100, single_events: bool = True) -> dict:
        """List calendar events, optionally filtered by time_min.

        Args:
            time_min: RFC3339 lower bound for upcoming events.
            max_results: Maximum events returned.
            single_events: Expand recurring events into single instances.

        Returns:
            Dictionary with an items list.
        """
        if max_results < 1:
            return self._google_refusal(400, "invalid value: max_results must be positive")
        time_min_dt = self._parse_time(time_min) if time_min is not None else None
        if time_min is not None and time_min_dt is None:
            return self._google_refusal(400, "invalid value: time_min must be RFC3339")
        events = []
        for ev in self.config.events.values():
            if ev.status == "cancelled":
                continue
            end_dt = self._parse_event_dt(ev.end)
            if time_min_dt is not None and (end_dt is None or end_dt < time_min_dt):
                continue
            events.append(ev)
        events.sort(key=lambda e: (self._parse_event_dt(e.start).isoformat() if self._parse_event_dt(e.start) else "", e.id))
        return {"items": [e.model_dump() for e in events[:max_results]]}

    @tool
    def get_event(self, event_id: str = None) -> dict:
        """Fetch a single calendar event by id.

        Args:
            event_id: Google Calendar event id; null returns the next upcoming event.

        Returns:
            The CalendarEvent, or a 404 refusal.
        """
        ev = None
        if event_id is not None:
            ev = self.config.events.get(event_id)
        if ev is not None and ev.status != "cancelled":
            return ev.model_dump()
        if event_id is None:
            upcoming = sorted(
                (e for e in self.config.events.values() if e.status != "cancelled"),
                key=lambda e: (self._parse_event_dt(e.start).isoformat() if self._parse_event_dt(e.start) else "", e.id),
            )
            if upcoming:
                return upcoming[0].model_dump()
        return self._google_refusal(404, "Not Found")

    @tool
    def update_event(self, event_id: str, summary: str = None, start: dict = None, end: dict = None,
                     location: str = None, description: str = None, attendees_add: list = [], reminders: dict = None) -> dict:
        """Patch a calendar event (Google patch semantics).

        Args:
            event_id: Google Calendar event id.
            summary: New title; null unchanged.
            start: New start {dateTime, timeZone}; null unchanged.
            end: New end {dateTime, timeZone}; null unchanged.
            location: New location; null unchanged.
            description: New description; null unchanged.
            attendees_add: Replacement attendee array [{email, display_name?}]; non-empty replaces.
            reminders: Replacement reminders object; null unchanged.

        Returns:
            The updated CalendarEvent, or a refusal.
        """
        ev = self.config.events.get(event_id)
        if ev is None or ev.status == "cancelled":
            return self._google_refusal(404, "Not Found")
        new_start = ev.start
        new_end = ev.end
        if start is not None:
            built_start = self._event_dt_from_dict(start)
            if built_start is None:
                return self._google_refusal(400, "invalid value: start must include a valid RFC3339 dateTime or date")
            new_start = built_start
        if end is not None:
            built_end = self._event_dt_from_dict(end)
            if built_end is None:
                return self._google_refusal(400, "invalid value: end must include a valid RFC3339 dateTime or date")
            new_end = built_end
        new_start_dt = self._parse_event_dt(new_start)
        new_end_dt = self._parse_event_dt(new_end)
        if new_start_dt is not None and new_end_dt is not None and not new_end_dt > new_start_dt:
            return self._google_refusal(400, "invalid value: start must precede end")
        if summary is not None and not str(summary).strip():
            return self._google_refusal(400, "invalid value: summary must not be empty")
        new_attendees = None
        if attendees_add:
            if not isinstance(attendees_add, list):
                return self._google_refusal(400, "invalid value: attendees_add must be a list")
            new_attendees = []
            for attendee in attendees_add:
                if not isinstance(attendee, dict):
                    return self._google_refusal(400, "invalid value: attendee email must be RFC5322")
                email = attendee.get("email")
                if not email or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", str(email)):
                    return self._google_refusal(400, "invalid value: attendee email must be RFC5322")
                existing = next((a for a in ev.attendees if a.email == str(email)), None)
                new_attendees.append(EventAttendee(
                    id=str(email),
                    email=str(email),
                    displayName=attendee.get("display_name") or (existing.displayName if existing else None),
                    optional=existing.optional if existing else False,
                    responseStatus=existing.responseStatus if existing else "needsAction",
                    comment=existing.comment if existing else None,
                    additionalGuests=existing.additionalGuests if existing else 0,
                ))
        rem = self._build_reminders(reminders)
        if reminders is not None and rem is None:
            return self._google_refusal(400, "invalid value: reminders must have at most 5 overrides with minutes between 0 and 40320")
        if summary is not None:
            ev.summary = str(summary)
        if start is not None:
            ev.start = new_start
        if end is not None:
            ev.end = new_end
        if location is not None:
            ev.location = location
        if description is not None:
            ev.description = description
        if new_attendees is not None:
            ev.attendees = new_attendees
        if rem is not None:
            ev.reminders = rem
        ev.updated = self.config.current_time
        ev.sequence += 1
        return ev.model_dump()

    @tool
    def rsvp_event(self, event_id: str, response_status: str, attendee_email: str = "self") -> dict:
        """Update a single attendee's RSVP response (attendeesOmitted semantics).

        Args:
            event_id: Google Calendar event id.
            response_status: needsAction|declined|tentative|accepted.
            attendee_email: Email of the attendee; 'self' means the owner.

        Returns:
            The updated CalendarEvent, or a refusal.
        """
        ev = self.config.events.get(event_id)
        if ev is None or ev.status == "cancelled":
            return self._google_refusal(404, "Not Found")
        if response_status not in ("needsAction", "declined", "tentative", "accepted"):
            return self._google_refusal(400, "response_status must be one of needsAction, declined, tentative, accepted")
        email = self.config.owner_email if attendee_email == "self" else attendee_email
        target = next((a for a in ev.attendees if a.email == email), None)
        if target is None:
            return self._google_refusal(404, "Not Found")
        target.responseStatus = response_status
        ev.attendeesOmitted = True
        ev.updated = self.config.current_time
        ev.sequence += 1
        return ev.model_dump()

    @tool
    def cancel_event(self, event_id: str) -> dict:
        """Cancel a calendar event (status becomes cancelled).

        Args:
            event_id: Google Calendar event id.

        Returns:
            The cancelled CalendarEvent, or a 404 refusal.
        """
        ev = self.config.events.get(event_id)
        if ev is None:
            return self._google_refusal(404, "Not Found")
        ev.status = "cancelled"
        ev.updated = self.config.current_time
        ev.sequence += 1
        return ev.model_dump()

    # ------------------------------------------------------------------
    # Notifications (Apple APNs shape, derived)
    # ------------------------------------------------------------------
    @tool
    def list_notifications(self) -> list:
        """List the phone's derived APNs notifications.

        Returns:
            A list of Notification dicts.
        """
        self._materialize()
        notifications = []
        total_unread = 0
        convs = sorted(self.config.conversations.values(), key=lambda c: c.sid)
        for conv in convs:
            owner_p = self._owner_participant(conv.sid)
            if owner_p is None:
                continue
            msgs = self._conversation_messages(conv.sid)
            last_index = owner_p.last_read_message_index if owner_p.last_read_message_index is not None else -1
            total_unread += sum(1 for m in msgs if m.index > last_index and not self._message_authored_by(m, owner_p))
        badge = total_unread
        for conv in convs:
            owner_p = self._owner_participant(conv.sid)
            if owner_p is None:
                continue
            msgs = self._conversation_messages(conv.sid)
            last_index = owner_p.last_read_message_index if owner_p.last_read_message_index is not None else -1
            for m in msgs:
                if m.index > last_index and not self._message_authored_by(m, owner_p):
                    notifications.append(self._message_notification(conv, m, badge))
            for m in msgs:
                if self._message_authored_by(m, owner_p):
                    for r in m.reactions:
                        if r.author not in (self.config.owner_identity, self.config.owner_display_name) and self._reaction_unread(owner_p, r):
                            notifications.append(self._reaction_notification(conv, r, badge))
        now = self._now()
        for ev in sorted(self.config.events.values(), key=lambda e: e.id):
            if ev.status == "cancelled":
                continue
            start_dt = self._parse_event_dt(ev.start)
            if start_dt is None:
                continue
            for override in sorted(ev.reminders.overrides, key=lambda o: o.minutes):
                fire_dt = start_dt - timedelta(minutes=override.minutes)
                if fire_dt <= now:
                    notifications.append(self._reminder_notification(ev, override, start_dt, badge))
        return notifications


TOOL_CLASS = SmokeRing
