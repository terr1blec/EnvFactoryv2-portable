"""Burbank Community Kwanzaa Celebration - event operations environment.

The module implements a single-event operations state machine in the shape of
Eventbrite v3 (events/venues/organizers/ticket classes), the Kwanzaa
candle-lighting agenda, Bandsintown-style performer bookings, Open Food
Network-style vendor marketplace/order cycle, City of Burbank special-event
permits, and VolunteerMatch-style volunteer sign-ups and check-in.
"""

import math
import re
from datetime import date, datetime as dt_datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

CATEGORY_NAMES = {
    "103": "Music",
    "101": "Business & Professional",
    "104": "Film, Media & Entertainment",
    "110": "Food & Drink",
    "199": "Other",
}

SEGMENT_TYPES = frozenset(
    {"candle_lighting", "performance", "marketplace", "workshop", "community_meal", "announcement"}
)
VENDOR_PERMISSIONS = frozenset(
    {"add_to_order_cycle", "manage_products", "edit_profile", "add_to_inventory"}
)
EVENT_STATUSES = frozenset({"draft", "live", "started", "ended", "canceled"})
BOOKING_STATUSES = frozenset({"draft", "live", "started", "ended", "canceled"})
PAYMENT_METHODS = frozenset({"check", "credit_in_person"})

ARTIST_ALIASES = {
    "billy childs": "510",
    "billy childs trio": "510",
    "billychilds": "510",
    "dee dee mcneil": "604",
    "dee dee mcneil jazz": "604",
    "deedeemcneil": "604",
    "aja monet": "771",
    "ajamonet": "771",
    "lula washington dance theatre": "882",
    "lula washington dance theater": "882",
    "lula washington": "882",
    "lulawashingtondancetheatre": "882",
}

CANDLE_PLAN = {
    "2026-12-26": {
        "day": 1,
        "principle": "umoja",
        "meaning": "Unity",
        "candles_lit": ["black-umoja"],
        "new_candle": "black-umoja",
        "title": "Candle Lighting Ceremony \u2014 Umoja (Unity)",
    },
    "2026-12-27": {
        "day": 2,
        "principle": "kujichagulia",
        "meaning": "Self-Determination",
        "candles_lit": ["black-umoja", "red-1-kujichagulia"],
        "new_candle": "red-1-kujichagulia",
        "title": "Candle Lighting Ceremony \u2014 Kujichagulia (Self-Determination)",
    },
    "2026-12-28": {
        "day": 3,
        "principle": "ujima",
        "meaning": "Collective Work & Responsibility",
        "candles_lit": ["black-umoja", "red-1-kujichagulia", "green-1-ujima"],
        "new_candle": "green-1-ujima",
        "title": "Candle Lighting Ceremony \u2014 Ujima (Collective Work & Responsibility)",
    },
    "2026-12-29": {
        "day": 4,
        "principle": "ujamaa",
        "meaning": "Cooperative Economics",
        "candles_lit": ["black-umoja", "red-1-kujichagulia", "green-1-ujima", "red-2-ujamaa"],
        "new_candle": "red-2-ujamaa",
        "title": "Candle Lighting Ceremony \u2014 Ujamaa (Cooperative Economics)",
    },
    "2026-12-30": {
        "day": 5,
        "principle": "nia",
        "meaning": "Purpose",
        "candles_lit": ["black-umoja", "red-1-kujichagulia", "green-1-ujima", "red-2-ujamaa", "green-2-nia"],
        "new_candle": "green-2-nia",
        "title": "Candle Lighting Ceremony \u2014 Nia (Purpose)",
    },
    "2026-12-31": {
        "day": 6,
        "principle": "kuumba",
        "meaning": "Creativity",
        "candles_lit": [
            "black-umoja",
            "red-1-kujichagulia",
            "green-1-ujima",
            "red-2-ujamaa",
            "green-2-nia",
            "red-3-kuumba",
        ],
        "new_candle": "red-3-kuumba",
        "title": "Candle Lighting Ceremony \u2014 Kuumba (Creativity)",
    },
    "2027-01-01": {
        "day": 7,
        "principle": "imani",
        "meaning": "Faith",
        "candles_lit": [
            "black-umoja",
            "red-1-kujichagulia",
            "green-1-ujima",
            "red-2-ujamaa",
            "green-2-nia",
            "red-3-kuumba",
            "green-3-imani",
        ],
        "new_candle": "green-3-imani",
        "title": "Candle Lighting Ceremony \u2014 Imani (Faith)",
    },
}


# ---------------------------------------------------------------------------
# Datetime helpers (deterministic; no wall clock)
# ---------------------------------------------------------------------------

def _parse_dt(value: str) -> dt_datetime:
    """Parse an ISO-8601 datetime string into a datetime object."""
    s = value.strip()
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1] + "+00:00"
    return dt_datetime.fromisoformat(s)


def _to_utc(value: str) -> dt_datetime:
    """Normalize a datetime string to an aware UTC datetime."""
    d = _parse_dt(value)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def _normalize_utc(value: str) -> str:
    """Return a canonical UTC string YYYY-MM-DDTHH:MM:SSZ."""
    return _to_utc(value).strftime("%Y-%m-%dT%H:%M:%SZ")


def _la_offset_seconds(d: dt_datetime) -> int:
    """America/Los_Angeles UTC offset in seconds for the given instant."""
    y = d.year
    mar1 = date(y, 3, 1)
    second_sunday = mar1 + timedelta(days=(6 - mar1.weekday()) % 7 + 7)
    nov1 = date(y, 11, 1)
    first_sunday = nov1 + timedelta(days=(6 - nov1.weekday()) % 7)
    if second_sunday <= d.date() < first_sunday:
        return -7 * 3600  # PDT
    return -8 * 3600  # PST


def _utc_to_local(value: str, tz: str = "America/Los_Angeles") -> str:
    """Convert a UTC datetime string to a local wall-clock string."""
    if tz != "America/Los_Angeles":
        return value
    d = _to_utc(value)
    local = d + timedelta(seconds=_la_offset_seconds(d))
    return local.strftime("%Y-%m-%dT%H:%M:%S")


def _local_to_utc(value: str, tz: str = "America/Los_Angeles") -> str:
    """Convert a local wall-clock string (or any aware string) to UTC."""
    if tz != "America/Los_Angeles":
        return value
    d = _parse_dt(value)
    if d.tzinfo is not None:
        return _normalize_utc(value)
    offset = _la_offset_seconds(d)
    utc = d - timedelta(seconds=offset)
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_local_naive(value: str) -> dt_datetime:
    """Return a naive LA-local datetime for a possibly-aware input."""
    d = _parse_dt(value)
    if d.tzinfo is not None:
        return _parse_dt(_utc_to_local(_normalize_utc(value)))
    return d


def _business_days_between(start: dt_datetime, end: dt_datetime) -> int:
    """Count weekdays in [start, end) treating weekend days as non-business."""
    cur = start
    count = 0
    while cur < end:
        if cur.weekday() < 5:
            count += 1
        cur += timedelta(days=1)
    return count


def _html_to_text(html: Optional[str]) -> str:
    """Strip simple HTML tags from a string."""
    if html is None:
        return ""
    text = re.sub(r"<[^>]+>", "", html)
    return " ".join(text.split())


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class LocalizedText(BaseModel):
    """A text value with HTML and plain-text forms (Eventbrite shape)."""

    html: str = Field(..., description="HTML-formatted text")
    text: str = Field(default="", description="Plain-text version")


class DateTimeTZ(BaseModel):
    """Eventbrite datetime-tz shape: timezone, local wall-clock, UTC."""

    timezone: str = Field(default="America/Los_Angeles", description="IANA timezone")
    local: str = Field(..., description="Local wall-clock time")
    utc: str = Field(..., description="UTC time")


class Event(BaseModel):
    """The Kwanzaa celebration event (Eventbrite v3 Event object)."""

    id: str = Field(..., description="Auto-assigned event ID")
    name: LocalizedText = Field(..., description="Event title as {html, text}")
    description: Optional[LocalizedText] = Field(default=None, description="Long description as {html, text}")
    url: str = Field(default="", description="Public event URL")
    start: DateTimeTZ = Field(..., description="Event start")
    end: DateTimeTZ = Field(..., description="Event end")
    created: str = Field(default="", description="UTC creation timestamp")
    changed: str = Field(default="", description="UTC last-change timestamp")
    capacity: Optional[int] = Field(default=None, ge=0, description="Maximum tickets")
    capacity_is_custom: bool = Field(default=False, description="True when capacity is explicitly set")
    status: str = Field(default="draft", description="draft|live|started|ended|canceled")
    currency: str = Field(default="USD", description="ISO 4217 currency")
    listed: bool = Field(default=True, description="Whether the event is listed publicly")
    shareable: bool = Field(default=True, description="Whether the event may be shared")
    online_event: bool = Field(default=False, description="Whether this is an online event")
    tx_time_limit: int = Field(default=480, description="Transaction time limit in seconds")
    hide_start_date: bool = Field(default=False, description="Hide start date flag")
    hide_end_date: bool = Field(default=False, description="Hide end date flag")
    locale: str = Field(default="en_US", description="Locale")
    is_locked: bool = Field(default=False, description="Locked flag")
    privacy_setting: str = Field(default="unlocked", description="Privacy setting")
    is_series: bool = Field(default=False, description="Whether part of a series")
    is_series_parent: bool = Field(default=False, description="Whether a series parent")
    is_reserved_seating: bool = Field(default=False, description="Reserved seating flag")
    source: str = Field(default="create_2.0", description="Creation source")
    is_free: bool = Field(default=True, description="True when the event is free")
    version: str = Field(default="3.0.0", description="API version")
    logo_id: Optional[str] = Field(default=None, description="Optional logo asset ID")
    organizer_id: Optional[str] = Field(default=None, description="FK to Organizer")
    venue_id: Optional[str] = Field(default=None, description="FK to Venue")
    category_id: Optional[str] = Field(default=None, description="Optional Eventbrite category ID")
    subcategory_id: Optional[str] = Field(default=None, description="Optional Eventbrite subcategory ID")
    format_id: Optional[str] = Field(default=None, description="Optional Eventbrite format ID")
    resource_uri: str = Field(default="", description="Eventbrite-style resource URI")


class VenueAddress(BaseModel):
    """Address object for a City of Burbank venue."""

    address_1: str = Field(..., description="Street address line 1")
    address_2: str = Field(default="", description="Street address line 2")
    city: str = Field(default="Burbank", description="City")
    region: str = Field(default="CA", description="State/region")
    postal_code: str = Field(default="91504", description="Postal code")
    country: str = Field(default="US", description="Country")
    latitude: Optional[float] = Field(default=None, description="Latitude")
    longitude: Optional[float] = Field(default=None, description="Longitude")
    localized_address_display: Optional[str] = Field(default=None, description="Localized one-line address")
    localized_area_display: Optional[str] = Field(default=None, description="Localized area display")
    localized_multi_line_address_display: List[str] = Field(default=[], description="Localized multi-line address")


class Venue(BaseModel):
    """A reservable City of Burbank venue (Eventbrite Venue object + city rules)."""

    id: str = Field(..., description="Venue ID")
    name: str = Field(..., description="Venue name")
    age_restriction: str = Field(default="AGE_RESTRICTION_ALL_AGES", description="Age restriction")
    capacity: Optional[int] = Field(default=None, ge=0, description="Max occupancy")
    address: VenueAddress = Field(..., description="Address object")
    resource_uri: str = Field(default="", description="Venue resource URI")
    reservation_window_days_max: int = Field(default=90, description="City rule: bookings no earlier than 3 months ahead")
    reservation_window_days_min: int = Field(default=10, description="City rule: bookings no later than 10 business days before")
    permit_block_hours: int = Field(default=4, description="Allowed reservation block hours (4 park, 2 facility)")
    insurance_required: bool = Field(default=True, description="General liability insurance required")


class Logo(BaseModel):
    """Optional organizer logo object."""

    id: Optional[str] = Field(default=None, description="Logo asset ID")
    url: Optional[str] = Field(default=None, description="Logo URL")


class Organizer(BaseModel):
    """The event organizer (Eventbrite Organizer object)."""

    id: str = Field(..., description="Organizer ID")
    name: str = Field(..., description="Organizer name")
    description: str = Field(default="", description="Description")
    logo: Optional[Logo] = Field(default=None, description="Logo object")
    url: str = Field(default="", description="Organizer URL")
    num_past_events: int = Field(default=0, ge=0, description="Count of past events")
    num_future_events: int = Field(default=0, ge=0, description="Count of future events")
    resource_uri: str = Field(default="", description="Organizer resource URI")


class TicketVariant(BaseModel):
    """A ticket class variant."""

    id: Optional[str] = Field(default=None, description="Variant ID")
    name: Optional[str] = Field(default=None, description="Variant name")
    value: Optional[str] = Field(default=None, description="Variant value")


class TicketClass(BaseModel):
    """A ticket class (Eventbrite Ticket Class object)."""

    id: str = Field(..., description="Ticket class ID")
    event_id: str = Field(..., description="FK to Event")
    name: str = Field(..., description="Ticket class name")
    description: Optional[str] = Field(default=None, description="Description")
    donation: bool = Field(default=False, description="True if a donation ticket")
    free: bool = Field(default=False, description="True for free tickets")
    minimum_quantity: int = Field(default=1, ge=0, description="Minimum tickets per order")
    maximum_quantity: Optional[int] = Field(default=None, ge=0, description="Maximum total quantity")
    maximum_quantity_per_order: int = Field(default=10, ge=1, description="Maximum per order")
    maximum_quantity_per_order_without_pending: Optional[int] = Field(default=None, ge=0, description="Maximum per order without pending")
    on_sale_status: str = Field(default="AVAILABLE", description="AVAILABLE while on sale")
    quantity_total: int = Field(default=0, ge=0, description="Total tickets in the class")
    quantity_sold: int = Field(default=0, ge=0, description="Tickets sold")
    sales_start: Optional[DateTimeTZ] = Field(default=None, description="Sales open time")
    sales_end: Optional[DateTimeTZ] = Field(default=None, description="Sales close time")
    hidden: bool = Field(default=False, description="Hidden flag")
    include_fee: bool = Field(default=False, description="Include fee flag")
    split_fee: bool = Field(default=False, description="Split fee flag")
    hide_description: bool = Field(default=False, description="Hide description flag")
    auto_hide: bool = Field(default=False, description="Auto-hide flag")
    variants: List[TicketVariant] = Field(default=[], description="Ticket variants")
    has_pdf_ticket: bool = Field(default=True, description="Whether PDF tickets are available")
    sales_channels: List[str] = Field(default=["online", "atd"], description="Sales channels")
    delivery_methods: List[str] = Field(default=["electronic"], description="Delivery methods")
    resource_uri: str = Field(default="", description="Ticket class resource URI")
    variant_id: Optional[str] = Field(default=None, description="Variant ID or null")


class AgendaItem(BaseModel):
    """A program segment (candle lighting, performance, marketplace, ...)."""

    id: str = Field(..., description="Agenda item ID")
    event_id: str = Field(..., description="FK to Event")
    title: str = Field(..., description="Segment title")
    segment_type: str = Field(..., description="Segment type enum")
    start: str = Field(..., description="Segment start local datetime")
    end: str = Field(..., description="Segment end local datetime")
    candle_principle: Optional[str] = Field(default=None, description="Nguzo Saba principle for candle_lighting")
    candles_lit: List[str] = Field(default=[], description="Candle IDs lit this night")
    performer_id: Optional[str] = Field(default=None, description="FK to Performer for performance segments")
    note: Optional[str] = Field(default=None, description="Optional note")
    sort_order: int = Field(default=0, description="Ordering by start time")


class Performer(BaseModel):
    """A performer/artist (Bandsintown ArtistData)."""

    id: int = Field(..., ge=0, description="Artist ID")
    name: str = Field(..., description="Artist name")
    url: str = Field(..., description="Bandsintown artist page URL")
    image_url: str = Field(..., description="Artist image URL")
    thumb_url: str = Field(..., description="Artist thumbnail URL")
    facebook_page_url: str = Field(..., description="Artist Facebook page URL")
    mbid: str = Field(..., description="MusicBrainz ID")
    tracker_count: int = Field(default=0, ge=0, description="Bandsintown tracker count")
    upcoming_event_count: int = Field(default=0, ge=0, description="Upcoming event count")


class Offer(BaseModel):
    """Bandsintown OfferData."""

    type: str = Field(default="Tickets", description="Offer type")
    url: str = Field(default="", description="Offer URL")
    status: str = Field(default="available", description="Offer status")


class BitVenue(BaseModel):
    """Bandsintown VenueData."""

    name: str = Field(default="", description="Venue name")
    latitude: Optional[str] = Field(default=None, description="Latitude as string")
    longitude: Optional[str] = Field(default=None, description="Longitude as string")
    city: str = Field(default="", description="City")
    region: str = Field(default="", description="Region")
    country: str = Field(default="", description="Country")


class PerformanceBooking(BaseModel):
    """A booked performance (Bandsintown EventData + Eventbrite lifecycle)."""

    id: str = Field(..., description="Booking/event ID")
    artist_id: str = Field(..., description="FK to Performer.id")
    url: str = Field(default="", description="Booking URL")
    on_sale_datetime: str = Field(default="", description="When tickets go on sale")
    datetime: str = Field(default="", description="Performance start")
    description: str = Field(default="", description="Performance description")
    venue: BitVenue = Field(default_factory=BitVenue, description="Bandsintown VenueData")
    offers: List[Offer] = Field(default=[], description="OfferData list")
    lineup: List[str] = Field(default=[], description="Lineup")
    fee: float = Field(default=0.0, ge=0, description="Contracted fee in USD")
    booking_status: str = Field(default="draft", description="draft|live|started|ended|canceled")


class VendorEnterprise(BaseModel):
    """A marketplace vendor (Open Food Network enterprise)."""

    id: int = Field(..., ge=0, description="Vendor enterprise ID")
    name: str = Field(..., description="Vendor name")
    description: str = Field(default="", description="Description")
    owner_email: str = Field(..., description="Primary owner email")
    contact: Optional[str] = Field(default=None, description="Contact name")
    address: str = Field(default="", description="Address")
    longitude: Optional[float] = Field(default=None, description="Longitude")
    latitude: Optional[float] = Field(default=None, description="Latitude")
    package: str = Field(default="producer", description="producer|hub")
    visible: bool = Field(default=False, description="Visible once approved")


class VendorContract(BaseModel):
    """An enterprise-to-enterprise permission contract (Open Food Network E2E)."""

    id: str = Field(..., description="Contract ID")
    vendor_id: int = Field(..., ge=0, description="FK to VendorEnterprise")
    marketplace_id: int = Field(..., ge=0, description="FK to the coordinating hub")
    permission: str = Field(..., description="E2E permission")
    granted_at: Optional[str] = Field(default=None, description="Permission grant timestamp")
    order_cycle_id: Optional[int] = Field(default=None, description="Set when scheduled into an order cycle")
    booth: Optional[str] = Field(default=None, description="Booth/space label")
    fee: float = Field(default=150.0, ge=0, description="Booth fee in USD")
    status: str = Field(default="submitted", description="submitted|approved|scheduled|active|closed|denied")


class IncomingEntry(BaseModel):
    """An incoming (supplier) entry in an order cycle."""

    enterprise_id: int = Field(..., ge=0, description="Supplier enterprise ID")
    products: List[str] = Field(default=[], description="Products supplied")


class OutgoingEntry(BaseModel):
    """An outgoing (distributor) entry in an order cycle."""

    enterprise_id: int = Field(..., ge=0, description="Distributor enterprise ID")
    products: List[str] = Field(default=[], description="Products distributed")


class EnterpriseFee(BaseModel):
    """An enterprise fee in an order cycle."""

    enterprise_id: int = Field(..., ge=0, description="Enterprise charging the fee")
    name: Optional[str] = Field(default=None, description="Fee name")
    amount: float = Field(default=0.0, ge=0, description="Fee amount")


class OrderCycle(BaseModel):
    """The vendor marketplace order cycle (Open Food Network)."""

    id: int = Field(..., ge=0, description="Order cycle ID")
    name: str = Field(..., description="Order cycle name")
    coordinator_enterprise_id: int = Field(..., ge=0, description="Coordinating hub; immutable")
    open_at: str = Field(..., description="Marketplace open datetime")
    close_at: str = Field(..., description="Marketplace close datetime")
    incoming: List[IncomingEntry] = Field(default=[], description="Supplier list")
    outgoing: List[OutgoingEntry] = Field(default=[], description="Distributor list")
    enterprise_fees: List[EnterpriseFee] = Field(default=[], description="Enterprise fees")
    tags: List[str] = Field(default=[], description="Tags")
    status: str = Field(default="upcoming", description="upcoming|open|closed")


class Permit(BaseModel):
    """A City of Burbank special-event permit."""

    id: str = Field(..., description="Permit ID")
    event_id: str = Field(..., description="FK to Event")
    permit_type: str = Field(..., description="special_event_intake|park_facility|street_use|fire_safety")
    status: str = Field(default="submitted", description="submitted|under_review|approved|issued|denied|expired")
    submitted_at: str = Field(default="", description="Submission timestamp")
    decision_at: Optional[str] = Field(default=None, description="Decision timestamp")
    size_class: str = Field(default="small", description="small|medium|large")
    expected_attendees: int = Field(default=0, ge=0, description="Planned attendance")
    layout_submitted: bool = Field(default=False, description="Event layout submitted")
    traffic_plan_required: bool = Field(default=False, description="Traffic plan required")
    fee: float = Field(default=0.0, ge=0, description="Permit fee in USD")
    fee_paid: bool = Field(default=False, description="Fee paid flag")
    insurance_required: bool = Field(default=True, description="General liability required")
    valid_from: Optional[str] = Field(default=None, description="Validity start")
    valid_to: Optional[str] = Field(default=None, description="Validity end")
    notes: str = Field(default="", description="Notes")


class Organization(BaseModel):
    """Organization object for a volunteer opportunity."""

    id: Optional[str] = Field(default=None, description="Organization ID")
    name: str = Field(default="", description="Organization name")


class VolunteerOpportunity(BaseModel):
    """A volunteer opportunity (VolunteerMatch Open Network)."""

    id: str = Field(..., description="Opportunity ID")
    title: str = Field(..., description="Opportunity title")
    description: str = Field(default="", description="Description")
    organization: Organization = Field(default_factory=Organization, description="Organization object")
    location: str = Field(default="1515 N. Glenoaks Blvd, Burbank", description="Location")
    volunteers_needed: int = Field(default=0, ge=0, description="Capacity for connections")
    start_datetime: str = Field(default="", description="Shift start")
    end_datetime: str = Field(default="", description="Shift end")
    deadline: str = Field(default="", description="Sign-up deadline")
    status: str = Field(default="open", description="Opportunity status")


class VolunteerConnection(BaseModel):
    """A volunteer sign-up connection (VolunteerMatch createConnection)."""

    id: str = Field(..., description="Connection ID")
    volunteer_id: str = Field(..., description="Volunteer member ID")
    opportunity_id: str = Field(..., description="FK to VolunteerOpportunity")
    role: Optional[str] = Field(default=None, description="Role")
    status: str = Field(default="pending", description="pending|approved|declined")
    created_at: str = Field(default="", description="Creation timestamp")
    decided_at: Optional[str] = Field(default=None, description="Decision timestamp")
    checked_in: bool = Field(default=False, description="Check-in flag")


class Counters(BaseModel):
    """Deterministic ID counters for generated resources."""

    event_seq: int = Field(default=0, ge=0, description="Event ID counter")
    ticket_class_seq: int = Field(default=0, ge=0, description="Ticket class ID counter")
    agenda_seq: int = Field(default=0, ge=0, description="Agenda item ID counter")
    booking_seq: int = Field(default=0, ge=0, description="Booking ID counter")
    venue_seq: int = Field(default=0, ge=0, description="Venue ID counter")
    vendor_seq: int = Field(default=0, ge=0, description="Vendor enterprise ID counter")
    contract_seq: int = Field(default=0, ge=0, description="Contract ID counter")
    order_cycle_seq: int = Field(default=0, ge=0, description="Order cycle ID counter")
    permit_seq: int = Field(default=0, ge=0, description="Permit ID counter")
    opportunity_seq: int = Field(default=0, ge=0, description="Opportunity ID counter")
    connection_seq: int = Field(default=0, ge=0, description="Connection ID counter")


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------

def _seed_venues() -> Dict[str, Venue]:
    """Build the seeded City of Burbank park/facility venues."""

    def make(vid: str, name: str, addr1: str, city: str, postal: str, block: int,
             cap: Optional[int] = None, lat: Optional[float] = None, lon: Optional[float] = None) -> Venue:
        return Venue(
            id=vid,
            name=name,
            capacity=cap,
            address=VenueAddress(
                address_1=addr1,
                address_2="",
                city=city,
                region="CA",
                postal_code=postal,
                country="US",
                latitude=lat,
                longitude=lon,
                localized_address_display=f"{addr1}, {city}, CA {postal}",
                localized_area_display=f"{city}, CA {postal}",
                localized_multi_line_address_display=[addr1, f"{city}, CA {postal}"],
            ),
            resource_uri=f"https://www.eventbriteapi.com/v3/venues/{vid}/",
            permit_block_hours=block,
            insurance_required=True,
        )

    return {
        "3003": make("3003", "McCambridge Recreation Center", "1515 N. Glenoaks Boulevard", "Burbank", "91504", 2, cap=200, lat=34.1932, lon=-118.3207),
        "3004": make("3004", "McCambridge Park", "1515 N. Glenoaks Boulevard", "Burbank", "91504", 4),
        "3005": make("3005", "Olive Recreation Center", "1111 W. Olive Ave", "Burbank", "91506", 2, cap=150),
        "3006": make("3006", "George Izay Park", "1111 W. Olive Ave", "Burbank", "91506", 4),
        "3007": make("3007", "Johnny Carson Park", "400 S. Bob Hope Dr", "Burbank", "91505", 4),
        "3008": make("3008", "Mountain View Park", "1401 W. Riverside Dr", "Burbank", "91506", 4),
        "3009": make("3009", "Verdugo Park", "3201 W. Verdugo Ave", "Burbank", "91505", 4),
        "3010": make("3010", "Stough Canyon Park", "1335 Lockheed View Dr", "Burbank", "91504", 4),
        "3011": make("3011", "Robert R. Ovrom Park", "601 S. San Fernando Blvd", "Burbank", "91502", 4),
        "3012": make("3012", "Ralph Foy Park", "3211 W. Victory Blvd", "Burbank", "91505", 4),
        "3013": make("3013", "Brace Canyon Park", "2901 Haven Way", "Burbank", "91504", 4),
        "3014": make("3014", "Larry L. Maxam Memorial Park", "3715 Pacific Ave", "Burbank", "91505", 4),
        "3015": make("3015", "Robert E. Gross Park", "2800 W. Empire Ave", "Burbank", "91504", 4),
    }


def _seed_organizers() -> Dict[str, Organizer]:
    """Build the seeded organizer record."""
    return {
        "6746731831": Organizer(
            id="6746731831",
            name="Burbank Community Kwanzaa Committee",
            description="Community organizer of the Burbank Community Kwanzaa Celebration.",
            url="https://burbankkwanzaa2026.eventbrite.com",
            num_past_events=0,
            num_future_events=1,
            resource_uri="https://www.eventbriteapi.com/v3/organizers/6746731831/",
        )
    }


def _seed_performers() -> Dict[str, Performer]:
    """Build the seeded performer catalog (Bandsintown ArtistData shape)."""
    return {
        "510": Performer(
            id=510,
            name="Billy Childs",
            url="http://www.bandsintown.com/BillyChilds?came_from=67",
            image_url="https://s3.amazonaws.com/bit-photos/large/7481529.jpeg",
            thumb_url="https://s3.amazonaws.com/bit-photos/thumb/7481529.jpeg",
            facebook_page_url="https://www.facebook.com/billychilds",
            mbid="0ab49580-c84f-44d4-875f-d83760ea2cfe",
            tracker_count=3421,
            upcoming_event_count=4,
        ),
        "604": Performer(
            id=604,
            name="Dee Dee McNeil",
            url="http://www.bandsintown.com/DeeDeeMcNeil?came_from=67",
            image_url="https://s3.amazonaws.com/bit-photos/large/7481530.jpeg",
            thumb_url="https://s3.amazonaws.com/bit-photos/thumb/7481530.jpeg",
            facebook_page_url="https://www.facebook.com/deedeemcneil",
            mbid="8d9e04c1-2f2b-4e26-9e5a-1d3f5b1f6f44",
            tracker_count=1204,
            upcoming_event_count=2,
        ),
        "771": Performer(
            id=771,
            name="Aja Monet",
            url="http://www.bandsintown.com/AjaMonet?came_from=67",
            image_url="https://s3.amazonaws.com/bit-photos/large/7481531.jpeg",
            thumb_url="https://s3.amazonaws.com/bit-photos/thumb/7481531.jpeg",
            facebook_page_url="https://www.facebook.com/ajamonet",
            mbid="5e6f8a2b-3c4d-4e5f-9a8b-7c6d5e4f3a2b",
            tracker_count=890,
            upcoming_event_count=3,
        ),
        "882": Performer(
            id=882,
            name="Lula Washington Dance Theatre",
            url="http://www.bandsintown.com/LulaWashingtonDanceTheatre?came_from=67",
            image_url="https://s3.amazonaws.com/bit-photos/large/7481532.jpeg",
            thumb_url="https://s3.amazonaws.com/bit-photos/thumb/7481532.jpeg",
            facebook_page_url="https://www.facebook.com/lulawashingtondance",
            mbid="a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d",
            tracker_count=2010,
            upcoming_event_count=5,
        ),
    }


def _seed_members() -> List[str]:
    """Build the seeded VolunteerMatch member records."""
    return [f"vol_{10239 + i}" for i in range(40)]


class KwanzaaCelebrationState(BaseModel):
    """Top-level scenario model holding the complete state of the environment."""

    current_time: str = Field(default="2026-09-01T12:00:00Z", description="Environment's deterministic 'now'")
    coordinator_enterprise_id: int = Field(default=2093846, description="Hub enterprise id for the vendor marketplace")
    coordinator_name: str = Field(default="Burbank Community Kwanzaa Committee", description="Coordinating hub name")
    spree_token: str = Field(default="burbank-kwanzaa-spree-token", description="Valid X-Spree-Token for vendor API calls")
    events: Dict[str, Event] = Field(default={}, description="Events by ID")
    venues: Dict[str, Venue] = Field(default_factory=_seed_venues, description="City of Burbank venues by ID")
    organizers: Dict[str, Organizer] = Field(default_factory=_seed_organizers, description="Organizers by ID")
    performers: Dict[str, Performer] = Field(default_factory=_seed_performers, description="Performer catalog by string ID")
    ticket_classes: Dict[str, TicketClass] = Field(default={}, description="Ticket classes by ID")
    agenda_items: Dict[str, AgendaItem] = Field(default={}, description="Agenda items by ID")
    performance_bookings: Dict[str, PerformanceBooking] = Field(default={}, description="Performance bookings by ID")
    vendor_enterprises: Dict[int, VendorEnterprise] = Field(default={}, description="Vendor enterprises by ID")
    vendor_contracts: Dict[str, VendorContract] = Field(default={}, description="Vendor contracts by ID")
    order_cycles: Dict[int, OrderCycle] = Field(default={}, description="Order cycles by ID")
    permits: Dict[str, Permit] = Field(default={}, description="Permits by ID")
    volunteer_opportunities: Dict[str, VolunteerOpportunity] = Field(default={}, description="Volunteer opportunities by ID")
    volunteer_connections: Dict[str, VolunteerConnection] = Field(default={}, description="Volunteer connections by ID")
    volunteer_members: List[str] = Field(default_factory=_seed_members, description="Known VolunteerMatch member records")
    counters: Counters = Field(default_factory=Counters, description="Deterministic ID counters")


DATABASE_SCHEMA = [
    LocalizedText,
    DateTimeTZ,
    Event,
    VenueAddress,
    Venue,
    Logo,
    Organizer,
    TicketVariant,
    TicketClass,
    AgendaItem,
    Performer,
    Offer,
    BitVenue,
    PerformanceBooking,
    VendorEnterprise,
    VendorContract,
    IncomingEntry,
    OutgoingEntry,
    EnterpriseFee,
    OrderCycle,
    Permit,
    Organization,
    VolunteerOpportunity,
    VolunteerConnection,
    Counters,
    KwanzaaCelebrationState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class KwanzaaCelebrationOps:
    """Event-operations environment for the Burbank Community Kwanzaa Celebration."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = KwanzaaCelebrationState(**config)

    @staticmethod
    def _err(status_code: int, message: str) -> dict:
        """Return an HTTP-style error envelope."""
        return {"error": {"status_code": status_code, "message": message}}

    def _primary_event(self) -> Optional[Event]:
        """Return the first created event (the celebration)."""
        if not self.config.events:
            return None
        return self.config.events[sorted(self.config.events.keys())[0]]

    @staticmethod
    def _tc_sort_key(tc: TicketClass):
        """Sort ticket classes by numeric sequence, falling back to id."""
        try:
            return (int(tc.id.split("_")[1]), tc.id)
        except (IndexError, ValueError):
            return (0, tc.id)

    def _ticket_classes_for(self, event_id: str) -> List[TicketClass]:
        """Return an event's ticket classes sorted by numeric sequence."""
        return sorted(
            [tc for tc in self.config.ticket_classes.values() if tc.event_id == event_id],
            key=self._tc_sort_key,
        )

    @staticmethod
    def _ticket_available(tc: TicketClass, now: dt_datetime) -> bool:
        """Whether a ticket class currently has available tickets."""
        if tc.quantity_sold >= tc.quantity_total:
            return False
        if tc.sales_start is not None:
            if now < _to_utc(tc.sales_start.utc):
                return False
        if tc.sales_end is not None:
            if now > _to_utc(tc.sales_end.utc):
                return False
        return True

    def _availability_for(self, event_id: str) -> dict:
        """Compute the Eventbrite ticket_availability expansion for an event."""
        event = self.config.events[event_id]
        classes = self._ticket_classes_for(event_id)
        now = _to_utc(self.config.current_time)
        has_available = any(self._ticket_available(tc, now) for tc in classes)
        sold_out = bool(classes) and all(tc.quantity_sold >= tc.quantity_total for tc in classes)
        starts = [tc.sales_start for tc in classes if tc.sales_start is not None]
        if starts:
            earliest = min(starts, key=lambda s: _to_utc(s.utc))
            start_sales_date = earliest.model_dump()
        else:
            start_sales_date = event.start.model_dump()
        return {
            "has_available_tickets": has_available,
            "minimum_ticket_price": {"currency": "USD", "value": 0, "major_value": "0.00", "display": "0.00 USD"},
            "maximum_ticket_price": {"currency": "USD", "value": 0, "major_value": "0.00", "display": "0.00 USD"},
            "is_sold_out": sold_out,
            "start_sales_date": start_sales_date,
        }

    @staticmethod
    def _build_datetime_tz(value: Optional[str], timezone: str = "America/Los_Angeles") -> Optional[DateTimeTZ]:
        """Build a DateTimeTZ from a string (naive treated as LA local)."""
        if value is None:
            return None
        s = value.strip()
        has_tz = s.endswith("Z") or s.endswith("z") or ("+" in s[10:]) or ("-" in s[10:])
        if has_tz:
            utc_str = _normalize_utc(s)
            local = _utc_to_local(utc_str, timezone)
        else:
            local = s
            utc_str = _local_to_utc(local, timezone)
        return DateTimeTZ(timezone=timezone, local=local, utc=utc_str)

    @staticmethod
    def _size_class(attendees: int) -> str:
        """Derive the City of Burbank size class from expected attendees."""
        if attendees <= 100:
            return "small"
        if attendees <= 500:
            return "medium"
        return "large"

    def _validate_agenda_item(self, item: AgendaItem, event: Event) -> Optional[dict]:
        """Validate agenda rules; mutates candles_lit for candle_lighting items."""
        if item.segment_type not in SEGMENT_TYPES:
            return self._err(400, "invalid segment type")
        try:
            start_dt = _to_local_naive(item.start)
            end_dt = _to_local_naive(item.end)
        except ValueError:
            return self._err(400, "invalid segment start or end")
        event_start_dt = _to_local_naive(event.start.local)
        event_end_dt = _to_local_naive(event.end.local)
        if end_dt <= start_dt:
            return self._err(409, "agenda item end must be after start")
        if start_dt < event_start_dt or end_dt > event_end_dt:
            return self._err(409, "agenda item must be within the event window")
        if item.segment_type == "candle_lighting":
            event_date = item.start[:10]
            plan = CANDLE_PLAN.get(event_date)
            if plan is None:
                return self._err(400, "no candle lighting plan for event date")
            if item.candle_principle != plan["principle"]:
                return self._err(400, f"invalid candle principle for {event_date}; expected {plan['principle']}")
            item.candles_lit = list(plan["candles_lit"])
        if item.segment_type == "performance":
            if not item.performer_id:
                return self._err(400, "performance segment requires performer_id")
        if item.segment_type == "community_meal":
            if "karamu" in (item.title or "").lower():
                return self._err(400, "Karamu belongs to Dec 31; use a community dinner title")
        return None

    # ------------------------------------------------------------------
    # Core event tools (Eventbrite v3)
    # ------------------------------------------------------------------

    @tool
    def create_event(self, organization_id: str, name_html: str, description_html: Optional[str] = None,
                     start_timezone: str = "America/Los_Angeles", start_utc: str = "",
                     end_timezone: str = "America/Los_Angeles", end_utc: str = "",
                     currency: str = "USD", venue_id: Optional[str] = None,
                     organizer_id: Optional[str] = None, category_id: Optional[str] = None,
                     format_id: Optional[str] = None, capacity: Optional[int] = None,
                     online_event: bool = False) -> dict:
        """Create a new draft Kwanzaa celebration event.

        Args:
            organization_id: Organization ID that owns the event.
            name_html: Event title in HTML form.
            description_html: Long description in HTML form.
            start_timezone: Start timezone (default America/Los_Angeles).
            start_utc: Start UTC datetime; must be in the future.
            end_timezone: End timezone.
            end_utc: End UTC datetime; must be after start.
            currency: ISO 4217 currency (default USD).
            venue_id: Optional FK to an existing Venue.
            organizer_id: Optional FK to an existing Organizer.
            category_id: Optional Eventbrite category ID.
            format_id: Optional Eventbrite format ID.
            capacity: Optional max ticket capacity.
            online_event: Whether the event is online.

        Returns:
            The created Event object.
        """
        if not organization_id or not name_html or not start_utc or not end_utc:
            return self._err(400, "invalid event parameters")
        try:
            start_utc_dt = _to_utc(start_utc)
            end_utc_dt = _to_utc(end_utc)
        except ValueError:
            return self._err(400, "invalid event parameters")
        now = _to_utc(self.config.current_time)
        if start_utc_dt <= now:
            return self._err(400, "event start must be in the future")
        if end_utc_dt <= start_utc_dt:
            return self._err(400, "event end must be after start")
        if venue_id is not None and venue_id not in self.config.venues:
            return self._err(404, "venue not found")
        if organizer_id is not None and organizer_id not in self.config.organizers:
            return self._err(404, "organizer not found")
        if capacity is not None and capacity < 0:
            return self._err(400, "invalid event parameters")
        seq = self.config.counters.event_seq
        self.config.counters.event_seq += 1
        event_id = str(32650940000 + seq)
        event = Event(
            id=event_id,
            name=LocalizedText(html=name_html, text=_html_to_text(name_html)),
            description=LocalizedText(html=description_html, text=_html_to_text(description_html))
            if description_html else None,
            url=f"https://www.eventbrite.com/e/burbank-community-kwanzaa-celebration-tickets-{event_id}",
            start=DateTimeTZ(
                timezone=start_timezone,
                local=_utc_to_local(start_utc, start_timezone),
                utc=_normalize_utc(start_utc),
            ),
            end=DateTimeTZ(
                timezone=end_timezone,
                local=_utc_to_local(end_utc, end_timezone),
                utc=_normalize_utc(end_utc),
            ),
            created=self.config.current_time,
            changed=self.config.current_time,
            capacity=capacity,
            capacity_is_custom=capacity is not None,
            status="draft",
            currency=currency,
            online_event=online_event,
            organizer_id=organizer_id,
            venue_id=venue_id,
            category_id=category_id,
            format_id=format_id,
            resource_uri=f"https://www.eventbriteapi.com/v3/events/{event_id}/",
        )
        self.config.events[event_id] = event
        return event.model_dump()

    @tool
    def get_event(self, event_id: str, expand: Optional[list] = None) -> dict:
        """Fetch an event with optional expansions.

        Args:
            event_id: Event ID to fetch.
            expand: Optional list of expansions (venue, organizer, category, ticket_classes, ticket_availability).

        Returns:
            The Event object with requested expansions inline.
        """
        event = self.config.events.get(event_id)
        if event is None:
            return self._err(404, "event not found")
        if isinstance(expand, str):
            expands = [expand]
        else:
            expands = expand or []
        d = event.model_dump()
        if "venue" in expands and event.venue_id and event.venue_id in self.config.venues:
            d["venue"] = self.config.venues[event.venue_id].model_dump()
        if "organizer" in expands and event.organizer_id and event.organizer_id in self.config.organizers:
            d["organizer"] = self.config.organizers[event.organizer_id].model_dump()
        if "category" in expands and event.category_id:
            d["category"] = {"id": event.category_id, "name": CATEGORY_NAMES.get(event.category_id, "Category")}
        if "ticket_classes" in expands:
            d["ticket_classes"] = [tc.model_dump() for tc in self._ticket_classes_for(event_id)]
        if "ticket_availability" in expands:
            d["ticket_availability"] = self._availability_for(event_id)
        return d

    @tool
    def list_events(self, organization_id: Optional[str] = None, status: Optional[str] = None,
                    time_filter: Optional[str] = None, page: int = 1) -> dict:
        """List events with optional status and time filters.

        Args:
            organization_id: Organization ID filter.
            status: Optional status filter (draft, live, started, ended, canceled).
            time_filter: Optional past, current_future, or all.
            page: Page number (default 1).

        Returns:
            Dictionary with events and pagination.
        """
        if status is not None and status not in EVENT_STATUSES:
            return self._err(400, "invalid status filter")
        if time_filter is not None and time_filter not in ("past", "current_future", "all"):
            return self._err(400, "invalid time_filter")
        now = _to_utc(self.config.current_time)
        events = []
        for eid in sorted(self.config.events.keys()):
            event = self.config.events[eid]
            if status and event.status != status:
                continue
            if time_filter == "past":
                if _to_utc(event.end.utc) >= now:
                    continue
            elif time_filter == "current_future":
                if _to_utc(event.end.utc) < now:
                    continue
            events.append(event.model_dump())
        page = page if page and page > 0 else 1
        page_size = 10
        total = len(events)
        start = (page - 1) * page_size
        slice_events = events[start:start + page_size]
        page_count = math.ceil(total / page_size) if total else 0
        return {
            "events": slice_events,
            "pagination": {
                "page_number": page,
                "page_size": page_size,
                "page_count": page_count,
                "total_count": total,
            },
        }

    @tool
    def update_event(self, event_id: str, name_html: Optional[str] = None,
                     description_html: Optional[str] = None, capacity: Optional[int] = None,
                     category_id: Optional[str] = None, subcategory_id: Optional[str] = None,
                     format_id: Optional[str] = None, venue_id: Optional[str] = None,
                     organizer_id: Optional[str] = None, start_utc: Optional[str] = None,
                     end_utc: Optional[str] = None, online_event: Optional[bool] = None,
                     is_free: Optional[bool] = None, listed: Optional[bool] = None,
                     shareable: Optional[bool] = None) -> dict:
        """Update fields of an existing event.

        Args:
            event_id: Event to update.
            name_html: New title HTML.
            description_html: New description HTML.
            capacity: New capacity.
            category_id: New category ID.
            subcategory_id: New subcategory ID.
            format_id: New format ID.
            venue_id: New venue ID.
            organizer_id: New organizer ID.
            start_utc: New start UTC datetime.
            end_utc: New end UTC datetime.
            online_event: New online flag.
            is_free: New free flag.
            listed: New listed flag.
            shareable: New shareable flag.

        Returns:
            The updated Event object.
        """
        event = self.config.events.get(event_id)
        if event is None:
            return self._err(404, "event not found")
        if venue_id is not None and venue_id not in self.config.venues:
            return self._err(404, "venue not found")
        if organizer_id is not None and organizer_id not in self.config.organizers:
            return self._err(404, "organizer not found")
        new_start_utc = start_utc if start_utc is not None else event.start.utc
        new_end_utc = end_utc if end_utc is not None else event.end.utc
        try:
            start_dt = _to_utc(new_start_utc)
            end_dt = _to_utc(new_end_utc)
        except ValueError:
            return self._err(400, "invalid event parameters")
        now = _to_utc(self.config.current_time)
        if start_dt <= now:
            return self._err(400, "event start must be in the future")
        if end_dt <= start_dt:
            return self._err(400, "event end must be after start")
        if capacity is not None and capacity < 0:
            return self._err(400, "invalid event parameters")
        if name_html is not None:
            event.name = LocalizedText(html=name_html, text=_html_to_text(name_html))
        if description_html is not None:
            event.description = LocalizedText(html=description_html, text=_html_to_text(description_html))
        if capacity is not None:
            event.capacity = capacity
            event.capacity_is_custom = True
        if category_id is not None:
            event.category_id = category_id
        if subcategory_id is not None:
            event.subcategory_id = subcategory_id
        if format_id is not None:
            event.format_id = format_id
        if venue_id is not None:
            event.venue_id = venue_id
        if organizer_id is not None:
            event.organizer_id = organizer_id
        if start_utc is not None:
            event.start = DateTimeTZ(
                timezone=event.start.timezone,
                local=_utc_to_local(start_utc, event.start.timezone),
                utc=_normalize_utc(start_utc),
            )
        if end_utc is not None:
            event.end = DateTimeTZ(
                timezone=event.end.timezone,
                local=_utc_to_local(end_utc, event.end.timezone),
                utc=_normalize_utc(end_utc),
            )
        if online_event is not None:
            event.online_event = online_event
        if is_free is not None:
            event.is_free = is_free
        if listed is not None:
            event.listed = listed
        if shareable is not None:
            event.shareable = shareable
        event.changed = self.config.current_time
        return event.model_dump()

    @tool
    def publish_event(self, event_id: str) -> dict:
        """Publish a draft event to live.

        Args:
            event_id: Event to publish.

        Returns:
            Dictionary with the event id and live status.
        """
        event = self.config.events.get(event_id)
        if event is None:
            return self._err(404, "event not found")
        if event.status != "draft":
            return self._err(409, "event cannot be published from its current status")
        if not self._ticket_classes_for(event_id):
            return self._err(409, "publish requires at least one ticket class: event.tickets.N.name")
        event.status = "live"
        event.changed = self.config.current_time
        return {"id": event.id, "status": event.status}

    @tool
    def cancel_event(self, event_id: str) -> dict:
        """Cancel a draft or live event.

        Args:
            event_id: Event to cancel.

        Returns:
            Dictionary with the event id and canceled status.
        """
        event = self.config.events.get(event_id)
        if event is None:
            return self._err(404, "event not found")
        if event.status not in ("draft", "live"):
            return self._err(409, "event cannot be canceled from its current status")
        event.status = "canceled"
        event.changed = self.config.current_time
        return {"id": event.id, "status": event.status}

    @tool
    def create_ticket_class(self, event_id: str, name: str, free: bool = False,
                            donation: bool = False, quantity_total: Optional[int] = None,
                            sales_start: Optional[str] = None, sales_end: Optional[str] = None,
                            maximum_quantity_per_order: int = 10) -> dict:
        """Create a ticket class for an event.

        Args:
            event_id: Event to add the ticket class to.
            name: Ticket class name.
            free: True for free tickets.
            donation: True if a donation ticket.
            quantity_total: Total tickets in the class.
            sales_start: Sales open datetime (naive treated as LA local).
            sales_end: Sales close datetime.
            maximum_quantity_per_order: Maximum tickets per order.

        Returns:
            The created TicketClass.
        """
        event = self.config.events.get(event_id)
        if event is None:
            return self._err(400, "invalid ticket class parameters: unknown event")
        if not name or (quantity_total is not None and quantity_total < 1) or maximum_quantity_per_order < 1:
            return self._err(400, "invalid ticket class parameters")
        start_dt = self._build_datetime_tz(sales_start) if sales_start is not None else self._build_datetime_tz(self.config.current_time)
        end_dt = self._build_datetime_tz(sales_end) if sales_end is not None else event.end
        if start_dt is not None and end_dt is not None and _to_utc(end_dt.utc) <= _to_utc(start_dt.utc):
            return self._err(400, "invalid ticket class parameters")
        seq = self.config.counters.ticket_class_seq
        self.config.counters.ticket_class_seq += 1
        tc_id = f"tc_{seq}"
        qty_total = quantity_total if quantity_total is not None else (event.capacity if event.capacity else 100)
        tc = TicketClass(
            id=tc_id,
            event_id=event_id,
            name=name,
            free=free,
            donation=donation,
            quantity_total=qty_total,
            quantity_sold=0,
            maximum_quantity_per_order=maximum_quantity_per_order,
            sales_start=start_dt,
            sales_end=end_dt,
            resource_uri=f"https://www.eventbriteapi.com/v3/events/{event_id}/ticket_classes/{tc_id}/",
        )
        now = _to_utc(self.config.current_time)
        if self._ticket_available(tc, now):
            tc.on_sale_status = "AVAILABLE"
        elif tc.quantity_sold >= tc.quantity_total:
            tc.on_sale_status = "SOLD_OUT"
        else:
            tc.on_sale_status = "UNAVAILABLE"
        self.config.ticket_classes[tc_id] = tc
        return tc.model_dump()

    @tool
    def list_ticket_classes(self, event_id: str) -> dict:
        """List ticket classes for an event.

        Args:
            event_id: Event to inspect.

        Returns:
            Dictionary with the ticket_classes list.
        """
        if event_id not in self.config.events:
            return self._err(404, "event not found")
        return {"ticket_classes": [tc.model_dump() for tc in self._ticket_classes_for(event_id)]}

    @tool
    def get_ticket_availability(self, event_id: str) -> dict:
        """Return the ticket_availability expansion for an event.

        Args:
            event_id: Event to inspect.

        Returns:
            Dictionary with ticket_availability.
        """
        if event_id not in self.config.events:
            return self._err(404, "event not found")
        return {"ticket_availability": self._availability_for(event_id)}

    @tool
    def create_venue(self, name: str, capacity: Optional[int] = None,
                     age_restriction: str = "AGE_RESTRICTION_ALL_AGES", address_1: str = "",
                     address_2: str = "", city: str = "Burbank", region: str = "CA",
                     postal_code: str = "91504", country: str = "US",
                     latitude: Optional[float] = None, longitude: Optional[float] = None,
                     permit_block_hours: int = 4, insurance_required: bool = True) -> dict:
        """Create a new venue.

        Args:
            name: Venue name.
            capacity: Max occupancy.
            age_restriction: Age restriction value.
            address_1: Street address line 1.
            address_2: Street address line 2.
            city: City.
            region: State/region.
            postal_code: Postal code.
            country: Country.
            latitude: Latitude.
            longitude: Longitude.
            permit_block_hours: Allowed reservation block hours.
            insurance_required: Whether insurance is required.

        Returns:
            The created Venue.
        """
        if not name or not address_1:
            return self._err(400, "invalid venue parameters")
        seq = self.config.counters.venue_seq
        self.config.counters.venue_seq += 1
        vid = str(4000 + seq)
        addr_lines = [address_1]
        if address_2:
            addr_lines.append(address_2)
        addr_lines.append(f"{city}, {region} {postal_code}")
        venue = Venue(
            id=vid,
            name=name,
            age_restriction=age_restriction,
            capacity=capacity,
            address=VenueAddress(
                address_1=address_1,
                address_2=address_2,
                city=city,
                region=region,
                postal_code=postal_code,
                country=country,
                latitude=latitude,
                longitude=longitude,
                localized_address_display=f"{address_1}, {city}, {region} {postal_code}",
                localized_area_display=f"{city}, {region} {postal_code}",
                localized_multi_line_address_display=addr_lines,
            ),
            resource_uri=f"https://www.eventbriteapi.com/v3/venues/{vid}/",
            permit_block_hours=permit_block_hours,
            insurance_required=insurance_required,
        )
        self.config.venues[vid] = venue
        return venue.model_dump()

    @tool
    def list_venues(self) -> dict:
        """List the seeded City of Burbank venues.

        Returns:
            Dictionary with the venues list.
        """
        return {"venues": [self.config.venues[vid].model_dump() for vid in sorted(self.config.venues.keys())]}

    # ------------------------------------------------------------------
    # Agenda / candle-lighting tools
    # ------------------------------------------------------------------

    @tool
    def add_agenda_item(self, event_id: str, title: str, segment_type: str, start: str,
                        end: str, candle_principle: Optional[str] = None,
                        performer_id: Optional[str] = None, note: Optional[str] = None) -> dict:
        """Append an agenda item to the event program.

        Args:
            event_id: Event whose agenda receives the item.
            title: Segment title.
            segment_type: Segment type enum.
            start: Segment start local datetime.
            end: Segment end local datetime.
            candle_principle: Required for candle_lighting segments.
            performer_id: Required for performance segments.
            note: Optional note.

        Returns:
            The created AgendaItem.
        """
        event = self.config.events.get(event_id)
        if event is None:
            return self._err(404, "event not found")
        if not title:
            return self._err(400, "invalid agenda item parameters")
        seq = self.config.counters.agenda_seq
        item = AgendaItem(
            id=f"ag_{seq}",
            event_id=event_id,
            title=title,
            segment_type=segment_type,
            start=start,
            end=end,
            candle_principle=candle_principle,
            performer_id=performer_id,
            note=note,
            sort_order=seq,
        )
        err = self._validate_agenda_item(item, event)
        if err is not None:
            return err
        self.config.counters.agenda_seq += 1
        self.config.agenda_items[item.id] = item
        return item.model_dump()

    @tool
    def list_agenda(self, event_id: str) -> dict:
        """List agenda items ordered by start time.

        Args:
            event_id: Event whose agenda is returned.

        Returns:
            Dictionary with the agenda list.
        """
        if event_id not in self.config.events:
            return self._err(404, "event not found")
        items = [it for it in self.config.agenda_items.values() if it.event_id == event_id]
        items.sort(key=lambda it: (it.start, it.id))
        return {"agenda": [it.model_dump() for it in items]}

    @tool
    def update_agenda_item(self, agenda_item_id: str, title: Optional[str] = None,
                           segment_type: Optional[str] = None, start: Optional[str] = None,
                           end: Optional[str] = None, candle_principle: Optional[str] = None,
                           performer_id: Optional[str] = None, note: Optional[str] = None) -> dict:
        """Update an agenda item and revalidate agenda rules.

        Args:
            agenda_item_id: Agenda item to update.
            title: New title.
            segment_type: New segment type.
            start: New start local datetime.
            end: New end local datetime.
            candle_principle: New candle principle.
            performer_id: New performer.
            note: New note.

        Returns:
            The updated AgendaItem.
        """
        item = self.config.agenda_items.get(agenda_item_id)
        if item is None:
            return self._err(404, "agenda item not found")
        event = self.config.events.get(item.event_id)
        if event is None:
            return self._err(404, "event not found")
        candidate = item.model_copy(deep=True)
        if title is not None:
            candidate.title = title
        if segment_type is not None:
            candidate.segment_type = segment_type
        if start is not None:
            candidate.start = start
        if end is not None:
            candidate.end = end
        if candle_principle is not None:
            candidate.candle_principle = candle_principle
        if performer_id is not None:
            candidate.performer_id = performer_id
        if note is not None:
            candidate.note = note
        err = self._validate_agenda_item(candidate, event)
        if err is not None:
            return err
        item.title = candidate.title
        item.segment_type = candidate.segment_type
        item.start = candidate.start
        item.end = candidate.end
        item.candle_principle = candidate.candle_principle
        item.candles_lit = list(candidate.candles_lit)
        item.performer_id = candidate.performer_id
        item.note = candidate.note
        return item.model_dump()

    @tool
    def get_candle_lighting_plan(self, event_id: str, date: Optional[str] = None) -> dict:
        """Return the candle-lighting plan for a Kwanzaa night.

        Args:
            event_id: Event to inspect.
            date: Optional date in YYYY-MM-DD; defaults to the event date.

        Returns:
            Dictionary with the candle lighting plan.
        """
        event = self.config.events.get(event_id)
        if event is None:
            return self._err(404, "event not found")
        target = date if date is not None else event.start.local[:10]
        plan = CANDLE_PLAN.get(target)
        if plan is None:
            return self._err(400, "no candle lighting plan for the requested date")
        return {
            "date": target,
            "day": plan["day"],
            "principle": plan["principle"],
            "candles_lit": list(plan["candles_lit"]),
            "new_candle": plan["new_candle"],
            "ceremony_title": plan["title"],
        }

    # ------------------------------------------------------------------
    # Performer tools (Bandsintown v3)
    # ------------------------------------------------------------------

    @tool
    def search_artist(self, artist_name: str, app_id: Optional[str] = None) -> dict:
        """Look up an artist in the Bandsintown-style catalog.

        Args:
            artist_name: Artist name to search.
            app_id: Bandsintown app_id.

        Returns:
            The ArtistData object.
        """
        key = (artist_name or "").strip().lower()
        pid = ARTIST_ALIASES.get(key)
        if pid is None:
            return self._err(404, "artist not found")
        performer = self.config.performers.get(pid)
        if performer is None:
            return self._err(404, "artist not found")
        return performer.model_dump()

    @tool
    def get_artist_events(self, artist_name: str, app_id: Optional[str] = None,
                          date: Optional[str] = None) -> list:
        """List an artist's performance bookings.

        Args:
            artist_name: Artist name.
            app_id: Bandsintown app_id.
            date: Optional filter: upcoming, past, all, or YYYY-MM-DD,YYYY-MM-DD range.

        Returns:
            List of EventData booking objects.
        """
        key = (artist_name or "").strip().lower()
        pid = ARTIST_ALIASES.get(key)
        if pid is None:
            return self._err(404, "artist not found")
        bookings = [b for b in self.config.performance_bookings.values() if b.artist_id == pid]
        bookings.sort(key=lambda b: b.datetime)
        now = _to_utc(self.config.current_time)
        result = []
        for b in bookings:
            b_utc = _to_utc(_local_to_utc(b.datetime))
            if date == "upcoming":
                if b_utc < now:
                    continue
            elif date == "past":
                if b_utc >= now:
                    continue
            elif date and "," in date:
                parts = [p.strip() for p in date.split(",")]
                if len(parts) != 2:
                    return self._err(400, "invalid date range")
                d0, d1 = parts[0], parts[1]
                bd = b.datetime[:10]
                if bd < d0 or bd > d1:
                    continue
            elif date not in (None, "all"):
                return self._err(400, "invalid date filter")
            result.append(b.model_dump())
        return result

    @tool
    def book_performer(self, artist_id: str, datetime: str, venue: dict, lineup: list,
                       fee: float, description: Optional[str] = None) -> dict:
        """Book a performer as a draft Bandsintown-style performance.

        Args:
            artist_id: Performer catalog ID.
            datetime: Performance start local datetime.
            venue: VenueData dict with name, latitude, longitude, city, region, country.
            lineup: Lineup array.
            fee: Contracted fee in USD.
            description: Optional performance description.

        Returns:
            The created PerformanceBooking.
        """
        if artist_id is None or str(artist_id) not in self.config.performers:
            return self._err(400, "invalid booking parameters: unknown artist")
        if not datetime or not isinstance(venue, dict) or not isinstance(lineup, list) or not lineup:
            return self._err(400, "invalid booking parameters")
        if fee is None or fee < 0:
            return self._err(400, "invalid booking parameters")
        event = self._primary_event()
        if event is None:
            return self._err(400, "no event found for booking")
        try:
            raw_dt = _parse_dt(datetime)
        except ValueError:
            return self._err(400, "invalid booking parameters")
        if raw_dt.tzinfo is not None:
            booking_dt = _to_local_naive(datetime)
        else:
            booking_dt = raw_dt
        event_start_dt = _to_local_naive(event.start.local)
        event_end_dt = _to_local_naive(event.end.local)
        if booking_dt < event_start_dt or booking_dt > event_end_dt:
            return self._err(400, "performance datetime must be within the event window")
        seq = self.config.counters.booking_seq
        self.config.counters.booking_seq += 1
        booking_id = str(13722590 + seq)
        lat = venue.get("latitude")
        lon = venue.get("longitude")
        bvenue = BitVenue(
            name=venue.get("name", ""),
            latitude=str(lat) if lat is not None else None,
            longitude=str(lon) if lon is not None else None,
            city=venue.get("city", ""),
            region=venue.get("region", ""),
            country=venue.get("country", ""),
        )
        booking = PerformanceBooking(
            id=booking_id,
            artist_id=str(artist_id),
            url=f"http://www.bandsintown.com/event/{booking_id}?app_id=foo",
            on_sale_datetime=event.start.local,
            datetime=datetime,
            description=description or "",
            venue=bvenue,
            offers=[Offer(
                type="Tickets",
                url=f"http://www.bandsintown.com/event/{booking_id}/buy_tickets",
                status="available",
            )],
            lineup=[str(x) for x in lineup],
            fee=float(fee),
            booking_status="draft",
        )
        self.config.performance_bookings[booking_id] = booking
        return booking.model_dump()

    @tool
    def update_booking_status(self, booking_id: str, status: str) -> dict:
        """Transition a performance booking's lifecycle status.

        Args:
            booking_id: Booking to transition.
            status: Target status (draft, live, started, ended, canceled).

        Returns:
            Dictionary with the booking id and new status.
        """
        booking = self.config.performance_bookings.get(booking_id)
        if booking is None:
            return self._err(404, "booking not found")
        if status not in BOOKING_STATUSES:
            return self._err(409, "invalid booking status transition")
        current = booking.booking_status
        if status == current:
            return self._err(409, "invalid booking status transition")
        if current == "draft" and status == "live":
            try:
                booking_utc = _to_utc(_local_to_utc(booking.datetime))
            except ValueError:
                return self._err(409, "invalid booking status transition")
            now = _to_utc(self.config.current_time)
            if booking_utc < now or not booking.offers:
                return self._err(409, "booking cannot go live before its datetime or without an offer")
            booking.booking_status = "live"
            return {"id": booking.id, "booking_status": booking.booking_status}
        if current == "live" and status == "started":
            booking.booking_status = "started"
            return {"id": booking.id, "booking_status": booking.booking_status}
        if current == "started" and status == "ended":
            booking.booking_status = "ended"
            return {"id": booking.id, "booking_status": booking.booking_status}
        if current in ("draft", "live") and status == "canceled":
            booking.booking_status = "canceled"
            return {"id": booking.id, "booking_status": booking.booking_status}
        return self._err(409, "invalid booking status transition")

    # ------------------------------------------------------------------
    # Vendor marketplace tools (Open Food Network)
    # ------------------------------------------------------------------

    @tool
    def create_vendor_enterprise(self, name: str, description: Optional[str] = None,
                                 owner_email: str = "", contact: Optional[str] = None,
                                 address: Optional[str] = None, longitude: Optional[float] = None,
                                 latitude: Optional[float] = None, package: str = "producer",
                                 x_spree_token: Optional[str] = None) -> dict:
        """Create a vendor enterprise with visible false.

        Args:
            name: Vendor name.
            description: Optional description.
            owner_email: Primary owner email.
            contact: Optional contact name.
            address: Vendor address.
            longitude: Vendor longitude.
            latitude: Vendor latitude.
            package: producer or hub.
            x_spree_token: Optional X-Spree-Token for auth.

        Returns:
            The created VendorEnterprise.
        """
        if x_spree_token is not None and x_spree_token != self.config.spree_token:
            return self._err(401, "invalid or missing X-Spree-Token")
        if not name or not owner_email or "@" not in owner_email or package not in ("producer", "hub"):
            return self._err(400, "invalid vendor enterprise parameters")
        seq = self.config.counters.vendor_seq
        self.config.counters.vendor_seq += 1
        vid = seq + 1
        enterprise = VendorEnterprise(
            id=vid,
            name=name,
            description=description or "",
            owner_email=owner_email,
            contact=contact,
            address=address or "",
            longitude=longitude,
            latitude=latitude,
            package=package,
            visible=False,
        )
        self.config.vendor_enterprises[vid] = enterprise
        return enterprise.model_dump()

    @tool
    def grant_vendor_permission(self, vendor_id: int, permission: str,
                                booth: Optional[str] = None, fee: Optional[float] = None) -> dict:
        """Grant an enterprise-to-enterprise permission to a vendor.

        Args:
            vendor_id: Vendor to grant permission to.
            permission: One of add_to_order_cycle, manage_products, edit_profile, add_to_inventory.
            booth: Optional booth/space label.
            fee: Optional booth fee in USD.

        Returns:
            The updated VendorContract.
        """
        if vendor_id not in self.config.vendor_enterprises:
            return self._err(404, "vendor not found")
        if permission not in VENDOR_PERMISSIONS:
            return self._err(400, "invalid permission")
        contract = None
        for c in self.config.vendor_contracts.values():
            if c.vendor_id == vendor_id and c.permission == permission:
                contract = c
                break
        if contract is None:
            seq = self.config.counters.contract_seq
            self.config.counters.contract_seq += 1
            contract = VendorContract(
                id=f"vc_{seq}",
                vendor_id=vendor_id,
                marketplace_id=self.config.coordinator_enterprise_id,
                permission=permission,
                fee=fee if fee is not None else 150.0,
                booth=booth if booth is not None else f"B-{vendor_id:02d}",
                status="approved",
                granted_at=self.config.current_time,
            )
            self.config.vendor_contracts[contract.id] = contract
        else:
            contract.status = "approved"
            contract.granted_at = self.config.current_time
            if booth is not None:
                contract.booth = booth
            if fee is not None:
                contract.fee = fee
        return contract.model_dump()

    @tool
    def create_order_cycle(self, name: str, coordinator_enterprise_id: int, open_at: str,
                           close_at: str, tags: Optional[list] = None) -> dict:
        """Create the marketplace order cycle.

        Args:
            name: Order cycle name.
            coordinator_enterprise_id: Hub enterprise id (immutable after creation).
            open_at: Marketplace open datetime.
            close_at: Marketplace close datetime.
            tags: Optional tags list.

        Returns:
            The created OrderCycle.
        """
        if not name or not open_at or not close_at:
            return self._err(400, "invalid order cycle parameters")
        try:
            open_dt = _to_utc(open_at)
            close_dt = _to_utc(close_at)
        except ValueError:
            return self._err(400, "invalid order cycle parameters")
        if close_dt <= open_dt:
            return self._err(400, "order cycle open_at must be before close_at")
        seq = self.config.counters.order_cycle_seq
        self.config.counters.order_cycle_seq += 1
        oc_id = 79234596 + seq
        cycle = OrderCycle(
            id=oc_id,
            name=name,
            coordinator_enterprise_id=coordinator_enterprise_id,
            open_at=open_at,
            close_at=close_at,
            tags=list(tags) if tags else [],
            status="upcoming",
        )
        self.config.order_cycles[oc_id] = cycle
        return cycle.model_dump()

    @tool
    def add_vendor_to_order_cycle(self, vendor_id: int, order_cycle_id: int) -> dict:
        """Add a vendor to an order cycle's incoming list.

        Args:
            vendor_id: Vendor to add.
            order_cycle_id: Order cycle to add to.

        Returns:
            The updated OrderCycle.
        """
        if vendor_id not in self.config.vendor_enterprises:
            return self._err(404, "vendor not found")
        cycle = self.config.order_cycles.get(order_cycle_id)
        if cycle is None:
            return self._err(404, "order cycle not found")
        contract = None
        for c in self.config.vendor_contracts.values():
            if c.vendor_id == vendor_id and c.permission == "add_to_order_cycle":
                contract = c
                break
        if contract is None or contract.status != "approved":
            return self._err(403, "vendor lacks add_to_order_cycle permission")
        if not any(entry.enterprise_id == vendor_id for entry in cycle.incoming):
            cycle.incoming.append(IncomingEntry(enterprise_id=vendor_id, products=[]))
        contract.status = "scheduled"
        contract.order_cycle_id = order_cycle_id
        return cycle.model_dump()

    @tool
    def open_order_cycle(self, order_cycle_id: int) -> dict:
        """Open an upcoming order cycle.

        Args:
            order_cycle_id: Order cycle to open.

        Returns:
            The updated OrderCycle.
        """
        cycle = self.config.order_cycles.get(order_cycle_id)
        if cycle is None:
            return self._err(404, "order cycle not found")
        if cycle.status != "upcoming":
            return self._err(409, "order cycle cannot be opened from its current status")
        cycle.status = "open"
        for c in self.config.vendor_contracts.values():
            if c.order_cycle_id == order_cycle_id and c.status == "scheduled":
                c.status = "active"
        return cycle.model_dump()

    @tool
    def close_order_cycle(self, order_cycle_id: int) -> dict:
        """Close an open order cycle.

        Args:
            order_cycle_id: Order cycle to close.

        Returns:
            The updated OrderCycle.
        """
        cycle = self.config.order_cycles.get(order_cycle_id)
        if cycle is None:
            return self._err(404, "order cycle not found")
        if cycle.status != "open":
            return self._err(409, "order cycle cannot be closed from its current status")
        cycle.status = "closed"
        for c in self.config.vendor_contracts.values():
            if c.order_cycle_id == order_cycle_id and c.status == "active":
                c.status = "closed"
        return cycle.model_dump()

    @tool
    def list_vendors(self, status: Optional[str] = None) -> dict:
        """List vendor enterprises and their contracts.

        Args:
            status: Optional contract status filter.

        Returns:
            Dictionary with vendors (enterprise plus contracts).
        """
        vendors = []
        for vid in sorted(self.config.vendor_enterprises.keys()):
            enterprise = self.config.vendor_enterprises[vid]
            contracts = sorted(
                [c for c in self.config.vendor_contracts.values() if c.vendor_id == vid],
                key=lambda c: c.id,
            )
            if status is not None:
                contracts = [c for c in contracts if c.status == status]
                if not contracts:
                    continue
            vendors.append({"enterprise": enterprise.model_dump(), "contracts": [c.model_dump() for c in contracts]})
        return {"vendors": vendors}

    # ------------------------------------------------------------------
    # Permit tools (City of Burbank)
    # ------------------------------------------------------------------

    @tool
    def submit_special_event_intake(self, event_id: str, expected_attendees: int,
                                    layout_submitted: bool = False,
                                    traffic_plan_required: bool = False,
                                    contact_email: str = "") -> dict:
        """Submit the free City of Burbank special event intake form.

        Args:
            event_id: Event being permitted.
            expected_attendees: Planned attendance.
            layout_submitted: Whether the event layout accompanies the submission.
            traffic_plan_required: True if streets or sidewalks will be closed.
            contact_email: Contact email used for the submission.

        Returns:
            The created special_event_intake Permit.
        """
        event = self.config.events.get(event_id)
        if event is None:
            return self._err(404, "event not found")
        if expected_attendees is None or expected_attendees < 1:
            return self._err(400, "invalid intake parameters")
        now = _to_utc(self.config.current_time)
        event_start = _to_utc(event.start.utc)
        days_before = (event_start - now).days
        if days_before < 90:
            return self._err(409, "special event intake must be submitted at least 90 days before the event")
        seq = self.config.counters.permit_seq
        self.config.counters.permit_seq += 1
        permit_id = f"SE-2026-{142 + seq:04d}"
        note = "Intake form emailed to econdev@burbankca.gov; Parks & Recreation permit follows."
        if contact_email:
            note = f"{note} Contact: {contact_email}."
        permit = Permit(
            id=permit_id,
            event_id=event_id,
            permit_type="special_event_intake",
            status="submitted",
            submitted_at=self.config.current_time,
            size_class=self._size_class(expected_attendees),
            expected_attendees=expected_attendees,
            layout_submitted=layout_submitted,
            traffic_plan_required=traffic_plan_required,
            fee=0.0,
            fee_paid=True,
            insurance_required=True,
            notes=note,
        )
        self.config.permits[permit_id] = permit
        return permit.model_dump()

    @tool
    def apply_park_permit(self, event_id: str, venue_id: str, start: str, end: str,
                          group_size: int, insurance_proof: bool = False) -> dict:
        """Apply for a City of Burbank park_facility permit.

        Args:
            event_id: Event being permitted.
            venue_id: City venue to reserve.
            start: Reservation start datetime.
            end: Reservation end datetime.
            group_size: Expected group size.
            insurance_proof: Whether general liability insurance proof is provided.

        Returns:
            The created park_facility Permit.
        """
        event = self.config.events.get(event_id)
        if event is None:
            return self._err(404, "event not found")
        venue = self.config.venues.get(venue_id)
        if venue is None:
            return self._err(404, "venue not found")
        if group_size is None or group_size < 1:
            return self._err(400, "invalid park permit parameters")
        try:
            start_dt = _to_local_naive(start)
            end_dt = _to_local_naive(end)
        except ValueError:
            return self._err(400, "invalid park permit parameters")
        if end_dt <= start_dt:
            return self._err(409, "park permit violates reservation window or block limit")
        block_hours = (end_dt - start_dt).total_seconds() / 3600.0
        if block_hours > venue.permit_block_hours:
            return self._err(409, "park permit violates reservation window or block limit")
        now_utc = _to_utc(self.config.current_time)
        event_start_utc = _to_utc(event.start.utc)
        days_before = (event_start_utc - now_utc).days
        if days_before > 90:
            return self._err(409, "park permit violates reservation window or block limit")
        local_now = _to_local_naive(_utc_to_local(self.config.current_time))
        local_event_start = _to_local_naive(event.start.local)
        business_days = _business_days_between(local_now, local_event_start)
        if business_days < 10:
            return self._err(409, "park permit violates reservation window or block limit")
        seq = self.config.counters.permit_seq
        self.config.counters.permit_seq += 1
        permit_id = f"PK-2026-{188 + seq:04d}"
        fee = 120.0 if venue.permit_block_hours >= 4 else 80.0
        note = f"{venue.name} {venue.permit_block_hours}-hour block"
        if not insurance_proof and venue.insurance_required:
            note = f"{note}; insurance proof pending"
        permit = Permit(
            id=permit_id,
            event_id=event_id,
            permit_type="park_facility",
            status="submitted",
            submitted_at=self.config.current_time,
            size_class=self._size_class(group_size),
            expected_attendees=group_size,
            layout_submitted=False,
            traffic_plan_required=False,
            fee=fee,
            fee_paid=False,
            insurance_required=venue.insurance_required,
            notes=note,
        )
        self.config.permits[permit_id] = permit
        return permit.model_dump()

    @tool
    def list_permits(self, event_id: str, permit_type: Optional[str] = None,
                     status: Optional[str] = None) -> dict:
        """List permits for an event.

        Args:
            event_id: Event whose permits are returned.
            permit_type: Optional permit type filter.
            status: Optional status filter.

        Returns:
            Dictionary with the permits list.
        """
        if event_id not in self.config.events:
            return self._err(404, "event not found")
        permits = [p for p in self.config.permits.values() if p.event_id == event_id]
        if permit_type is not None:
            permits = [p for p in permits if p.permit_type == permit_type]
        if status is not None:
            permits = [p for p in permits if p.status == status]
        permits.sort(key=lambda p: p.id)
        return {"permits": [p.model_dump() for p in permits]}

    @tool
    def pay_permit_fee(self, permit_id: str, method: str) -> dict:
        """Pay a permit fee.

        Args:
            permit_id: Permit whose fee is paid.
            method: check or credit_in_person.

        Returns:
            Dictionary with the permit id, type, fee, and paid flag.
        """
        permit = self.config.permits.get(permit_id)
        if permit is None:
            return self._err(404, "permit not found")
        if method not in PAYMENT_METHODS:
            return self._err(400, "phone payments are not accepted; use check or credit in person")
        permit.fee_paid = True
        return {"id": permit.id, "permit_type": permit.permit_type, "fee": permit.fee, "fee_paid": permit.fee_paid}

    # ------------------------------------------------------------------
    # Volunteer tools (VolunteerMatch Open Network)
    # ------------------------------------------------------------------

    @tool
    def create_volunteer_opportunity(self, title: str, description: Optional[str] = None,
                                     volunteers_needed: int = 0,
                                     location: str = "1515 N. Glenoaks Blvd, Burbank",
                                     start_datetime: str = "", end_datetime: str = "",
                                     deadline: str = "") -> dict:
        """Create a volunteer opportunity.

        Args:
            title: Opportunity title.
            description: Optional description.
            volunteers_needed: Capacity for volunteer connections.
            location: Opportunity location.
            start_datetime: Shift start.
            end_datetime: Shift end.
            deadline: Sign-up deadline.

        Returns:
            The created VolunteerOpportunity.
        """
        if not title or volunteers_needed is None or volunteers_needed < 1:
            return self._err(400, "invalid volunteer opportunity parameters")
        if not start_datetime or not end_datetime:
            return self._err(400, "invalid volunteer opportunity parameters")
        try:
            start_dt = _to_local_naive(start_datetime)
            end_dt = _to_local_naive(end_datetime)
        except ValueError:
            return self._err(400, "invalid volunteer opportunity parameters")
        if end_dt <= start_dt:
            return self._err(400, "invalid volunteer opportunity parameters")
        seq = self.config.counters.opportunity_seq
        self.config.counters.opportunity_seq += 1
        opp_id = f"opp_{7 + seq}"
        opp = VolunteerOpportunity(
            id=opp_id,
            title=title,
            description=description or "",
            organization=Organization(id="org_1", name=self.config.coordinator_name),
            location=location,
            volunteers_needed=volunteers_needed,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            deadline=deadline,
            status="open",
        )
        self.config.volunteer_opportunities[opp_id] = opp
        return opp.model_dump()

    @tool
    def create_connection(self, volunteer_id: str, opportunity_id: str,
                          role: Optional[str] = None, comments: Optional[str] = None) -> dict:
        """Sign up a volunteer member for an opportunity.

        Args:
            volunteer_id: Volunteer member ID.
            opportunity_id: Opportunity to sign up for.
            role: Optional role.
            comments: Optional sign-up comments.

        Returns:
            VolunteerMatch createConnection envelope with the connection.
        """
        if volunteer_id not in self.config.volunteer_members:
            return self._err(404, "volunteer not found")
        opp = self.config.volunteer_opportunities.get(opportunity_id)
        if opp is None:
            return self._err(404, "opportunity not found")
        active = [
            c for c in self.config.volunteer_connections.values()
            if c.opportunity_id == opportunity_id and c.status != "declined"
        ]
        if len(active) >= opp.volunteers_needed:
            return self._err(400, "opportunity is at capacity")
        seq = self.config.counters.connection_seq
        self.config.counters.connection_seq += 1
        conn_id = f"cnx_{88412 + seq}"
        conn = VolunteerConnection(
            id=conn_id,
            volunteer_id=volunteer_id,
            opportunity_id=opportunity_id,
            role=role,
            status="pending",
            created_at=self.config.current_time,
            decided_at=None,
            checked_in=False,
        )
        self.config.volunteer_connections[conn_id] = conn
        return {"data": {"createConnection": {"connection": conn.model_dump()}}}

    @tool
    def approve_connection(self, connection_id: str, approved: bool) -> dict:
        """Review a pending volunteer connection.

        Args:
            connection_id: Connection to review.
            approved: True to approve, false to decline.

        Returns:
            The updated VolunteerConnection.
        """
        conn = self.config.volunteer_connections.get(connection_id)
        if conn is None:
            return self._err(404, "connection not found")
        if conn.status != "pending":
            return self._err(409, "connection already decided")
        conn.status = "approved" if approved else "declined"
        conn.decided_at = self.config.current_time
        return conn.model_dump()

    @tool
    def check_in_volunteer(self, connection_id: str) -> dict:
        """Check in an approved volunteer.

        Args:
            connection_id: Connection to check in.

        Returns:
            The updated VolunteerConnection.
        """
        conn = self.config.volunteer_connections.get(connection_id)
        if conn is None:
            return self._err(404, "connection not found")
        if conn.status != "approved":
            return self._err(409, "connection is not approved")
        conn.checked_in = True
        return conn.model_dump()

    @tool
    def list_roster(self, opportunity_id: str, status: Optional[str] = None,
                    checked_in: Optional[bool] = None) -> dict:
        """List the volunteer roster for an opportunity.

        Args:
            opportunity_id: Opportunity whose roster is returned.
            status: Optional status filter.
            checked_in: Optional check-in filter.

        Returns:
            Dictionary with the connections list.
        """
        if opportunity_id not in self.config.volunteer_opportunities:
            return self._err(404, "opportunity not found")
        conns = [c for c in self.config.volunteer_connections.values() if c.opportunity_id == opportunity_id]
        if status is not None:
            conns = [c for c in conns if c.status == status]
        if checked_in is not None:
            conns = [c for c in conns if c.checked_in == checked_in]
        conns.sort(key=lambda c: c.id)
        return {"connections": [c.model_dump() for c in conns]}


TOOL_CLASS = KwanzaaCelebrationOps
