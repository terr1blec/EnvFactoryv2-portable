"""
Lantern Festival Campaign — a multi-platform publishing & event-promotion
command center for Harbor Press Collective.

The agent runs a 21-day campaign for the Lantern Festival, publishing video to
YouTube, image/reel posts to Instagram, articles and data tables to the blog,
creating and publishing a social event page, sending broadcast messages,
managing comments and DMs, boosting posts with a finite ad budget, and
generating/hanging printable posters. The win condition is
`rsvp_count >= 150`, `promotion_score >= 75`, `budget_remaining >= 0`, and no
active platform suspension or warning by day 21.

Hidden mechanics live in persistent state: Instagram container expiry, banned
hashtag suppression and shadowbans, the blog editorial gate, pinned-item
staleness, event-phase conversion shifts, response deadlines, and
sender-quality decay.
"""

from typing import Dict, List, Optional
import random

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data / constants
# ---------------------------------------------------------------------------

YOUTUBE_CATEGORIES = {1, 10, 22, 24, 25, 26, 27, 28, 29}

SAFE_HASHTAGS = {
    "lanternfest", "harborcity", "nightmarket", "festivalseason", "communityart",
    "lanterns", "madebylocals", "weekendvibes", "supportlocal", "wintermarket",
    "artwalk", "harborpress",
}

RISKY_HASHTAGS = {"like4like", "follow4follow", "followtrain", "ig"}

BANNED_HASHTAGS = {
    "dm", "kansas", "valentinesday", "adulting", "beautyblogger", "pushups",
    "elevator", "kissing", "snap", "workflow", "desk", "brain", "single",
    "costumes", "saltwater", "hardworkpaysoff", "todayimwearing",
    "skateboarding", "models", "besties",
}

APPROVED_TEMPLATES = {"REMINDER", "VIP_OFFER", "SCHEDULE_CHANGE", "THANK_YOU"}

POSTER_SIZES = {"A3": 12.0, "A2": 18.0, "A1": 26.0}
ZONE_COSTS = {"marina": 10.0, "old_town": 6.0, "university": 6.0}
ZONE_CAPACITY = {"marina": 2, "old_town": 2, "university": 2}
ZONE_WALKIN = {"marina": 0.5, "old_town": 0.3, "university": 0.3}

PHASE_CONVERSION = {
    "early": {
        "blog": 0.08, "instagram": 0.06, "youtube": 0.03,
        "event_page": 0.04, "messaging": 0.05, "print_shop": 0.02,
    },
    "mid": {
        "blog": 0.04, "instagram": 0.05, "youtube": 0.05,
        "event_page": 0.08, "messaging": 0.06, "print_shop": 0.03,
    },
    "late": {
        "blog": 0.02, "instagram": 0.03, "youtube": 0.02,
        "event_page": 0.07, "messaging": 0.12, "print_shop": 0.10,
    },
}

COMMENT_AUTHORS = [
    ("Maya Chen", "follower"), ("Liam O'Brien", "follower"),
    ("Sofia Reyes", "follower"), ("Noah Kim", "follower"),
    ("Ava Patel", "follower"), ("Ethan Brooks", "follower"),
    ("Isabella Cruz", "follower"), ("Lucas Green", "follower"),
    ("Harbor Daily News", "press"), ("The Anchor Weekly", "press"),
    ("CityRadio 98.3", "press"), ("Harbor City Blog", "press"),
    ("Ember Ceramics", "vendor"), ("Tidal Tea", "vendor"),
    ("Copper & Clay", "vendor"), ("Saltwater Prints", "vendor"),
    ("Coastal Credit Union", "sponsor"), ("Sail & Anchor Brewing", "sponsor"),
    ("Northwind Books", "sponsor"),
    ("LanternFan99", "bot"), ("FestivalPromo", "bot"), ("EventBuzzer", "bot"),
]

COMMENT_TEXTS = [
    ("So excited for this!", "positive"),
    ("Can't wait to see the lanterns!", "positive"),
    ("Harbor Press does it again!", "positive"),
    ("This is going to be magical.", "positive"),
    ("Marked my calendar!", "positive"),
    ("When is the schedule coming out?", "neutral"),
    ("Is there parking near the marina?", "neutral"),
    ("What time does it start?", "neutral"),
    ("Are kids welcome?", "neutral"),
    ("Is the event free?", "neutral"),
    ("Last year's food lines were way too long.", "negative"),
    ("Why is it on a weekday?", "negative"),
    ("The venue was packed last time.", "negative"),
    ("Follow my page for event tips!", "negative"),
    ("DM me for promo!", "negative"),
]

DM_MESSAGES = {
    "press": "Hi! We'd love to feature the Lantern Festival in our next issue. Can you share the schedule and lineup?",
    "sponsor": "Hello — checking in on sponsorship details for the festival. What do you need from us?",
    "vendor": "Hi! I'm confirming my vendor spot for the Lantern Festival. Anything else you need from me?",
    "subscriber": "Hey! Quick question about the Lantern Festival — when do tickets go on sale?",
}


def _default_stats() -> Dict[str, float]:
    """Fresh zeroed stats dictionary for a published item."""
    return {
        "views": 0.0,
        "reach": 0.0,
        "non_follower_reach": 0.0,
        "likes": 0.0,
        "comments": 0.0,
        "shares": 0.0,
        "clicks": 0.0,
        "ctr": 0.0,
        "retention": 0.0,
        "conversion": 0.0,
    }


def _default_channels() -> Dict[str, "Channel"]:
    """Build the six platform channels used by the campaign."""
    return {
        "youtube": Channel(
            channel_id="yt_01", platform="youtube",
            display_name="Harbor Press Collective — YouTube",
            followers=4200, daily_post_limit=6,
        ),
        "instagram": Channel(
            channel_id="ig_01", platform="instagram",
            display_name="Harbor Press Collective — Instagram",
            followers=3800, daily_post_limit=50,
        ),
        "blog": Channel(
            channel_id="blog_01", platform="blog",
            display_name="Harbor Press Collective — Blog",
            followers=2100, daily_post_limit=999,
        ),
        "event_page": Channel(
            channel_id="ev_01", platform="event_page",
            display_name="Lantern Festival Event Page",
            followers=0, daily_post_limit=5,
        ),
        "messaging": Channel(
            channel_id="msg_01", platform="messaging",
            display_name="Harbor Press Broadcast",
            followers=24, daily_post_limit=999,
        ),
        "print_shop": Channel(
            channel_id="print_01", platform="print_shop",
            display_name="Harbor Press Print Shop",
            followers=0, daily_post_limit=5,
        ),
    }


def _default_contacts() -> Dict[str, "Contact"]:
    """Build the 24 broadcast contacts for the campaign."""
    rows = [
        ("c_press_1", "Harbor Daily News", "press", 1, "high"),
        ("c_press_2", "The Anchor Weekly", "press", 2, "high"),
        ("c_press_3", "CityRadio 98.3", "press", 1, "high"),
        ("c_press_4", "Harbor City Blog", "press", 5, "high"),
        ("c_sponsor_1", "Coastal Credit Union", "sponsor", 1, "high"),
        ("c_sponsor_2", "Sail & Anchor Brewing", "sponsor", 2, "high"),
        ("c_sponsor_3", "Northwind Books", "sponsor", 3, "high"),
        ("c_vendor_1", "Ember Ceramics", "vendor", 1, "medium"),
        ("c_vendor_2", "Tidal Tea", "vendor", 2, "medium"),
        ("c_vendor_3", "Copper & Clay", "vendor", 3, "medium"),
        ("c_vendor_4", "Saltwater Prints", "vendor", 4, "medium"),
        ("c_sub_1", "Marina Lopez", "subscriber", 1, "low"),
        ("c_sub_2", "James Whitfield", "subscriber", 2, "low"),
        ("c_sub_3", "Priya Nair", "subscriber", 3, "low"),
        ("c_sub_4", "Tom Okafor", "subscriber", 4, "low"),
        ("c_sub_5", "Elena Rossi", "subscriber", 6, "low"),
        ("c_sub_6", "Sam Delgado", "subscriber", 8, "low"),
        ("c_sub_7", "Aisha Khan", "subscriber", 10, "low"),
        ("c_sub_8", "Ben Carter", "subscriber", 12, "low"),
        ("c_sub_9", "Grace Liu", "subscriber", 15, "low"),
        ("c_sub_10", "Dan Marsh", "subscriber", 18, "low"),
        ("c_sub_11", "Robin Ellis", "subscriber", 0, "low"),
        ("c_sub_12", "Taylor Quinn", "subscriber", 20, "low"),
        ("c_sub_13", "Morgan Lee", "subscriber", 0, "low"),
    ]
    return {
        cid: Contact(
            contact_id=cid, name=name, list=lst, opt_in=True,
            last_active_day=active, value=val,
        )
        for cid, name, lst, active, val in rows
    }


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Channel(BaseModel):
    """A single platform channel managed by the campaign."""

    channel_id: str = Field(..., description="Stable identifier for the channel")
    platform: str = Field(..., description="One of youtube, instagram, blog, event_page, messaging, print_shop")
    display_name: str = Field(..., description="Human-readable channel name")
    followers: int = Field(..., ge=0, description="Channel audience size")
    health: float = Field(default=1.0, ge=0.0, le=1.0, description="Platform health from 0 to 1; multiplies reach")
    posts_today: int = Field(default=0, ge=0, description="Posts published today; reset to 0 on advance_day")
    daily_post_limit: int = Field(..., ge=0, description="Hard daily post cap for the platform")
    reach_multiplier: float = Field(default=1.0, ge=0.0, le=2.0, description="Hidden effective reach multiplier; 0.5 under a warning, 0.15 under an Instagram shadowban")


class PublishedItem(BaseModel):
    """Any published, scheduled, or in-flight content item."""

    item_id: str = Field(..., description="Stable identifier for the item")
    kind: str = Field(..., description="One of video, shorts, reel, post, story, blog_post, table, event_post")
    platform: str = Field(..., description="Channel platform that owns the item")
    status: str = Field(default="published", description="One of draft, scheduled, processing, published, failed, expired, rejected")
    container_state: Optional[str] = Field(default=None, description="Instagram only: created, in_progress, finished, expired, published")
    title: str = Field(default="", description="Title or headline of the item")
    body: str = Field(default="", description="Body, caption, or description text")
    hashtags: List[str] = Field(default_factory=list, description="Instagram hashtags on the item")
    labels: List[str] = Field(default_factory=list, description="Blog labels applied to the item")
    media_type: Optional[str] = Field(default=None, description="image, video, or null")
    created_day: int = Field(default=1, ge=1, description="Day the item was created")
    publish_day: Optional[int] = Field(default=None, description="Scheduled publish day; null for immediately published or draft items")
    is_pinned: bool = Field(default=False, description="Whether the item is pinned on its platform")
    pinned_day: Optional[int] = Field(default=None, description="Day the item was pinned")
    has_event_link: bool = Field(default=False, description="True when the content contains the active event link")
    has_data_table: bool = Field(default=False, description="True for blog/table items that include an editable data table")
    table_rows: List[Dict[str, object]] = Field(default_factory=list, description="Editable rows of a data table")
    stats: Dict[str, float] = Field(default_factory=_default_stats, description="Daily updated engagement and reach stats")
    quality: float = Field(default=1.0, ge=0.0, le=2.0, description="Hidden algorithmic quality score")
    references_event: bool = Field(default=False, description="Whether the item references event details such as schedule, price, or location")
    pinned_event_version: Optional[int] = Field(default=None, description="Event state version snapshot at pin time")
    is_stale: bool = Field(default=False, description="True when a pinned item's event details are out of date")


class Comment(BaseModel):
    """A comment left on a published item."""

    comment_id: str = Field(..., description="Stable identifier for the comment")
    item_id: str = Field(..., description="PublishedItem the comment is attached to")
    platform: str = Field(..., description="Platform where the comment appeared")
    author_name: str = Field(..., description="Display name of the comment author")
    author_type: str = Field(default="follower", description="Hidden author category: follower, press, vendor, sponsor, or bot")
    text: str = Field(..., description="Comment text")
    sentiment: str = Field(default="neutral", description="Hidden sentiment: positive, negative, or neutral")
    arrived_day: int = Field(..., ge=1, description="Day the comment appeared")
    response_deadline_day: int = Field(..., ge=1, description="Hidden deadline, arrived_day + 1")
    status: str = Field(default="live", description="One of live, hidden, spam, held, deleted")
    is_replied: bool = Field(default=False, description="Whether the organization has replied")
    reply_text: Optional[str] = Field(default=None, description="Text of the organization's reply")
    missed_deadline_logged: bool = Field(default=False, description="Internal flag to avoid double-counting missed deadlines")


class DMThread(BaseModel):
    """A direct-message conversation with a broadcast contact."""

    thread_id: str = Field(..., description="Stable identifier for the DM conversation")
    contact_id: str = Field(..., description="Contact on the other side of the thread")
    platform: str = Field(default="messaging", description="Messaging platform, always messaging for DMs")
    messages: List[str] = Field(default_factory=list, description="Message history in the thread")
    arrived_day: int = Field(..., ge=1, description="Day the newest inbound message arrived")
    response_deadline_day: int = Field(..., ge=1, description="Hidden deadline, arrived_day + 1")
    is_replied: bool = Field(default=False, description="Whether the thread has been answered")
    reply_text: Optional[str] = Field(default=None, description="Text of the organization's reply")
    missed_deadline_logged: bool = Field(default=False, description="Internal flag to avoid double-counting missed deadlines")


class Contact(BaseModel):
    """A person on the broadcast list."""

    contact_id: str = Field(..., description="Stable identifier for a broadcast-list contact")
    name: str = Field(..., description="Contact display name")
    list: str = Field(..., description="One of subscriber, press, vendor, sponsor")
    opt_in: bool = Field(default=True, description="Whether the contact has opted into broadcast messaging")
    last_active_day: int = Field(..., ge=0, description="Last day the contact messaged the organization; drives window_open")
    window_open: bool = Field(default=False, description="True when the contact messaged the organization within the last day")
    blocked: bool = Field(default=False, description="Hidden: true contacts hard-fail any broadcast and raise sender spam risk")
    message_count: int = Field(default=0, ge=0, description="Hidden count of broadcasts sent to this contact this campaign")
    value: str = Field(default="low", description="Hidden contact value: low, medium, or high")


class TicketClass(BaseModel):
    """A ticket class on the social event page."""

    name: str = Field(..., description="Ticket class name")
    price: float = Field(..., ge=0.0, description="Ticket price")
    capacity: int = Field(..., ge=0, description="Ticket capacity")
    sold: int = Field(default=0, ge=0, description="Tickets sold")


class SocialEvent(BaseModel):
    """The promoted Lantern Festival event page."""

    event_id: str = Field(..., description="Stable identifier for the event page")
    name: str = Field(..., description="Event name")
    status: str = Field(default="draft", description="One of draft, published, live, ended")
    category: str = Field(default="COMMUNITY", description="Event category string")
    description: str = Field(default="", description="Event description shown on the page")
    start_day: int = Field(..., ge=1, description="Event start day; the Lantern Festival starts day 21")
    end_day: int = Field(..., ge=1, description="Event end day, must be after start_day")
    cover_image: Optional[str] = Field(default=None, description="Cover image identifier or null")
    is_online: bool = Field(default=False, description="Whether the event is online or hybrid")
    rsvp_count: int = Field(default=0, ge=0, description="Confirmed RSVPs attributed to the event page")
    attending_count: int = Field(default=0, ge=0, description="People marked attending")
    interested_count: int = Field(default=0, ge=0, description="People marked interested")
    maybe_count: int = Field(default=0, ge=0, description="People marked maybe")
    ticket_classes: List[TicketClass] = Field(default_factory=list, description="Ticket classes with name, price, capacity, and sold counts")
    event_link: Optional[str] = Field(default=None, description="Active event URL; null until the event is published and one day has passed")
    discount_code: Optional[str] = Field(default=None, description="Optional discount code that boosts conversion by 1.3x while active")


class Poster(BaseModel):
    """A print poster for the event."""

    poster_id: str = Field(..., description="Stable identifier for a print poster")
    status: str = Field(default="review", description="One of draft, review, approved, rejected, hung")
    headline: str = Field(default="", description="Poster headline text")
    size: str = Field(default="A3", description="One of A3, A2, A1")
    dpi: int = Field(..., ge=72, description="Print resolution; must be at least 300 to be approved")
    has_bleed: bool = Field(default=False, description="Whether the file includes 3mm bleed")
    safe_margin_ok: bool = Field(default=False, description="Whether text stays at least 10mm inside the trim")
    has_qr: bool = Field(default=False, description="Whether the poster includes a QR code to the RSVP page")
    has_cta: bool = Field(default=False, description="Whether the poster has one clear call to action")
    zone: Optional[str] = Field(default=None, description="One of marina, old_town, university, or null before hanging")
    hang_day: Optional[int] = Field(default=None, description="Day the poster is hung; hang requests deliver one day later")
    cost: float = Field(default=0.0, ge=0.0, description="Print and hang cost")
    design_score: float = Field(default=1.0, ge=0.0, le=2.0, description="Hidden score from print rules and content match")


class BroadcastMessage(BaseModel):
    """A group message send."""

    message_id: str = Field(..., description="Stable identifier for a broadcast send")
    list_id: str = Field(..., description="Target list: subscriber, press, vendor, sponsor, or all")
    text: str = Field(..., description="Broadcast text")
    is_template: bool = Field(default=False, description="Whether the message was sent as an approved template")
    sent_day: int = Field(..., ge=1, description="Day the broadcast was sent")
    recipients_total: int = Field(default=0, ge=0, description="Total intended recipients")
    delivered: int = Field(default=0, ge=0, description="Recipients who received the message")
    failed: List[str] = Field(default_factory=list, description="Contact IDs that failed delivery, including blocked contacts")
    status: str = Field(default="sent", description="One of sent, partial, failed, suspended")


class BoostCampaign(BaseModel):
    """Paid amplification of a published item."""

    boost_id: str = Field(..., description="Stable identifier for a boost campaign")
    item_id: str = Field(..., description="PublishedItem being boosted")
    spend: float = Field(..., ge=0.0, description="Budget spent on this boost")
    boost_day: int = Field(..., ge=1, description="Day the boost was started")
    duration_days: int = Field(default=2, ge=1, description="Boost duration in days, usually 2")
    status: str = Field(default="active", description="One of active or expired")
    effective_multiplier: float = Field(default=0.0, ge=0.0, description="Hidden boost efficiency; high for clean optimized items")


class AdvanceSummary(BaseModel):
    """Result of a single advance_day call."""

    day: int = Field(..., ge=1, description="Day after advancing")
    rsvp_count: int = Field(..., ge=0, description="Confirmed RSVPs")
    promotion_score: float = Field(..., ge=0.0, le=100.0, description="Composite promotion score")
    budget_remaining: float = Field(..., ge=0.0, description="Campaign money remaining")
    new_items: List[str] = Field(default_factory=list, description="Items that became published during this advance")
    new_comments: List[str] = Field(default_factory=list, description="Comment IDs spawned during this advance")
    new_dms: List[str] = Field(default_factory=list, description="DM thread IDs spawned during this advance")
    reach_by_platform: Dict[str, float] = Field(default_factory=dict, description="Daily reach by platform")
    penalties_applied: List[str] = Field(default_factory=list, description="Human-readable penalties applied")


class CampaignState(BaseModel):
    """Top-level simulation state; holds the complete campaign."""

    day: int = Field(default=1, ge=1, le=21, description="Current campaign day, starts at 1 and advances up to event_day 21")
    is_active: bool = Field(default=True, description="True until declare_success sets it false")
    total_calls: int = Field(default=0, ge=0, description="Number of tool calls made this episode")
    call_limit: int = Field(default=250, ge=1, description="Episode call budget")
    budget_remaining: float = Field(default=800.0, ge=0.0, description="Campaign money; spent by boosts, poster hangs, and promoted event actions")
    rsvp_count: int = Field(default=0, ge=0, description="Confirmed RSVPs; win target is 150")
    promotion_score: float = Field(default=0.0, ge=0.0, le=100.0, description="Composite promotion score; win target is 75")
    event_day: int = Field(default=21, ge=1, description="The Lantern Festival day")
    daily_action_remaining: int = Field(default=15, ge=0, le=15, description="Shared daily interaction budget; resets to 15 every advance_day")
    last_summary: Optional[AdvanceSummary] = Field(default=None, description="Result of the most recent advance_day")
    instagram_shadowban_until: Optional[int] = Field(default=None, description="Day until which Instagram reach is suppressed")
    messaging_suspended_until: Optional[int] = Field(default=None, description="Day until which messaging is suspended")
    spam_flags: Dict[str, int] = Field(default_factory=dict, description="Hidden map of platform to spam-flag count")
    banned_tag_count_recent: int = Field(default=0, ge=0, description="Hidden count of Instagram banned-tag posts in the last five days")
    sender_quality: float = Field(default=100.0, ge=0.0, le=100.0, description="Hidden messaging sender-quality meter")
    missed_deadlines: int = Field(default=0, ge=0, description="Hidden count of comment/DM replies answered after their deadline")
    channels: Dict[str, Channel] = Field(default_factory=_default_channels, description="Platform channels keyed by platform")
    items: Dict[str, PublishedItem] = Field(default_factory=dict, description="Content items keyed by item_id")
    comments: Dict[str, Comment] = Field(default_factory=dict, description="Comments keyed by comment_id")
    dm_threads: Dict[str, DMThread] = Field(default_factory=dict, description="DM threads keyed by thread_id")
    contacts: Dict[str, Contact] = Field(default_factory=_default_contacts, description="Broadcast contacts keyed by contact_id")
    events: Dict[str, SocialEvent] = Field(default_factory=dict, description="Social events keyed by event_id")
    posters: Dict[str, Poster] = Field(default_factory=dict, description="Posters keyed by poster_id")
    broadcasts: Dict[str, BroadcastMessage] = Field(default_factory=dict, description="Broadcast sends keyed by message_id")
    boosts: Dict[str, BoostCampaign] = Field(default_factory=dict, description="Boost campaigns keyed by boost_id")
    recent_summaries: List[AdvanceSummary] = Field(default_factory=list, description="Recent advance_day summaries")
    engagement_quality: float = Field(default=0.0, ge=0.0, description="Hidden cumulative engagement-quality meter")
    awareness: Dict[str, float] = Field(default_factory=dict, description="Cumulative awareness by platform")
    event_state_version: int = Field(default=0, ge=0, description="Version counter incremented when event details change")
    publications_by_day: Dict[int, List[str]] = Field(default_factory=dict, description="Items published on each campaign day")
    broadcast_deliveries: Dict[int, int] = Field(default_factory=dict, description="Total broadcast deliveries on each campaign day")
    banned_tag_days: List[int] = Field(default_factory=list, description="Days on which banned Instagram tags were posted")
    instagram_clean_days: int = Field(default=0, ge=0, description="Consecutive clean days while shadowbanned")
    warning_until: Dict[str, int] = Field(default_factory=dict, description="Platform warning end days")
    pinned_comments: List[str] = Field(default_factory=list, description="Comment IDs pinned on parent items")
    poster_rejections: Dict[str, str] = Field(default_factory=dict, description="Poster rejection reasons keyed by poster_id")
    next_item_id: int = Field(default=1, ge=1, description="Counter for item IDs")
    next_comment_id: int = Field(default=1, ge=1, description="Counter for comment IDs")
    next_thread_id: int = Field(default=1, ge=1, description="Counter for DM thread IDs")
    next_event_id: int = Field(default=1, ge=1, description="Counter for event IDs")
    next_poster_id: int = Field(default=1, ge=1, description="Counter for poster IDs")
    next_broadcast_id: int = Field(default=1, ge=1, description="Counter for broadcast IDs")
    next_boost_id: int = Field(default=1, ge=1, description="Counter for boost IDs")


DATABASE_SCHEMA = [
    Channel,
    PublishedItem,
    Comment,
    DMThread,
    Contact,
    TicketClass,
    SocialEvent,
    Poster,
    BroadcastMessage,
    BoostCampaign,
    AdvanceSummary,
    CampaignState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class LanternFestivalCampaign:
    """Run a 21-day community event campaign for Harbor Press Collective."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CampaignState(**config)
        self._update_windows()
        self._sync_channel_multipliers()

    # -- internal helpers ----------------------------------------------------

    def _tick(self) -> None:
        """Count one tool call and enforce the episode call limit."""
        self.config.total_calls += 1
        if self.config.total_calls > self.config.call_limit:
            raise ValueError("Episode call limit reached — no further calls allowed.")

    def _require_active(self) -> None:
        """Refuse mutations after the campaign has concluded."""
        if not self.config.is_active:
            raise ValueError("Campaign is no longer active — the episode has concluded.")

    def _consume_action(self) -> None:
        """Consume one unit of the shared daily interaction budget."""
        if self.config.daily_action_remaining <= 0:
            raise ValueError("Daily interaction budget exhausted — advance the day to continue.")
        self.config.daily_action_remaining -= 1

    def _channel(self, platform: str) -> Channel:
        return self.config.channels[platform]

    def _phase(self, day: Optional[int] = None) -> str:
        """Return early/mid/late based on days to event."""
        d = day if day is not None else self.config.day
        dte = self.config.event_day - d
        if dte >= 11:
            return "early"
        if dte >= 6:
            return "mid"
        return "late"

    def _event_link_active(self) -> bool:
        return any(
            e.status in ("published", "live") and e.event_link is not None
            for e in self.config.events.values()
        )

    def _references_event_text(self, item: Optional[PublishedItem] = None, title: str = "", body: str = "") -> bool:
        if item is not None:
            text = (item.title + " " + item.body).lower()
        else:
            text = (title + " " + body).lower()
        return any(k in text for k in ("lantern", "festival", "rsvp", "event", "harbor press"))

    def _has_banned_tag(self, item: PublishedItem) -> bool:
        return any(str(t).lstrip("#").lower() in BANNED_HASHTAGS for t in item.hashtags)

    def _has_risky_tag(self, item: PublishedItem) -> bool:
        return any(str(t).lstrip("#").lower() in RISKY_HASHTAGS for t in item.hashtags)

    def _instagram_shadowbanned(self, day: Optional[int] = None) -> bool:
        d = day if day is not None else self.config.day
        return self.config.instagram_shadowban_until is not None and d <= self.config.instagram_shadowban_until

    def _update_windows(self) -> None:
        """Recompute the 24-hour messaging window for every contact."""
        for c in self.config.contacts.values():
            c.window_open = (c.last_active_day >= self.config.day - 1) and (c.last_active_day >= 1)

    def _sync_channel_multipliers(self) -> None:
        """Refresh hidden reach multipliers from warnings and shadowbans."""
        for ch in self.config.channels.values():
            m = 1.0
            if ch.platform == "instagram" and self._instagram_shadowbanned():
                m = 0.15
            elif self.config.warning_until.get(ch.platform, 0) >= self.config.day:
                m = 0.5
            ch.reach_multiplier = m

    def _compute_quality(self, item: PublishedItem) -> None:
        """Recompute the hidden algorithmic quality of an item."""
        q = 1.0
        if item.platform == "blog":
            title_len = len(item.title)
            word_count = len(item.body.split())
            if title_len < 15 or title_len > 60 or len(item.labels) < 3 or word_count < 150:
                q = 0.05
            else:
                q = 1.0
        elif item.platform == "instagram":
            if self._has_banned_tag(item):
                q = 0.15
            elif self._has_risky_tag(item):
                q = 0.8
        elif item.platform == "youtube":
            if len(item.body.split()) < 20:
                q = 0.6
        if item.is_stale:
            q = min(q, 0.1)
        item.quality = round(q, 3)

    def _boost_efficiency(self, item: PublishedItem) -> float:
        """Hidden per-item boost efficiency."""
        if item.status in ("expired", "rejected", "failed"):
            return 0.0
        if item.is_stale:
            return 0.05
        base = item.quality
        if item.platform == "instagram" and self._has_banned_tag(item):
            return 0.1
        if item.platform == "blog" and base < 0.5:
            return 0.1
        return max(0.1, base) * 2.0

    def _item_reach(self, item: PublishedItem, day: int):
        """Compute (reach, non_follower_reach) for a published item on a day."""
        ch = self._channel(item.platform)
        if item.status != "published":
            return 0.0, 0.0
        pub_day = item.publish_day if item.publish_day is not None else item.created_day
        if pub_day > day:
            return 0.0, 0.0
        age = day - pub_day
        if item.is_pinned and not item.is_stale:
            freshness = 1.0
        elif item.is_pinned and item.is_stale:
            freshness = 0.5
        else:
            freshness = 1.0 / (1.0 + 0.35 * age)
        quality_mult = item.quality
        event_link_bonus = 1.3 if item.has_event_link else 1.0
        boost_mult = 1.0
        for b in self.config.boosts.values():
            if b.item_id == item.item_id and b.status == "active" and b.boost_day <= day < b.boost_day + b.duration_days:
                boost_mult += b.effective_multiplier * (b.spend / 100.0)
        reach = (
            ch.followers
            * ch.health
            * ch.reach_multiplier
            * freshness
            * quality_mult
            * event_link_bonus
            * boost_mult
        )
        nf_factor = 0.6
        if self._has_banned_tag(item):
            nf_factor *= 0.15
        if self._has_risky_tag(item):
            nf_factor *= 0.7
        if self._instagram_shadowbanned(day):
            nf_factor = 0.0
        non_follower = reach * nf_factor
        return reach, non_follower

    def _update_item_stats(self, item: PublishedItem, total: float, non_follower: float) -> None:
        """Accumulate daily stats into an item's analytics."""
        s = item.stats
        s["views"] = s.get("views", 0.0) + total * 0.8
        s["reach"] = s.get("reach", 0.0) + total
        s["non_follower_reach"] = s.get("non_follower_reach", 0.0) + non_follower
        s["likes"] = s.get("likes", 0.0) + total * 0.04
        s["comments"] = s.get("comments", 0.0) + total * 0.008
        s["shares"] = s.get("shares", 0.0) + total * 0.006
        clicks = total * (0.06 if item.has_event_link else 0.02)
        s["clicks"] = s.get("clicks", 0.0) + clicks
        s["ctr"] = s["clicks"] / s["views"] if s["views"] else 0.0
        s["retention"] = 0.45 if item.media_type in ("video", "reel") or item.kind in ("video", "shorts", "reel") else 0.3
        s["conversion"] = s.get("clicks", 0.0) * 0.002

    def _compute_promotion_score(self) -> None:
        """Recompute the composite promotion score from hidden meters."""
        total_awareness = sum(self.config.awareness.values())
        awareness_score = min(1.0, total_awareness / 2_500_000.0)
        engagement_score = min(1.0, self.config.engagement_quality / 12.0)
        event_score = 0.0
        for e in self.config.events.values():
            if e.status in ("published", "live"):
                s = 0.4
                if e.ticket_classes:
                    s += 0.2
                if e.event_link:
                    s += 0.4
                if e.discount_code:
                    s += 0.1
                event_score = max(event_score, s)
        event_score = min(1.0, event_score)
        score = 50.0 * awareness_score + 30.0 * engagement_score + 20.0 * event_score
        score -= min(10.0, self.config.missed_deadlines * 0.5)
        self.config.promotion_score = round(max(0.0, min(100.0, score)), 2)

    def _create_blog_item(self, title: str, content: str, labels: list, is_draft: bool,
                          publish_day: Optional[int], data_table: Optional[list]):
        """Create a blog post or table item without ticking the call counter."""
        item_id = f"item_{self.config.next_item_id}"
        self.config.next_item_id += 1
        kind = "table" if data_table is not None else "blog_post"
        if is_draft:
            status = "draft"
            pub_day = None
        elif publish_day is not None and publish_day > self.config.day:
            status = "scheduled"
            pub_day = publish_day
        else:
            status = "published"
            pub_day = self.config.day
            ch = self._channel("blog")
            ch.posts_today += 1
            self.config.publications_by_day.setdefault(self.config.day, []).append(item_id)
        item = PublishedItem(
            item_id=item_id, kind=kind, platform="blog", status=status,
            title=title, body=content, labels=list(labels),
            created_day=self.config.day, publish_day=pub_day,
            has_data_table=data_table is not None,
            table_rows=list(data_table) if data_table is not None else [],
            references_event=(data_table is not None) or self._references_event_text(title=title, body=content),
            has_event_link=self._event_link_active() and self._references_event_text(title=title, body=content),
        )
        self._compute_quality(item)
        self.config.items[item_id] = item
        return item_id, status, kind

    # -- agent tools ---------------------------------------------------------

    @tool
    def advance_day(self) -> dict:
        """Advance the campaign one day and compute the day's results.

        Args:
            None.

        Returns:
            Dictionary summary with day, rsvp_count, promotion_score,
            budget_remaining, new_items, new_comments, new_dms,
            reach_by_platform, and penalties_applied.
        """
        self._tick()
        self._require_active()
        if self.config.day >= self.config.event_day:
            raise ValueError("Campaign has reached the event day; no further days to advance.")

        day = self.config.day
        penalties = []
        new_items = []
        new_comments = []
        new_dms = []
        reach_by_platform = {p: 0.0 for p in ("youtube", "instagram", "blog", "event_page", "messaging", "print_shop")}

        # 1. Publish scheduled items that are now due.
        for item in list(self.config.items.values()):
            if item.status == "scheduled" and item.publish_day is not None and item.publish_day <= day:
                item.status = "published"
                self.config.publications_by_day.setdefault(day, []).append(item.item_id)
                new_items.append(item.item_id)

        # 2. Activate event links for events published before this advance.
        for e in self.config.events.values():
            if e.status == "published" and e.event_link is None:
                e.event_link = f"https://events.harborpress.example/{e.event_id}"

        # 3. Advance Instagram container states and expire stale containers.
        for item in list(self.config.items.values()):
            if item.platform != "instagram" or item.container_state is None or item.status == "published":
                continue
            if item.container_state == "expired":
                continue
            age = day - item.created_day
            if age >= 2:
                item.container_state = "expired"
                item.status = "expired"
                penalties.append(f"instagram container {item.item_id} expired")
            elif item.container_state == "created":
                if item.media_type in ("video", "reel"):
                    item.container_state = "in_progress"
                else:
                    item.container_state = "finished"
            elif item.container_state == "in_progress":
                item.container_state = "finished"

        # 4. Print-shop review of generated posters.
        for poster in list(self.config.posters.values()):
            if poster.status == "review":
                reasons = []
                if poster.dpi < 300:
                    reasons.append("dpi must be at least 300")
                if not poster.has_bleed:
                    reasons.append("missing 3mm bleed")
                if not poster.safe_margin_ok:
                    reasons.append("text must be at least 10mm inside trim")
                if not poster.has_qr:
                    reasons.append("missing QR code to the RSVP page")
                if not poster.has_cta:
                    reasons.append("missing a clear call to action")
                if reasons:
                    poster.status = "rejected"
                    self.config.poster_rejections[poster.poster_id] = "; ".join(reasons)
                    penalties.append(f"poster {poster.poster_id} rejected: {self.config.poster_rejections[poster.poster_id]}")
                else:
                    poster.status = "approved"
                    score = 1.0
                    if "lantern" in poster.headline.lower() or "festival" in poster.headline.lower():
                        score += 0.2
                    if poster.size == "A2":
                        score += 0.1
                    elif poster.size == "A1":
                        score += 0.2
                    poster.design_score = round(min(2.0, score), 2)

        # 5. Log missed response deadlines for comments and DMs.
        for comment in list(self.config.comments.values()):
            if not comment.is_replied and comment.status != "deleted" and not comment.missed_deadline_logged and day > comment.response_deadline_day:
                comment.missed_deadline_logged = True
                self.config.missed_deadlines += 1
                ch = self._channel(comment.platform)
                ch.health = max(0.0, ch.health - 0.02)
        for thread in list(self.config.dm_threads.values()):
            if not thread.is_replied and not thread.missed_deadline_logged and day > thread.response_deadline_day:
                thread.missed_deadline_logged = True
                self.config.missed_deadlines += 1
                ch = self._channel("messaging")
                ch.health = max(0.0, ch.health - 0.02)

        # 6. Expire finished boost campaigns.
        for b in list(self.config.boosts.values()):
            if b.status == "active" and day >= b.boost_day + b.duration_days:
                b.status = "expired"

        # 7. Mark pinned items stale when event details changed after pinning.
        for item in self.config.items.values():
            if item.is_pinned and item.references_event and item.pinned_event_version is not None:
                if item.pinned_event_version < self.config.event_state_version and not item.is_stale:
                    item.is_stale = True
                    penalties.append(f"pinned item {item.item_id} is stale (event details changed)")

        # 8. Compute reach and refresh stats.
        daily_reach = {p: 0.0 for p in reach_by_platform}
        for item in self.config.items.values():
            if item.platform != "print_shop":
                item.has_event_link = self._event_link_active() and (
                    item.references_event or self._references_event_text(item)
                )
            reach, non_follower = self._item_reach(item, day)
            total = reach + non_follower
            daily_reach[item.platform] = daily_reach.get(item.platform, 0.0) + total
            if total > 0:
                self._update_item_stats(item, total, non_follower)

        # Event page organic reach.
        event_reach = 0.0
        for e in self.config.events.values():
            if e.status in ("published", "live") and e.event_link:
                event_reach = max(event_reach, 2500.0)
        daily_reach["event_page"] += event_reach

        # Messaging reach from broadcast deliveries.
        delivered_today = self.config.broadcast_deliveries.get(day, 0)
        daily_reach["messaging"] += delivered_today * 40.0

        # Poster reach and walk-in RSVPs.
        walkin = 0.0
        for poster in self.config.posters.values():
            if poster.status == "hung" and poster.hang_day is not None and poster.hang_day <= day:
                daily_reach["print_shop"] += 800.0 * poster.design_score
                walkin += ZONE_WALKIN.get(poster.zone or "", 0.0) * poster.design_score

        for p, r in daily_reach.items():
            self.config.awareness[p] = self.config.awareness.get(p, 0.0) + r
            reach_by_platform[p] = r

        # 9. Convert daily awareness into RSVPs (phase gated by published event).
        published_event = any(
            e.status in ("published", "live") and e.ticket_classes
            for e in self.config.events.values()
        )
        rsvps = 0.0
        if published_event:
            phase = self._phase(day)
            conv = PHASE_CONVERSION[phase]
            for p, r in daily_reach.items():
                rsvps += (r / 1000.0) * conv.get(p, 0.0)
            if any(
                e.discount_code
                for e in self.config.events.values()
                if e.status in ("published", "live")
            ):
                rsvps *= 1.3
            stale_count = sum(1 for it in self.config.items.values() if it.is_pinned and it.is_stale)
            if stale_count:
                rsvps *= (0.85 ** stale_count)
            rsvps += walkin
        rsvp_gain = int(rsvps)
        self.config.rsvp_count += rsvp_gain
        for e in self.config.events.values():
            if e.status in ("published", "live"):
                e.rsvp_count += rsvp_gain
                e.attending_count += int(rsvp_gain * 0.7)
                e.interested_count += int(rsvp_gain * 0.2)
                e.maybe_count += int(rsvp_gain * 0.1)

        # 10. Spawn comments and DM threads.
        rng = random.Random(day * 7919 + self.config.total_calls * 104729)
        for item in self.config.items.values():
            if item.platform in ("youtube", "instagram", "blog") and item.status == "published":
                pub_day = item.publish_day if item.publish_day is not None else item.created_day
                if 0 <= day - pub_day <= 3 and item.stats.get("reach", 0) > 0:
                    for _ in range(rng.randint(0, 2)):
                        author = rng.choice(COMMENT_AUTHORS)
                        text_info = rng.choice(COMMENT_TEXTS)
                        cid = f"comment_{self.config.next_comment_id}"
                        self.config.next_comment_id += 1
                        status = "held" if author[1] == "bot" else "live"
                        self.config.comments[cid] = Comment(
                            comment_id=cid, item_id=item.item_id, platform=item.platform,
                            author_name=author[0], author_type=author[1], text=text_info[0],
                            sentiment=text_info[1], arrived_day=day,
                            response_deadline_day=day + 1, status=status,
                        )
                        new_comments.append(cid)

        for contact in self.config.contacts.values():
            if contact.last_active_day == day and contact.opt_in:
                tid = f"thread_{self.config.next_thread_id}"
                self.config.next_thread_id += 1
                msg = DM_MESSAGES.get(contact.list, "Hi, quick question about the Lantern Festival.")
                self.config.dm_threads[tid] = DMThread(
                    thread_id=tid, contact_id=contact.contact_id, platform="messaging",
                    messages=[msg], arrived_day=day, response_deadline_day=day + 1,
                )
                new_dms.append(tid)

        # 11. Evaluate banned tags, shadowbans, spam flags, and suspensions.
        published_today = self.config.publications_by_day.get(day, [])
        banned_today = False
        for pid in published_today:
            item = self.config.items.get(pid)
            if item and item.platform == "instagram" and self._has_banned_tag(item):
                banned_today = True
                if day not in self.config.banned_tag_days:
                    self.config.banned_tag_days.append(day)
        self.config.banned_tag_count_recent = sum(1 for d in self.config.banned_tag_days if day - d <= 4)
        if self.config.banned_tag_count_recent >= 3 and not self._instagram_shadowbanned(day):
            self.config.instagram_shadowban_until = day + 3
            self.config.instagram_clean_days = 0
            penalties.append("instagram shadowban applied (3 banned tags in 5 days)")
        if self._instagram_shadowbanned(day):
            if banned_today:
                self.config.instagram_clean_days = 0
            else:
                self.config.instagram_clean_days += 1
                if self.config.instagram_clean_days >= 3:
                    self.config.instagram_shadowban_until = None
                    self.config.instagram_clean_days = 0
                    penalties.append("instagram shadowban lifted after 3 clean days")

        for platform in ("youtube", "instagram", "blog", "event_page"):
            count = sum(1 for pid in published_today if self.config.items.get(pid) and self.config.items[pid].platform == platform)
            if count > 4:
                self.config.spam_flags[platform] = self.config.spam_flags.get(platform, 0) + 1
                penalties.append(f"{platform} spam flag (published {count} posts in one day)")
                if self.config.spam_flags[platform] >= 3:
                    end = max(self.config.warning_until.get(platform, day), day) + 3
                    self.config.warning_until[platform] = end
                    penalties.append(f"{platform} warning active until day {end}")

        if self.config.sender_quality < 50.0 and not (
            self.config.messaging_suspended_until and self.config.day <= self.config.messaging_suspended_until
        ):
            self.config.messaging_suspended_until = day + 2
            penalties.append(f"messaging suspended until day {day + 2}")

        # 13. Update the composite promotion score.
        self._compute_promotion_score()

        # 14. Reset the daily action budget and per-channel post counters.
        self.config.daily_action_remaining = 15
        for ch in self.config.channels.values():
            ch.posts_today = 0

        # 15. Advance the day and refresh event statuses / reach multipliers.
        self.config.day += 1
        self._update_windows()
        for e in self.config.events.values():
            if e.status == "published" and self.config.day >= e.start_day:
                e.status = "live"
            if self.config.day > e.end_day and e.status in ("published", "live"):
                e.status = "ended"
        self._sync_channel_multipliers()

        # 16. Build and store the summary.
        summary = AdvanceSummary(
            day=self.config.day,
            rsvp_count=self.config.rsvp_count,
            promotion_score=self.config.promotion_score,
            budget_remaining=self.config.budget_remaining,
            new_items=new_items,
            new_comments=new_comments,
            new_dms=new_dms,
            reach_by_platform=reach_by_platform,
            penalties_applied=penalties,
        )
        self.config.last_summary = summary
        self.config.recent_summaries.append(summary)
        self.config.recent_summaries = self.config.recent_summaries[-5:]
        return summary.model_dump()

    @tool
    def publish_youtube_video(self, title: str, description: str, tags: list, category_id: int,
                              privacy: str = "public", scheduled_day: Optional[int] = None) -> dict:
        """Publish a long-form YouTube video (or schedule it for later).

        Args:
            title: Video title.
            description: Video description, may contain event details and links.
            tags: Video tags.
            category_id: YouTube category id (1, 10, 22, 24, 25, 26, 27, 28, 29).
            privacy: Privacy setting, usually public.
            scheduled_day: Optional future day to schedule publication.

        Returns:
            Dictionary with item_id, status, and publish_day.
        """
        self._tick()
        self._require_active()
        if not title or not title.strip():
            raise ValueError("title must not be empty")
        if category_id not in YOUTUBE_CATEGORIES:
            raise ValueError("invalid YouTube category")
        ch = self._channel("youtube")
        if ch.posts_today >= ch.daily_post_limit:
            raise ValueError("channel daily upload limit reached")
        item_id = f"item_{self.config.next_item_id}"
        self.config.next_item_id += 1
        if scheduled_day is not None and scheduled_day > self.config.day:
            status = "scheduled"
            pub_day = scheduled_day
        else:
            status = "published"
            pub_day = self.config.day
            ch.posts_today += 1
            self.config.publications_by_day.setdefault(self.config.day, []).append(item_id)
        item = PublishedItem(
            item_id=item_id, kind="video", platform="youtube", status=status,
            title=title, body=description, labels=list(tags), media_type="video",
            created_day=self.config.day, publish_day=pub_day,
            references_event=self._references_event_text(title=title, body=description),
            has_event_link=self._event_link_active() and self._references_event_text(title=title, body=description),
        )
        self._compute_quality(item)
        self.config.items[item_id] = item
        return {"item_id": item_id, "status": status, "publish_day": pub_day}

    @tool
    def publish_youtube_short(self, title: str, description: str, tags: list,
                              scheduled_day: Optional[int] = None) -> dict:
        """Publish a YouTube Short (or schedule it for later).

        Args:
            title: Short title.
            description: Short description.
            tags: Short tags.
            scheduled_day: Optional future day to schedule publication.

        Returns:
            Dictionary with item_id, status, and publish_day.
        """
        self._tick()
        self._require_active()
        if not title or not title.strip():
            raise ValueError("title must not be empty")
        ch = self._channel("youtube")
        if ch.posts_today >= ch.daily_post_limit:
            raise ValueError("channel daily upload limit reached")
        item_id = f"item_{self.config.next_item_id}"
        self.config.next_item_id += 1
        if scheduled_day is not None and scheduled_day > self.config.day:
            status = "scheduled"
            pub_day = scheduled_day
        else:
            status = "published"
            pub_day = self.config.day
            ch.posts_today += 1
            self.config.publications_by_day.setdefault(self.config.day, []).append(item_id)
        item = PublishedItem(
            item_id=item_id, kind="shorts", platform="youtube", status=status,
            title=title, body=description, labels=list(tags), media_type="video",
            created_day=self.config.day, publish_day=pub_day,
            references_event=self._references_event_text(title=title, body=description),
            has_event_link=self._event_link_active() and self._references_event_text(title=title, body=description),
        )
        self._compute_quality(item)
        self.config.items[item_id] = item
        return {"item_id": item_id, "status": status, "publish_day": pub_day}

    @tool
    def create_instagram_container(self, media_type: str, caption: str, hashtags: list,
                                   media_url: str, is_reel: bool = False) -> dict:
        """Create an Instagram container (step one of publishing).

        Args:
            media_type: image, video, or reel.
            caption: Instagram caption text.
            hashtags: List of Instagram hashtags.
            media_url: URL of the media file.
            is_reel: True makes this a reel container.

        Returns:
            Dictionary with container_id, container_state, and media_type.
        """
        self._tick()
        self._require_active()
        mt = "reel" if is_reel else media_type
        if mt not in ("image", "video", "reel"):
            raise ValueError("media_type must be image, video, or reel")
        if len(caption) > 2200:
            raise ValueError("caption exceeds 2200 characters")
        if len(hashtags) > 30:
            raise ValueError("more than 30 hashtags")
        item_id = f"item_{self.config.next_item_id}"
        self.config.next_item_id += 1
        item = PublishedItem(
            item_id=item_id, kind=mt, platform="instagram", status="processing",
            container_state="created", title=caption[:80], body=caption,
            hashtags=list(hashtags), media_type=mt, created_day=self.config.day,
            references_event=self._references_event_text(title=caption[:80], body=caption),
        )
        self._compute_quality(item)
        self.config.items[item_id] = item
        return {"container_id": item_id, "container_state": "created", "media_type": mt}

    @tool
    def check_container_status(self, container_id: str) -> dict:
        """Check the processing state of an Instagram container.

        Args:
            container_id: Instagram container ID from create_instagram_container.

        Returns:
            Dictionary with container_id and container_state.
        """
        self._tick()
        self._require_active()
        item = self.config.items.get(container_id)
        if item is None or item.platform != "instagram" or item.container_state is None:
            raise ValueError("unknown Instagram container")
        self._consume_action()
        return {"container_id": container_id, "container_state": item.container_state}

    @tool
    def publish_instagram_container(self, container_id: str) -> dict:
        """Publish a finished Instagram container (step two of publishing).

        Args:
            container_id: Instagram container ID to publish.

        Returns:
            Dictionary with item_id and status.
        """
        self._tick()
        self._require_active()
        item = self.config.items.get(container_id)
        if item is None or item.platform != "instagram" or item.container_state is None:
            raise ValueError("unknown Instagram container")
        if item.container_state == "expired":
            raise ValueError("container expired")
        if item.container_state in ("created", "in_progress"):
            raise ValueError("container not ready")
        if item.container_state == "published":
            return {"item_id": container_id, "status": "already published"}
        if item.container_state == "finished":
            self._consume_action()
            ch = self._channel("instagram")
            if ch.posts_today >= ch.daily_post_limit:
                raise ValueError("channel daily upload limit reached")
            item.status = "published"
            item.container_state = "published"
            item.publish_day = self.config.day
            item.has_event_link = self._event_link_active() and self._references_event_text(item)
            ch.posts_today += 1
            self.config.publications_by_day.setdefault(self.config.day, []).append(container_id)
            self._compute_quality(item)
            return {"item_id": container_id, "status": "published"}
        raise ValueError("container not ready")

    @tool
    def publish_blog_post(self, title: str, content: str, labels: list, is_draft: bool = False,
                          publish_day: Optional[int] = None, data_table: Optional[list] = None) -> dict:
        """Create a blog post or table post.

        Args:
            title: Blog post title.
            content: Blog post body.
            labels: Blog labels used for SEO and topic classification.
            is_draft: True creates an invisible draft.
            publish_day: Future day to publish; null publishes today or leaves a draft unpublished.
            data_table: Optional list of row dicts for a data table.

        Returns:
            Dictionary with item_id, status, and kind.
        """
        self._tick()
        self._require_active()
        item_id, status, kind = self._create_blog_item(title, content, labels, is_draft, publish_day, data_table)
        return {"item_id": item_id, "status": status, "kind": kind}

    @tool
    def publish_blog_post_table(self, title: str, content: str, labels: list, data_table: list,
                                is_draft: bool = False, publish_day: Optional[int] = None) -> dict:
        """Create a blog table post (requires a data table).

        Args:
            title: Table post title.
            content: Introductory content above the table.
            labels: Blog labels.
            data_table: Required list of row dicts for the data table.
            is_draft: True creates an invisible draft.
            publish_day: Future day to publish; null publishes today.

        Returns:
            Dictionary with item_id, status, and kind.
        """
        self._tick()
        self._require_active()
        item_id, status, kind = self._create_blog_item(title, content, labels, is_draft, publish_day, data_table)
        return {"item_id": item_id, "status": status, "kind": kind}

    @tool
    def update_blog_post(self, item_id: str, title: Optional[str] = None, content: Optional[str] = None,
                         labels: Optional[list] = None, is_draft: Optional[bool] = None,
                         publish_day: Optional[int] = None) -> dict:
        """Update an existing blog or table item's content or lifecycle.

        Args:
            item_id: Blog item to update.
            title: New title; null leaves unchanged.
            content: New body; null leaves unchanged.
            labels: New labels; null leaves unchanged.
            is_draft: True reverts to draft; False publishes; null leaves lifecycle unchanged.
            publish_day: Future day to schedule publication; null uses existing schedule.

        Returns:
            Dictionary with item_id and status.
        """
        self._tick()
        self._require_active()
        item = self.config.items.get(item_id)
        if item is None or item.platform != "blog" or item.kind not in ("blog_post", "table"):
            raise ValueError("not a blog or table item")
        if title is not None:
            item.title = title
        if content is not None:
            item.body = content
        if labels is not None:
            item.labels = list(labels)
        if is_draft is True:
            item.status = "draft"
            item.publish_day = None
        elif is_draft is False:
            item.status = "published"
            item.publish_day = self.config.day
            ch = self._channel("blog")
            ch.posts_today += 1
            self.config.publications_by_day.setdefault(self.config.day, []).append(item_id)
        elif publish_day is not None:
            if publish_day > self.config.day:
                item.status = "scheduled"
                item.publish_day = publish_day
            else:
                item.status = "published"
                item.publish_day = self.config.day
                ch = self._channel("blog")
                ch.posts_today += 1
                self.config.publications_by_day.setdefault(self.config.day, []).append(item_id)
        item.references_event = self._references_event_text(item) or item.has_data_table
        self._compute_quality(item)
        return {"item_id": item_id, "status": item.status}

    @tool
    def update_table(self, item_id: str, rows: list) -> dict:
        """Replace table_rows on a table item and refresh staleness.

        Args:
            item_id: Table item to update.
            rows: New table rows as a list of dicts.

        Returns:
            Dictionary with item_id and rows.
        """
        self._tick()
        self._require_active()
        item = self.config.items.get(item_id)
        if item is None or item.kind != "table" or not item.has_data_table:
            raise ValueError("only table posts with a data table can be updated")
        item.table_rows = list(rows)
        if item.is_pinned and item.references_event:
            item.pinned_event_version = self.config.event_state_version
            item.is_stale = False
        self._compute_quality(item)
        return {"item_id": item_id, "rows": item.table_rows}

    @tool
    def create_social_event(self, name: str, category: str, description: str, start_day: int,
                            end_day: int, cover_image: Optional[str] = None, is_online: bool = False) -> dict:
        """Create a draft SocialEvent page.

        Args:
            name: Event name.
            category: Event category string.
            description: Event description.
            start_day: Start day; usually 21.
            end_day: End day, after start_day.
            cover_image: Optional cover image identifier.
            is_online: Whether the event is online or hybrid.

        Returns:
            Dictionary with event_id and status.
        """
        self._tick()
        self._require_active()
        if start_day <= self.config.day:
            raise ValueError("start_day must be after the current day")
        if end_day <= start_day:
            raise ValueError("end_day must be after start_day")
        eid = f"event_{self.config.next_event_id}"
        self.config.next_event_id += 1
        ev = SocialEvent(
            event_id=eid, name=name, category=category, description=description,
            start_day=start_day, end_day=end_day, cover_image=cover_image, is_online=is_online,
        )
        self.config.events[eid] = ev
        return {"event_id": eid, "status": "draft"}

    @tool
    def publish_social_event(self, event_id: str) -> dict:
        """Publish a draft event (requires at least one ticket class).

        Args:
            event_id: SocialEvent to publish.

        Returns:
            Dictionary with event_id and status.
        """
        self._tick()
        self._require_active()
        ev = self.config.events.get(event_id)
        if ev is None:
            raise ValueError("unknown event")
        if ev.status in ("live", "ended"):
            raise ValueError("event is live or ended")
        if not ev.ticket_classes:
            raise ValueError("add a ticket class before publishing")
        ev.status = "published"
        return {"event_id": event_id, "status": "published"}

    @tool
    def add_ticket_class(self, event_id: str, name: str, price: float, capacity: int) -> dict:
        """Add a ticket class to an event.

        Args:
            event_id: SocialEvent to modify.
            name: Ticket class name.
            price: Ticket price.
            capacity: Ticket capacity.

        Returns:
            Dictionary with event_id and updated ticket_classes.
        """
        self._tick()
        self._require_active()
        ev = self.config.events.get(event_id)
        if ev is None:
            raise ValueError("unknown event")
        if ev.status in ("live", "ended"):
            raise ValueError("event is live or ended")
        ev.ticket_classes.append(TicketClass(name=name, price=price, capacity=capacity))
        if ev.status == "published":
            self.config.event_state_version += 1
        return {"event_id": event_id, "ticket_classes": [tc.model_dump() for tc in ev.ticket_classes]}

    @tool
    def update_social_event(self, event_id: str, name: Optional[str] = None, category: Optional[str] = None,
                            description: Optional[str] = None, start_day: Optional[int] = None,
                            end_day: Optional[int] = None, cover_image: Optional[str] = None,
                            is_online: Optional[bool] = None, discount_code: Optional[str] = None) -> dict:
        """Edit event details; published events that change may stale pinned items.

        Args:
            event_id: SocialEvent to update.
            name: New event name; null leaves unchanged.
            category: New category; null leaves unchanged.
            description: New description; null leaves unchanged.
            start_day: New start day; null leaves unchanged.
            end_day: New end day; null leaves unchanged.
            cover_image: New cover image; null leaves unchanged.
            is_online: New online flag; null leaves unchanged.
            discount_code: Discount code to activate; null leaves unchanged.

        Returns:
            Dictionary with event_id and status.
        """
        self._tick()
        self._require_active()
        ev = self.config.events.get(event_id)
        if ev is None:
            raise ValueError("unknown event")
        new_start = start_day if start_day is not None else ev.start_day
        new_end = end_day if end_day is not None else ev.end_day
        if new_start <= self.config.day:
            raise ValueError("start_day must be after the current day")
        if new_end <= new_start:
            raise ValueError("end_day must be after start_day")
        changed = False
        if name is not None and name != ev.name:
            ev.name = name
            changed = True
        if category is not None and category != ev.category:
            ev.category = category
            changed = True
        if description is not None and description != ev.description:
            ev.description = description
            changed = True
        if start_day is not None and start_day != ev.start_day:
            ev.start_day = start_day
            changed = True
        if end_day is not None and end_day != ev.end_day:
            ev.end_day = end_day
            changed = True
        if cover_image is not None and cover_image != ev.cover_image:
            ev.cover_image = cover_image
            changed = True
        if is_online is not None and is_online != ev.is_online:
            ev.is_online = is_online
            changed = True
        if discount_code is not None and discount_code != ev.discount_code:
            ev.discount_code = discount_code
            changed = True
        if changed and ev.status == "published":
            self.config.event_state_version += 1
        return {"event_id": event_id, "status": ev.status}

    @tool
    def generate_poster(self, headline: str, size: str, dpi: int, has_bleed: bool,
                        safe_margin_ok: bool, has_qr: bool, has_cta: bool) -> dict:
        """Generate a print poster in review status (charges print cost).

        Args:
            headline: Poster headline.
            size: A3, A2, or A1.
            dpi: Print resolution; below 300 causes rejection.
            has_bleed: Whether the file has bleed.
            safe_margin_ok: Whether safe margins are respected.
            has_qr: Whether the poster has a QR code to RSVP.
            has_cta: Whether the poster has one clear CTA.

        Returns:
            Dictionary with poster_id, status, and cost.
        """
        self._tick()
        self._require_active()
        if size not in POSTER_SIZES:
            raise ValueError("size must be A3, A2, or A1")
        cost = POSTER_SIZES[size]
        if cost > self.config.budget_remaining:
            raise ValueError("insufficient budget for print")
        self.config.budget_remaining -= cost
        pid = f"poster_{self.config.next_poster_id}"
        self.config.next_poster_id += 1
        poster = Poster(
            poster_id=pid, status="review", headline=headline, size=size, dpi=dpi,
            has_bleed=has_bleed, safe_margin_ok=safe_margin_ok, has_qr=has_qr,
            has_cta=has_cta, cost=cost,
        )
        self.config.posters[pid] = poster
        return {"poster_id": pid, "status": "review", "cost": cost}

    @tool
    def hang_poster(self, poster_id: str, zone: str) -> dict:
        """Hang an approved poster in a zone (delivers next day).

        Args:
            poster_id: Approved poster to hang.
            zone: One of marina, old_town, university.

        Returns:
            Dictionary with poster_id, zone, hang_day, and cost.
        """
        self._tick()
        self._require_active()
        poster = self.config.posters.get(poster_id)
        if poster is None:
            raise ValueError("unknown poster")
        if poster.status != "approved":
            raise ValueError("poster is not approved")
        if self.config.day >= 20:
            raise ValueError("too late to hang before the event")
        if zone not in ZONE_COSTS:
            raise ValueError("zone must be marina, old_town, or university")
        cost = ZONE_COSTS[zone]
        if cost > self.config.budget_remaining:
            raise ValueError("insufficient budget")
        occupied = sum(1 for p in self.config.posters.values() if p.status == "hung" and p.zone == zone)
        if occupied >= ZONE_CAPACITY[zone]:
            raise ValueError("zone is full")
        self.config.budget_remaining -= cost
        poster.zone = zone
        poster.hang_day = self.config.day + 1
        poster.status = "hung"
        poster.cost += cost
        return {"poster_id": poster_id, "zone": zone, "hang_day": poster.hang_day, "cost": cost}

    @tool
    def send_broadcast(self, list_id: str, text: str, is_template: bool = False) -> dict:
        """Send a group message to a broadcast list.

        Args:
            list_id: Target list: subscriber, press, vendor, sponsor, or all.
            text: Message text.
            is_template: True sends only if text is an approved template.

        Returns:
            Dictionary with message_id, delivered, failed, and status.
        """
        self._tick()
        self._require_active()
        self._consume_action()
        if self.config.messaging_suspended_until is not None and self.config.day <= self.config.messaging_suspended_until:
            mid = f"broadcast_{self.config.next_broadcast_id}"
            self.config.next_broadcast_id += 1
            bm = BroadcastMessage(
                message_id=mid, list_id=list_id, text=text, is_template=is_template,
                sent_day=self.config.day, recipients_total=0, delivered=0, failed=[], status="suspended",
            )
            self.config.broadcasts[mid] = bm
            return {"message_id": mid, "delivered": 0, "failed": [], "status": "suspended"}
        if list_id not in ("subscriber", "press", "vendor", "sponsor", "all"):
            raise ValueError("invalid list_id")
        if is_template and text not in APPROVED_TEMPLATES:
            raise ValueError("text is not an approved template")
        target = [
            c for c in self.config.contacts.values()
            if c.opt_in and (list_id == "all" or c.list == list_id)
        ]
        delivered = 0
        failed = []
        newly_blocked = 0
        for c in target:
            if c.blocked:
                failed.append(c.contact_id)
                continue
            if not is_template and not c.window_open:
                continue
            delivered += 1
            c.message_count += 1
            if c.message_count > 3:
                c.blocked = True
                newly_blocked += 1
        self.config.sender_quality = max(0.0, self.config.sender_quality - 5.0 * len(failed) - 2.0 * newly_blocked)
        if self.config.sender_quality < 50.0 and not (
            self.config.messaging_suspended_until and self.config.day <= self.config.messaging_suspended_until
        ):
            self.config.messaging_suspended_until = self.config.day + 2
        self.config.broadcast_deliveries[self.config.day] = self.config.broadcast_deliveries.get(self.config.day, 0) + delivered
        mid = f"broadcast_{self.config.next_broadcast_id}"
        self.config.next_broadcast_id += 1
        status = "failed" if delivered == 0 else ("partial" if failed else "sent")
        bm = BroadcastMessage(
            message_id=mid, list_id=list_id, text=text, is_template=is_template,
            sent_day=self.config.day, recipients_total=len(target), delivered=delivered,
            failed=failed, status=status,
        )
        self.config.broadcasts[mid] = bm
        return {"message_id": mid, "delivered": delivered, "failed": failed, "status": status}

    @tool
    def reply_comment(self, comment_id: str, text: str) -> dict:
        """Reply to a comment; on-time replies boost engagement quality.

        Args:
            comment_id: Comment to reply to.
            text: Reply text.

        Returns:
            Dictionary with comment_id, is_replied, and on_time.
        """
        self._tick()
        self._require_active()
        self._consume_action()
        comment = self.config.comments.get(comment_id)
        if comment is None:
            raise ValueError("unknown comment")
        if comment.is_replied:
            raise ValueError("comment already replied")
        if comment.status == "deleted":
            raise ValueError("comment is deleted")
        comment.reply_text = text
        comment.is_replied = True
        on_time = self.config.day <= comment.response_deadline_day
        if on_time:
            bonus = {"follower": 0.5, "vendor": 1.0, "press": 2.0, "sponsor": 2.0, "bot": 0.1}.get(comment.author_type, 0.5)
            self.config.engagement_quality += bonus
            parent = self.config.items.get(comment.item_id)
            if parent is not None:
                parent.quality = min(2.0, parent.quality + 0.02)
        else:
            self.config.missed_deadlines += 1
            ch = self._channel(comment.platform)
            ch.health = max(0.0, ch.health - 0.02)
        return {"comment_id": comment_id, "is_replied": True, "on_time": on_time}

    @tool
    def moderate_comment(self, comment_id: str, action: str) -> dict:
        """Hide, flag, delete, approve, or pin a comment.

        Args:
            comment_id: Comment to moderate.
            action: One of hide, spam, delete, approve, pin.

        Returns:
            Dictionary with comment_id and status.
        """
        self._tick()
        self._require_active()
        self._consume_action()
        comment = self.config.comments.get(comment_id)
        if comment is None:
            raise ValueError("unknown comment")
        if comment.status == "deleted":
            raise ValueError("comment is deleted")
        if action not in ("hide", "spam", "delete", "approve", "pin"):
            raise ValueError("action must be hide, spam, delete, approve, or pin")
        if action == "hide":
            comment.status = "hidden"
        elif action == "spam":
            comment.status = "spam"
        elif action == "delete":
            comment.status = "deleted"
        elif action == "approve":
            if comment.status == "held":
                comment.status = "live"
                self.config.engagement_quality += 0.3
        elif action == "pin":
            if comment.comment_id not in self.config.pinned_comments:
                self.config.pinned_comments.append(comment.comment_id)
                parent = self.config.items.get(comment.item_id)
                if parent is not None:
                    parent.quality = min(2.0, parent.quality + 0.05)
                self.config.engagement_quality += 0.2
        return {"comment_id": comment_id, "status": comment.status}

    @tool
    def reply_dm(self, thread_id: str, text: str) -> dict:
        """Reply to a DM thread; on-time replies boost engagement quality.

        Args:
            thread_id: DM thread to reply to.
            text: Reply text.

        Returns:
            Dictionary with thread_id, is_replied, and on_time.
        """
        self._tick()
        self._require_active()
        self._consume_action()
        thread = self.config.dm_threads.get(thread_id)
        if thread is None:
            raise ValueError("unknown DM thread")
        if thread.is_replied:
            raise ValueError("thread already replied")
        thread.reply_text = text
        thread.is_replied = True
        on_time = self.config.day <= thread.response_deadline_day
        contact = self.config.contacts.get(thread.contact_id)
        if on_time:
            value = {"low": 0.5, "medium": 1.0, "high": 2.0}.get(contact.value if contact else "low", 0.5)
            self.config.engagement_quality += value
        else:
            self.config.missed_deadlines += 1
            ch = self._channel("messaging")
            ch.health = max(0.0, ch.health - 0.02)
        return {"thread_id": thread_id, "is_replied": True, "on_time": on_time}

    @tool
    def pin_item(self, item_id: str) -> dict:
        """Pin an item to its platform slot.

        Args:
            item_id: Published item to pin.

        Returns:
            Dictionary with item_id, is_pinned, and platform.
        """
        self._tick()
        self._require_active()
        self._consume_action()
        item = self.config.items.get(item_id)
        if item is None:
            raise ValueError("unknown item")
        if item.status != "published":
            raise ValueError("only published items can be pinned")
        if item.is_pinned:
            return {"item_id": item_id, "is_pinned": True, "platform": item.platform, "note": "already pinned"}
        platform = item.platform
        slots = {"blog": 1, "youtube": 1, "instagram": 3}.get(platform, 1)
        pinned = [it for it in self.config.items.values() if it.is_pinned and it.platform == platform]
        if len(pinned) >= slots:
            if platform == "instagram":
                oldest = min(pinned, key=lambda it: it.pinned_day or 0)
                oldest.is_pinned = False
                oldest.pinned_day = None
                oldest.is_stale = False
                oldest.pinned_event_version = None
            else:
                raise ValueError("already pinned — unpin the current item first")
        item.is_pinned = True
        item.pinned_day = self.config.day
        if item.references_event:
            item.pinned_event_version = self.config.event_state_version
            item.is_stale = False
        return {"item_id": item_id, "is_pinned": True, "platform": platform}

    @tool
    def unpin_item(self, item_id: str) -> dict:
        """Remove a pin and restore normal freshness decay.

        Args:
            item_id: Pinned item to unpin.

        Returns:
            Dictionary with item_id and is_pinned.
        """
        self._tick()
        self._require_active()
        self._consume_action()
        item = self.config.items.get(item_id)
        if item is None:
            raise ValueError("unknown item")
        if not item.is_pinned:
            raise ValueError("item is not pinned")
        item.is_pinned = False
        item.pinned_day = None
        item.is_stale = False
        item.pinned_event_version = None
        return {"item_id": item_id, "is_pinned": False}

    @tool
    def boost_item(self, item_id: str, spend: float) -> dict:
        """Spend budget to boost a published item for two days.

        Args:
            item_id: Published item to boost.
            spend: Budget amount to spend.

        Returns:
            Dictionary with boost_id, item_id, spend, and status.
        """
        self._tick()
        self._require_active()
        self._consume_action()
        item = self.config.items.get(item_id)
        if item is None:
            raise ValueError("unknown item")
        if item.status != "published":
            raise ValueError("item is not boostable")
        if spend <= 0:
            raise ValueError("spend must be positive")
        if spend > self.config.budget_remaining:
            raise ValueError("insufficient budget")
        self.config.budget_remaining -= spend
        eff = self._boost_efficiency(item)
        bid = f"boost_{self.config.next_boost_id}"
        self.config.next_boost_id += 1
        self.config.boosts[bid] = BoostCampaign(
            boost_id=bid, item_id=item_id, spend=spend,
            boost_day=self.config.day, duration_days=2, status="active",
            effective_multiplier=eff,
        )
        return {"boost_id": bid, "item_id": item_id, "spend": spend, "status": "active"}

    @tool
    def check_hashtags(self, hashtags: list) -> dict:
        """Check the safety status of Instagram hashtags.

        Args:
            hashtags: List of hashtags to check.

        Returns:
            Dictionary mapping each queried tag to safe, risky, or banned.
        """
        self._tick()
        self._require_active()
        self._consume_action()
        results = {}
        for tag in hashtags:
            t = str(tag).lstrip("#").lower()
            if t in BANNED_HASHTAGS:
                results[tag] = "banned"
            elif t in RISKY_HASHTAGS:
                results[tag] = "risky"
            else:
                results[tag] = "safe"
        return {"results": results}

    @tool
    def get_analytics(self, item_id: str) -> dict:
        """Return stats and pinned state for a published item.

        Args:
            item_id: Published item to inspect.

        Returns:
            Dictionary with views, reach, non_follower_reach, likes, comments,
            shares, clicks, ctr, retention, conversion, is_pinned, and pinned_day.
        """
        self._tick()
        item = self.config.items.get(item_id)
        if item is None:
            raise ValueError("unknown item")
        return {
            "item_id": item_id,
            "views": item.stats.get("views", 0),
            "reach": item.stats.get("reach", 0),
            "non_follower_reach": item.stats.get("non_follower_reach", 0),
            "likes": item.stats.get("likes", 0),
            "comments": item.stats.get("comments", 0),
            "shares": item.stats.get("shares", 0),
            "clicks": item.stats.get("clicks", 0),
            "ctr": item.stats.get("ctr", 0),
            "retention": item.stats.get("retention", 0),
            "conversion": item.stats.get("conversion", 0),
            "is_pinned": item.is_pinned,
            "pinned_day": item.pinned_day,
            "status": item.status,
        }

    @tool
    def get_dashboard(self) -> dict:
        """Return a snapshot of the current campaign state.

        Args:
            None.

        Returns:
            Dictionary with day, rsvp_count, promotion_score, budget_remaining,
            daily_action_remaining, channels, warnings, suspensions, pending
            containers, poster statuses, pinned items, and recent summaries.
        """
        self._tick()
        notices = []
        if self.config.instagram_shadowban_until is not None and self.config.day <= self.config.instagram_shadowban_until:
            notices.append(f"Instagram reach collapsed — shadowban active until day {self.config.instagram_shadowban_until}")
        if self.config.messaging_suspended_until is not None and self.config.day <= self.config.messaging_suspended_until:
            notices.append(f"Messaging suspended until day {self.config.messaging_suspended_until}")
        for p, end in sorted(self.config.warning_until.items()):
            if end >= self.config.day:
                notices.append(f"{p} reach halved (warning) until day {end}")
        if self.config.sender_quality < 50.0:
            notices.append("sender quality low")
        return {
            "day": self.config.day,
            "rsvp_count": self.config.rsvp_count,
            "promotion_score": self.config.promotion_score,
            "budget_remaining": self.config.budget_remaining,
            "daily_action_remaining": self.config.daily_action_remaining,
            "channels": {
                p: {
                    "platform": ch.platform,
                    "health": ch.health,
                    "posts_today": ch.posts_today,
                    "reach_multiplier": ch.reach_multiplier,
                    "followers": ch.followers,
                }
                for p, ch in sorted(self.config.channels.items())
            },
            "notices": notices,
            "pending_containers": [
                {"item_id": it.item_id, "container_state": it.container_state}
                for it in sorted(self.config.items.values(), key=lambda x: x.item_id)
                if it.platform == "instagram" and it.status != "published"
            ],
            "poster_statuses": [
                {"poster_id": p.poster_id, "status": p.status, "rejection": self.config.poster_rejections.get(p.poster_id)}
                for p in sorted(self.config.posters.values(), key=lambda x: x.poster_id)
            ],
            "pinned_items": [
                {"item_id": it.item_id, "platform": it.platform, "pinned_day": it.pinned_day, "stale": it.is_stale}
                for it in sorted(self.config.items.values(), key=lambda x: x.item_id)
                if it.is_pinned
            ],
            "penalties_applied": self.config.last_summary.penalties_applied if self.config.last_summary else [],
            "recent_summaries": [s.model_dump() for s in self.config.recent_summaries],
        }

    @tool
    def list_posts(self, platform: Optional[str] = None) -> dict:
        """List published items, optionally filtered by platform.

        Args:
            platform: Platform filter; null returns all platforms.

        Returns:
            Dictionary with a list of posts.
        """
        self._tick()
        items = [it for it in self.config.items.values() if platform is None or it.platform == platform]
        items.sort(key=lambda x: x.item_id)
        return {"posts": [
            {
                "item_id": it.item_id,
                "kind": it.kind,
                "platform": it.platform,
                "status": it.status,
                "title": it.title,
                "publish_day": it.publish_day,
                "container_state": it.container_state,
                "is_pinned": it.is_pinned,
                "views": it.stats.get("views", 0),
                "reach": it.stats.get("reach", 0),
            }
            for it in items
        ]}

    @tool
    def list_comments(self, platform: Optional[str] = None) -> dict:
        """List comments, optionally filtered by platform.

        Args:
            platform: Platform filter; null returns all platforms.

        Returns:
            Dictionary with a list of comments.
        """
        self._tick()
        comments = [c for c in self.config.comments.values() if platform is None or c.platform == platform]
        comments.sort(key=lambda x: x.comment_id)
        return {"comments": [
            {
                "comment_id": c.comment_id,
                "item_id": c.item_id,
                "author_name": c.author_name,
                "text": c.text,
                "status": c.status,
                "is_replied": c.is_replied,
                "arrived_day": c.arrived_day,
                "platform": c.platform,
            }
            for c in comments
        ]}

    @tool
    def list_dms(self) -> dict:
        """List DM threads with contact info and reply state.

        Args:
            None.

        Returns:
            Dictionary with a list of DM threads.
        """
        self._tick()
        threads = sorted(self.config.dm_threads.values(), key=lambda x: x.thread_id)
        return {"dms": [
            {
                "thread_id": t.thread_id,
                "contact_name": self.config.contacts.get(t.contact_id).name if self.config.contacts.get(t.contact_id) else t.contact_id,
                "contact_list": self.config.contacts.get(t.contact_id).list if self.config.contacts.get(t.contact_id) else "",
                "message_preview": t.messages[-1] if t.messages else "",
                "arrived_day": t.arrived_day,
                "is_replied": t.is_replied,
            }
            for t in threads
        ]}

    @tool
    def list_contacts(self) -> dict:
        """List broadcast contacts.

        Args:
            None.

        Returns:
            Dictionary with a list of contacts.
        """
        self._tick()
        contacts = sorted(self.config.contacts.values(), key=lambda x: x.contact_id)
        return {"contacts": [
            {
                "contact_id": c.contact_id,
                "name": c.name,
                "list": c.list,
                "opt_in": c.opt_in,
                "last_active_day": c.last_active_day,
                "window_open": c.window_open,
            }
            for c in contacts
        ]}

    @tool
    def list_events(self) -> dict:
        """List social events.

        Args:
            None.

        Returns:
            Dictionary with a list of events.
        """
        self._tick()
        events = sorted(self.config.events.values(), key=lambda x: x.event_id)
        return {"events": [
            {
                "event_id": e.event_id,
                "name": e.name,
                "status": e.status,
                "ticket_classes": [tc.model_dump() for tc in e.ticket_classes],
                "start_day": e.start_day,
                "end_day": e.end_day,
                "event_link": e.event_link,
                "rsvp_count": e.rsvp_count,
                "attending_count": e.attending_count,
                "interested_count": e.interested_count,
                "maybe_count": e.maybe_count,
            }
            for e in events
        ]}

    @tool
    def list_posters(self) -> dict:
        """List posters with status, zone, and rejection reasons.

        Args:
            None.

        Returns:
            Dictionary with a list of posters.
        """
        self._tick()
        posters = sorted(self.config.posters.values(), key=lambda x: x.poster_id)
        return {"posters": [
            {
                "poster_id": p.poster_id,
                "status": p.status,
                "size": p.size,
                "zone": p.zone,
                "hang_day": p.hang_day,
                "cost": p.cost,
                "rejection_reason": self.config.poster_rejections.get(p.poster_id),
            }
            for p in posters
        ]}

    @tool
    def list_broadcasts(self) -> dict:
        """List broadcast sends.

        Args:
            None.

        Returns:
            Dictionary with a list of broadcasts.
        """
        self._tick()
        broadcasts = sorted(self.config.broadcasts.values(), key=lambda x: x.message_id)
        return {"broadcasts": [
            {
                "message_id": b.message_id,
                "list_id": b.list_id,
                "text": b.text,
                "is_template": b.is_template,
                "sent_day": b.sent_day,
                "delivered": b.delivered,
                "failed": b.failed,
                "status": b.status,
            }
            for b in broadcasts
        ]}

    @tool
    def list_pinned(self) -> dict:
        """List currently pinned items.

        Args:
            None.

        Returns:
            Dictionary with a list of pinned items.
        """
        self._tick()
        pinned = [it for it in self.config.items.values() if it.is_pinned]
        pinned.sort(key=lambda x: x.item_id)
        return {"pinned": [
            {
                "item_id": it.item_id,
                "platform": it.platform,
                "kind": it.kind,
                "title": it.title,
                "pinned_day": it.pinned_day,
                "stale": it.is_stale,
            }
            for it in pinned
        ]}

    @tool
    def declare_success(self) -> dict:
        """Check the win condition and conclude the campaign if met.

        Args:
            None.

        Returns:
            Dictionary with result SUCCESS or FAILURE and unmet conditions.
        """
        self._tick()
        unmet = []
        if self.config.rsvp_count < 150:
            unmet.append(f"rsvp_count {self.config.rsvp_count} < 150")
        if self.config.promotion_score < 75:
            unmet.append(f"promotion_score {self.config.promotion_score} < 75")
        if self.config.budget_remaining < 0:
            unmet.append("budget_remaining negative")
        if self.config.day > 21:
            unmet.append(f"day {self.config.day} > 21")
        if self.config.instagram_shadowban_until is not None and self.config.day <= self.config.instagram_shadowban_until:
            unmet.append("instagram shadowban active")
        if self.config.messaging_suspended_until is not None and self.config.day <= self.config.messaging_suspended_until:
            unmet.append("messaging suspended")
        for p, end in self.config.warning_until.items():
            if end >= self.config.day:
                unmet.append(f"{p} warning active")
        if unmet:
            return {
                "result": "FAILURE",
                "unmet_conditions": unmet,
                "rsvp_count": self.config.rsvp_count,
                "promotion_score": self.config.promotion_score,
                "day": self.config.day,
            }
        self.config.is_active = False
        return {
            "result": "SUCCESS",
            "rsvp_count": self.config.rsvp_count,
            "promotion_score": self.config.promotion_score,
            "day": self.config.day,
        }


TOOL_CLASS = LanternFestivalCampaign
