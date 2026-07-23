"""
ActivityBooking — Tours & Activities Booking Environment.

A marketplace that simulates searching, pricing, booking, managing, and cancelling
tours and activities across multiple suppliers and destinations.
"""
import random
import re
import string
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _make_id(prefix: str, num: int, width: int = 8) -> str:
    """Deterministic ID: prefix + zero-padded number."""
    return f"{prefix}-{num:0{width}d}"


def _booking_ref(counter: int) -> str:
    """Generate BR-XXXXXXXXX booking reference."""
    seed = f"BR{counter:09d}"
    # Deterministic "random" uppercase alphanumeric
    r = random.Random(seed)
    chars = [r.choice(string.ascii_uppercase + string.digits) for _ in range(9)]
    return "BR-" + "".join(chars)


def _now_dt(current_time: str) -> datetime:
    """Parse ISO 8601 current_time string."""
    return datetime.fromisoformat(current_time.replace("Z", "+00:00"))


def _date_from_str(s: str) -> datetime:
    """Parse YYYY-MM-DD to datetime (UTC)."""
    return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)


def _hours_before(start_time_str: str, current_time_str: str) -> float:
    """Compute hours remaining between current_time and start_time."""
    start = datetime.fromisoformat(start_time_str.replace("Z", "+00:00"))
    now = datetime.fromisoformat(current_time_str.replace("Z", "+00:00"))
    diff = start - now
    return diff.total_seconds() / 3600.0


def _days_before(start_time_str: str, current_time_str: str) -> float:
    """Compute days remaining."""
    return _hours_before(start_time_str, current_time_str) / 24.0


# ---------------------------------------------------------------------------
# Entity Models
# ---------------------------------------------------------------------------

class Destination(BaseModel):
    """City/region where activities operate."""
    destination_code: str = Field(..., pattern=r"^[A-Z]{3}\d{0,2}$", description="Short code (e.g. 'PAR', 'NYC01')")
    name: str = Field(..., max_length=100, description="Display name")
    country_code: str = Field(..., description="ISO 3166-1 alpha-2")
    timezone: str = Field(..., description="IANA timezone")
    latitude: float = Field(..., ge=-90.0, le=90.0, description="Centre latitude")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="Centre longitude")
    is_active: bool = Field(default=True, description="Whether destination is searchable")


class Supplier(BaseModel):
    """Tour operator / local company."""
    supplier_code: str = Field(..., pattern=r"^SUP\d{4}$", description="Internal supplier code")
    name: str = Field(..., max_length=200, description="Company name")
    contact_email: Optional[str] = Field(default=None, description="Email for booking issues")
    phone: Optional[str] = Field(default=None, description="Phone number")
    cancellation_notification_email: Optional[str] = Field(default=None, description="Cancellation notice email")
    is_active: bool = Field(default=True, description="Whether supplier is selling")


class Activity(BaseModel):
    """A bookable experience."""
    activity_code: str = Field(..., pattern=r"^[A-Z0-9]{6,12}$", description="Unique product code")
    supplier_code: str = Field(..., description="FK to Supplier")
    destination_code: str = Field(..., description="FK to Destination")
    name: str = Field(..., max_length=200, description="Public title")
    short_description: str = Field(..., max_length=500, description="Teaser")
    full_description: str = Field(default="", max_length=5000, description="Detailed description")
    duration_minutes: int = Field(..., ge=1, le=43200, description="Duration in minutes")
    duration_type: str = Field(default="FIXED", description="FIXED, FLEXIBLE, or MULTI_DAY")
    language_guides: List[str] = Field(default_factory=list, description="BCP 47 language tags", max_length=5)
    inclusions: List[str] = Field(default_factory=list, description="What is included")
    exclusions: List[str] = Field(default_factory=list, description="What is excluded")
    meeting_point: Optional[str] = Field(default=None, max_length=500, description="Meeting address/name")
    meeting_point_lat: Optional[float] = Field(default=None, description="Meeting point latitude")
    meeting_point_lng: Optional[float] = Field(default=None, description="Meeting point longitude")
    pickup_available: bool = Field(default=False, description="Hotel pickup offered")
    cancellation_policy_type: str = Field(default="STANDARD", description="STANDARD, CUSTOM, ALL_SALES_FINAL")
    cancel_if_bad_weather: bool = Field(default=False, description="Weather triggers refund")
    cancel_if_insufficient_travelers: bool = Field(default=False, description="Low sign-ups trigger refund")
    confirmation_type: str = Field(default="INSTANT", description="INSTANT, MANUAL, INSTANT_THEN_MANUAL")
    pricing_type: str = Field(default="PER_PERSON", description="PER_PERSON or UNIT")
    unit_type: Optional[str] = Field(default=None, description="Required if pricing_type=UNIT")
    min_travelers_per_booking: int = Field(default=1, ge=1, le=999, description="Min pax")
    max_travelers_per_booking: int = Field(default=20, ge=1, le=999, description="Max pax")
    requires_adult_for_booking: bool = Field(default=False, description="Adult/senior required")
    extra_charges_summary: Optional[str] = Field(default=None, max_length=200, description="Pay-in-destination charges")
    tags: List[str] = Field(default_factory=list, max_length=20, description="Category tags")
    rating: Optional[float] = Field(default=None, ge=0.0, le=5.0, description="Average rating")
    review_count: int = Field(default=0, ge=0, description="Number of reviews")
    is_active: bool = Field(default=True, description="Whether bookable")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class ProductOption(BaseModel):
    """Tour grade / variant of an activity."""
    option_code: str = Field(..., pattern=r"^OPT[A-Z0-9]{4,8}$", description="Option code")
    activity_code: str = Field(..., description="FK to Activity")
    name: str = Field(..., max_length=200, description="Variant name")
    description: str = Field(default="", max_length=2000, description="What makes this option different")
    language: Optional[str] = Field(default=None, description="BCP 47 language tag")
    default_option: bool = Field(default=False, description="Whether this is the default")
    is_active: bool = Field(default=True, description="Whether sellable")


class TicketType(BaseModel):
    """Age band with pricing."""
    ticket_type_id: str = Field(..., description="Unique identifier")
    option_code: str = Field(..., description="FK to ProductOption")
    age_band: str = Field(..., description="ADULT, SENIOR, YOUTH, CHILD, INFANT, TRAVELER")
    start_age: int = Field(..., ge=0, le=120, description="Minimum age inclusive")
    end_age: int = Field(..., ge=0, le=120, description="Maximum age inclusive")
    price_cents: int = Field(..., ge=0, description="Unit price in cents")
    currency: str = Field(default="USD", description="ISO 4217")
    min_travelers_per_booking: int = Field(default=0, ge=0, le=999, description="Min pax from this band")
    max_travelers_per_booking: int = Field(default=20, ge=0, le=999, description="Max pax from this band")
    requires_adult_for_booking: bool = Field(default=False, description="Adult required if using this band")


class AvailabilitySlot(BaseModel):
    """A specific date and start time with capacity."""
    slot_id: str = Field(..., description="Unique identifier")
    option_code: str = Field(..., description="FK to ProductOption")
    local_date: str = Field(..., description="YYYY-MM-DD")
    start_time: str = Field(..., description="HH:MM format")
    end_time: str = Field(..., description="HH:MM format")
    all_day: bool = Field(default=False, description="All-day admission")
    total_capacity: int = Field(..., ge=0, description="Total spots")
    remaining_capacity: int = Field(..., ge=0, description="Spots remaining")
    status: str = Field(default="AVAILABLE", description="AVAILABLE, FREESALE, SOLD_OUT, LIMITED, CLOSED")
    utc_cutoff_at: Optional[str] = Field(default=None, description="ISO 8601 UTC cutoff")
    max_units_per_booking: Optional[int] = Field(default=None, description="Max units for unit pricing")


class ActivityOffer(BaseModel):
    """A priced, bookable combination returned from availability check."""
    offer_id: str = Field(..., description="Unique offer identifier")
    activity_code: str = Field(..., description="The activity")
    option_code: str = Field(..., description="The product option")
    slot_id: str = Field(..., description="The date/time slot")
    ticket_breakdown: List[dict] = Field(default_factory=list, description="Pricing breakdown per age band")
    total_price_cents: int = Field(..., ge=0, description="Sum of ticket subtotals")
    total_tax_cents: int = Field(default=0, ge=0, description="Taxes and fees")
    total_gross_cents: int = Field(..., ge=0, description="Total + taxes")
    currency: str = Field(default="USD", description="ISO 4217")
    extra_charges_cents: int = Field(default=0, ge=0, description="Pay-in-destination charges")
    cancellation_policy_summary: dict = Field(default_factory=dict, description="Cancellation policy summary")
    expires_at: str = Field(..., description="ISO 8601 expiry")
    offer_token: str = Field(..., description="Opaque token required for booking")


class Traveller(BaseModel):
    """A person on a booking."""
    traveller_id: str = Field(..., description="Unique identifier")
    booking_id: str = Field(..., description="FK to Booking")
    first_name: str = Field(..., max_length=100, description="Given name")
    last_name: str = Field(..., max_length=100, description="Surname")
    age: int = Field(..., ge=0, le=120, description="Age")
    ticket_type_id: str = Field(..., description="FK to TicketType")
    passport_number: Optional[str] = Field(default=None, max_length=20, description="Passport")
    nationality: Optional[str] = Field(default=None, description="ISO alpha-2")
    contact_email: Optional[str] = Field(default=None, description="For CLC")
    contact_phone: Optional[str] = Field(default=None, description="For supplier communication")


class Booking(BaseModel):
    """A confirmed reservation."""
    booking_id: str = Field(..., description="Unique identifier")
    booking_reference: str = Field(..., pattern=r"^BR-[A-Z0-9]{9}$", description="Public reference")
    status: str = Field(..., description="PENDING, ON_HOLD, CONFIRMED, CANCELLED, REDEEMED, EXPIRED, FAILED")
    activity_code: str = Field(..., description="FK to Activity")
    option_code: str = Field(..., description="FK to ProductOption")
    slot_id: str = Field(..., description="FK to AvailabilitySlot")
    offer_token: str = Field(..., description="Token from offer used")
    supplier_reference: Optional[str] = Field(default=None, description="Supplier reference code")
    total_price_cents: int = Field(..., ge=0, description="Final total paid")
    currency: str = Field(default="USD", description="ISO 4217")
    contact_full_name: str = Field(..., max_length=200, description="Primary contact name")
    contact_email: str = Field(..., max_length=200, description="Primary contact email")
    contact_phone: Optional[str] = Field(default=None, description="Primary contact phone")
    special_requirements: Optional[str] = Field(default=None, max_length=2000, description="Special requirements")
    cancellation_reason: Optional[str] = Field(default=None, description="Why cancelled")
    refund_amount_cents: Optional[int] = Field(default=None, ge=0, description="Amount refunded")
    voucher_qr_code: Optional[str] = Field(default=None, description="QR code for redemption")
    voucher_document_url: Optional[str] = Field(default=None, description="URL to PDF voucher")
    utc_confirmed_at: Optional[str] = Field(default=None, description="When confirmed")
    utc_redeemed_at: Optional[str] = Field(default=None, description="When redeemed")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    supplier_poll_count: int = Field(default=0, description="Number of supplier poll calls")


class CancellationPolicyTier(BaseModel):
    """A tier within a cancellation policy."""
    tier_id: str = Field(..., description="Unique identifier")
    activity_code: str = Field(..., description="FK to Activity")
    from_days_before: Optional[int] = Field(default=None, description="Days before (inclusive) start. null = no upper bound")
    to_days_before: Optional[int] = Field(default=None, description="Days before end. null = 0 (day of)")
    refund_percent: float = Field(..., ge=0.0, le=100.0, description="Percentage refundable")


class CancellationQuote(BaseModel):
    """A temporary cancellation penalty quote."""
    quote_id: str = Field(..., description="Unique identifier")
    booking_id: str = Field(..., description="FK to Booking")
    refund_amount_cents: int = Field(..., ge=0, description="Refund amount")
    penalty_amount_cents: int = Field(..., ge=0, description="Fee deducted")
    tier_applied: str = Field(..., description="Description of tier used")
    expires_at: str = Field(..., description="ISO 8601 expiry")


class TagInfo(BaseModel):
    """Tag for filtering."""
    tag_id: str = Field(..., description="Tag identifier")
    name: str = Field(..., description="Display name")
    parent_tag_id: Optional[str] = Field(default=None, description="Parent tag ID")


# ---------------------------------------------------------------------------
# Reference Data Builders (used as default factories)
# ---------------------------------------------------------------------------

def _default_destinations() -> Dict[str, Destination]:
    data = {
        "PAR": Destination(destination_code="PAR", name="Paris", country_code="FR", timezone="Europe/Paris", latitude=48.8566, longitude=2.3522),
        "LON": Destination(destination_code="LON", name="London", country_code="GB", timezone="Europe/London", latitude=51.5074, longitude=-0.1278),
        "NYC": Destination(destination_code="NYC", name="New York City", country_code="US", timezone="America/New_York", latitude=40.7128, longitude=-74.0060),
        "ROM": Destination(destination_code="ROM", name="Rome", country_code="IT", timezone="Europe/Rome", latitude=41.9028, longitude=12.4964),
        "DXB": Destination(destination_code="DXB", name="Dubai", country_code="AE", timezone="Asia/Dubai", latitude=25.2048, longitude=55.2708),
        "TOK": Destination(destination_code="TOK", name="Tokyo", country_code="JP", timezone="Asia/Tokyo", latitude=35.6762, longitude=139.6503),
        "SYD": Destination(destination_code="SYD", name="Sydney", country_code="AU", timezone="Australia/Sydney", latitude=-33.8688, longitude=151.2093),
        "BCN": Destination(destination_code="BCN", name="Barcelona", country_code="ES", timezone="Europe/Madrid", latitude=41.3874, longitude=2.1686),
        "ATH": Destination(destination_code="ATH", name="Athens", country_code="GR", timezone="Europe/Athens", latitude=37.9838, longitude=23.7275),
        "BKK": Destination(destination_code="BKK", name="Bangkok", country_code="TH", timezone="Asia/Bangkok", latitude=13.7563, longitude=100.5018),
    }
    return data


def _default_suppliers() -> Dict[str, Supplier]:
    data = {
        "SUP0001": Supplier(supplier_code="SUP0001", name="Parisian Excursions SARL", contact_email="bookings@paris-excursions.fr"),
        "SUP0002": Supplier(supplier_code="SUP0002", name="London Heritage Tours Ltd", contact_email="ops@londonheritage.co.uk"),
        "SUP0003": Supplier(supplier_code="SUP0003", name="Empire State Attractions Inc", contact_email="reservations@empireattractions.com"),
        "SUP0004": Supplier(supplier_code="SUP0004", name="Colosseum & Roma SRL", contact_email="info@colosseumroma.it"),
        "SUP0005": Supplier(supplier_code="SUP0005", name="Tokyo Discovery K.K.", contact_email="tours@tokyodiscovery.jp"),
    }
    return data


def _default_tags() -> List[TagInfo]:
    return [
        TagInfo(tag_id="TAG_WALKING", name="Walking Tours", parent_tag_id="TAG_TOURS"),
        TagInfo(tag_id="TAG_BUS", name="Bus Tours", parent_tag_id="TAG_TOURS"),
        TagInfo(tag_id="TAG_BOAT", name="Boat Tours & Cruises", parent_tag_id="TAG_TOURS"),
        TagInfo(tag_id="TAG_FOOD", name="Food & Drink", parent_tag_id=None),
        TagInfo(tag_id="TAG_MUSEUM", name="Museums", parent_tag_id="TAG_CULTURE"),
        TagInfo(tag_id="TAG_CULTURE", name="Cultural & Historical", parent_tag_id=None),
        TagInfo(tag_id="TAG_ADVENTURE", name="Adventure", parent_tag_id="TAG_OUTDOOR"),
        TagInfo(tag_id="TAG_OUTDOOR", name="Outdoor Activities", parent_tag_id=None),
        TagInfo(tag_id="TAG_KID", name="Kid-Friendly", parent_tag_id=None),
        TagInfo(tag_id="TAG_SKIPLINE", name="Skip-the-Line", parent_tag_id=None),
        TagInfo(tag_id="TAG_PRIVATE", name="Private Tour", parent_tag_id=None),
        TagInfo(tag_id="TAG_NIGHT", name="Evening/Nightlife", parent_tag_id=None),
        TagInfo(tag_id="TAG_FREECANCEL", name="Free Cancellation", parent_tag_id=None),
        TagInfo(tag_id="TAG_SELLOUT", name="Likely To Sell Out", parent_tag_id=None),
        TagInfo(tag_id="TAG_SPECIAL", name="Special Offer", parent_tag_id=None),
    ]


def _default_cancellation_reasons() -> List[dict]:
    return [
        {"reason_code": "CS.MEDICAL", "reason_text": "Unexpected medical circumstances"},
        {"reason_code": "CS.WRONG_DATE", "reason_text": "Booked wrong tour date"},
        {"reason_code": "CS.SUPPLIER_NO_SHOW", "reason_text": "The guide or driver did not show up"},
        {"reason_code": "CS.CHEAPER", "reason_text": "Chose a different/cheaper tour"},
        {"reason_code": "CS.GLOBAL_EVENT", "reason_text": "Significant global event"},
        {"reason_code": "CS.CANCELLED_TRIP", "reason_text": "I cancelled my entire trip"},
        {"reason_code": "CS.DUPLICATE", "reason_text": "Duplicate booking"},
        {"reason_code": "CS.WEATHER", "reason_text": "Weather"},
    ]


CREATED_AT = "2025-06-01T00:00:00Z"


def _default_activities() -> Dict[str, Activity]:
    return {
        "EIFFEL1": Activity(
            activity_code="EIFFEL1", supplier_code="SUP0001", destination_code="PAR",
            name="Skip-the-Line Eiffel Tower Tour", short_description="Priority access to the Eiffel Tower",
            full_description="Enjoy priority access to the iconic Eiffel Tower with a knowledgeable guide.",
            duration_minutes=120, cancellation_policy_type="STANDARD", confirmation_type="INSTANT",
            min_travelers_per_booking=1, max_travelers_per_booking=20,
            tags=["TAG_SKIPLINE", "TAG_WALKING"], rating=4.5, review_count=1200,
            created_at=CREATED_AT,
        ),
        "LOUVRE1": Activity(
            activity_code="LOUVRE1", supplier_code="SUP0001", destination_code="PAR",
            name="Louvre Museum Guided Tour", short_description="Explore the Louvre with an expert guide",
            duration_minutes=180, cancellation_policy_type="STANDARD", confirmation_type="INSTANT",
            min_travelers_per_booking=1, max_travelers_per_booking=15,
            tags=["TAG_MUSEUM", "TAG_SKIPLINE"], rating=4.6, review_count=980,
            created_at=CREATED_AT,
        ),
        "THAMES1": Activity(
            activity_code="THAMES1", supplier_code="SUP0002", destination_code="LON",
            name="Thames River Dinner Cruise", short_description="Evening dinner cruise on the Thames",
            duration_minutes=150, cancellation_policy_type="CUSTOM", confirmation_type="INSTANT",
            min_travelers_per_booking=1, max_travelers_per_booking=12,
            tags=["TAG_BOAT", "TAG_NIGHT", "TAG_FOOD"], rating=4.3, review_count=650,
            created_at=CREATED_AT,
        ),
        "TOWER1": Activity(
            activity_code="TOWER1", supplier_code="SUP0002", destination_code="LON",
            name="Tower of London Beefeater Tour", short_description="Discover the Tower with a Beefeater guide",
            duration_minutes=120, cancellation_policy_type="STANDARD", confirmation_type="MANUAL",
            min_travelers_per_booking=1, max_travelers_per_booking=20,
            tags=["TAG_WALKING", "TAG_CULTURE"], rating=4.7, review_count=540,
            created_at=CREATED_AT,
        ),
        "STATUE1": Activity(
            activity_code="STATUE1", supplier_code="SUP0003", destination_code="NYC",
            name="Statue of Liberty Express", short_description="Ferry to Liberty Island with express access",
            duration_minutes=240, cancellation_policy_type="STANDARD", confirmation_type="INSTANT",
            min_travelers_per_booking=1, max_travelers_per_booking=20,
            tags=["TAG_BOAT", "TAG_SKIPLINE"], rating=4.4, review_count=2100,
            created_at=CREATED_AT,
        ),
        "EMPIRE1": Activity(
            activity_code="EMPIRE1", supplier_code="SUP0003", destination_code="NYC",
            name="Empire State Building Sunrise", short_description="Sunrise view from the Empire State Building",
            duration_minutes=90, cancellation_policy_type="ALL_SALES_FINAL", confirmation_type="INSTANT",
            min_travelers_per_booking=1, max_travelers_per_booking=15,
            tags=["TAG_SELLOUT"], rating=4.6, review_count=890,
            created_at=CREATED_AT,
        ),
        "COLOS1": Activity(
            activity_code="COLOS1", supplier_code="SUP0004", destination_code="ROM",
            name="Colosseum Underground Tour", short_description="Explore the Colosseum underground chambers",
            duration_minutes=180, cancellation_policy_type="STANDARD", confirmation_type="INSTANT",
            min_travelers_per_booking=1, max_travelers_per_booking=15,
            tags=["TAG_WALKING", "TAG_CULTURE", "TAG_SKIPLINE"], rating=4.8, review_count=1500,
            created_at=CREATED_AT,
        ),
        "VATICAN1": Activity(
            activity_code="VATICAN1", supplier_code="SUP0004", destination_code="ROM",
            name="Vatican Museums Skip-the-Line", short_description="Priority entry to the Vatican Museums",
            duration_minutes=210, cancellation_policy_type="CUSTOM", confirmation_type="INSTANT",
            min_travelers_per_booking=1, max_travelers_per_booking=15,
            tags=["TAG_MUSEUM", "TAG_SKIPLINE", "TAG_CULTURE"], rating=4.5, review_count=1800,
            created_at=CREATED_AT,
        ),
        "MTFUJI1": Activity(
            activity_code="MTFUJI1", supplier_code="SUP0005", destination_code="TOK",
            name="Mount Fuji Day Trip", short_description="Full-day trip to Mount Fuji",
            duration_minutes=660, cancellation_policy_type="STANDARD", confirmation_type="INSTANT",
            min_travelers_per_booking=1, max_travelers_per_booking=20,
            tags=["TAG_OUTDOOR", "TAG_ADVENTURE"], rating=4.7, review_count=760,
            created_at=CREATED_AT,
        ),
        "SUSHI1": Activity(
            activity_code="SUSHI1", supplier_code="SUP0005", destination_code="TOK",
            name="Tokyo Sushi Masterclass", short_description="Learn to make sushi from a master chef",
            duration_minutes=180, cancellation_policy_type="CUSTOM", confirmation_type="INSTANT",
            min_travelers_per_booking=1, max_travelers_per_booking=10,
            tags=["TAG_FOOD", "TAG_KID"], rating=4.9, review_count=430,
            created_at=CREATED_AT,
        ),
        "BOATNYC1": Activity(
            activity_code="BOATNYC1", supplier_code="SUP0003", destination_code="NYC",
            name="NYC Private Boat Charter", short_description="Private boat charter around Manhattan",
            duration_minutes=120, cancellation_policy_type="STANDARD", confirmation_type="INSTANT",
            pricing_type="UNIT", unit_type="BOAT",
            min_travelers_per_booking=1, max_travelers_per_booking=6,
            tags=["TAG_BOAT", "TAG_PRIVATE"], rating=4.8, review_count=320,
            created_at=CREATED_AT,
        ),
        "BIKEPAR1": Activity(
            activity_code="BIKEPAR1", supplier_code="SUP0001", destination_code="PAR",
            name="Paris Bike Tour - Hidden Gems", short_description="Discover hidden Paris by bike",
            duration_minutes=210, cancellation_policy_type="STANDARD", confirmation_type="INSTANT",
            min_travelers_per_booking=1, max_travelers_per_booking=15,
            tags=["TAG_OUTDOOR", "TAG_KID"], rating=4.4, review_count=510,
            created_at=CREATED_AT,
        ),
    }


def _default_product_options() -> Dict[str, ProductOption]:
    return {
        "OPTENGLISH": ProductOption(option_code="OPTENGLISH", activity_code="EIFFEL1", name="English Guided Tour", default_option=True),
        "OPTFRENCH": ProductOption(option_code="OPTFRENCH", activity_code="EIFFEL1", name="French Guided Tour", language="fr"),
        "OPTLOUVRE": ProductOption(option_code="OPTLOUVRE", activity_code="LOUVRE1", name="English Guided Tour", default_option=True),
        "OPTDINNER": ProductOption(option_code="OPTDINNER", activity_code="THAMES1", name="Dinner Cruise", default_option=True),
        "OPTBEEF": ProductOption(option_code="OPTBEEF", activity_code="TOWER1", name="Beefeater Tour", default_option=True),
        "OPTFERRY": ProductOption(option_code="OPTFERRY", activity_code="STATUE1", name="Express Ferry", default_option=True),
        "OPTEMPIRE": ProductOption(option_code="OPTEMPIRE", activity_code="EMPIRE1", name="Sunrise Visit", default_option=True),
        "OPTCOLOS": ProductOption(option_code="OPTCOLOS", activity_code="COLOS1", name="Underground Tour", default_option=True),
        "OPTNIGHT": ProductOption(option_code="OPTNIGHT", activity_code="COLOS1", name="Night Tour", description="After-hours Colosseum tour"),
        "OPTVATICAN": ProductOption(option_code="OPTVATICAN", activity_code="VATICAN1", name="Skip-the-Line Tour", default_option=True),
        "OPTFUJI": ProductOption(option_code="OPTFUJI", activity_code="MTFUJI1", name="Day Trip", default_option=True),
        "OPTSUSHI": ProductOption(option_code="OPTSUSHI", activity_code="SUSHI1", name="Sushi Class", default_option=True),
        "OPTBOATNYC": ProductOption(option_code="OPTBOATNYC", activity_code="BOATNYC1", name="Private Charter", default_option=True),
        "OPTBIKE": ProductOption(option_code="OPTBIKE", activity_code="BIKEPAR1", name="Bike Tour", default_option=True),
    }


def _default_ticket_types() -> Dict[str, TicketType]:
    return {
        # EIFFEL1 / OPTENGLISH
        "TT_EIFFEL1_ADT": TicketType(ticket_type_id="TT_EIFFEL1_ADT", option_code="OPTENGLISH", age_band="ADULT", start_age=18, end_age=99, price_cents=5500, min_travelers_per_booking=1, max_travelers_per_booking=15),
        "TT_EIFFEL1_YTH": TicketType(ticket_type_id="TT_EIFFEL1_YTH", option_code="OPTENGLISH", age_band="YOUTH", start_age=12, end_age=17, price_cents=4200, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_EIFFEL1_CHD": TicketType(ticket_type_id="TT_EIFFEL1_CHD", option_code="OPTENGLISH", age_band="CHILD", start_age=4, end_age=11, price_cents=2800, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_EIFFEL1_INF": TicketType(ticket_type_id="TT_EIFFEL1_INF", option_code="OPTENGLISH", age_band="INFANT", start_age=0, end_age=3, price_cents=0, max_travelers_per_booking=3, requires_adult_for_booking=True),
        # EIFFEL1 / OPTFRENCH (same pricing)
        "TT_EIFFEL1_FR_ADT": TicketType(ticket_type_id="TT_EIFFEL1_FR_ADT", option_code="OPTFRENCH", age_band="ADULT", start_age=18, end_age=99, price_cents=5500, min_travelers_per_booking=1, max_travelers_per_booking=15),
        "TT_EIFFEL1_FR_YTH": TicketType(ticket_type_id="TT_EIFFEL1_FR_YTH", option_code="OPTFRENCH", age_band="YOUTH", start_age=12, end_age=17, price_cents=4200, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_EIFFEL1_FR_CHD": TicketType(ticket_type_id="TT_EIFFEL1_FR_CHD", option_code="OPTFRENCH", age_band="CHILD", start_age=4, end_age=11, price_cents=2800, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_EIFFEL1_FR_INF": TicketType(ticket_type_id="TT_EIFFEL1_FR_INF", option_code="OPTFRENCH", age_band="INFANT", start_age=0, end_age=3, price_cents=0, max_travelers_per_booking=3, requires_adult_for_booking=True),
        # LOUVRE1
        "TT_LOUVRE1_ADT": TicketType(ticket_type_id="TT_LOUVRE1_ADT", option_code="OPTLOUVRE", age_band="ADULT", start_age=18, end_age=99, price_cents=4500, min_travelers_per_booking=1, max_travelers_per_booking=15),
        "TT_LOUVRE1_YTH": TicketType(ticket_type_id="TT_LOUVRE1_YTH", option_code="OPTLOUVRE", age_band="YOUTH", start_age=12, end_age=17, price_cents=3500, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_LOUVRE1_CHD": TicketType(ticket_type_id="TT_LOUVRE1_CHD", option_code="OPTLOUVRE", age_band="CHILD", start_age=4, end_age=11, price_cents=0, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_LOUVRE1_INF": TicketType(ticket_type_id="TT_LOUVRE1_INF", option_code="OPTLOUVRE", age_band="INFANT", start_age=0, end_age=3, price_cents=0, max_travelers_per_booking=3, requires_adult_for_booking=True),
        # THAMES1
        "TT_THAMES1_ADT": TicketType(ticket_type_id="TT_THAMES1_ADT", option_code="OPTDINNER", age_band="ADULT", start_age=18, end_age=99, price_cents=12000, min_travelers_per_booking=1, max_travelers_per_booking=10),
        "TT_THAMES1_CHD": TicketType(ticket_type_id="TT_THAMES1_CHD", option_code="OPTDINNER", age_band="CHILD", start_age=4, end_age=17, price_cents=8000, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_THAMES1_INF": TicketType(ticket_type_id="TT_THAMES1_INF", option_code="OPTDINNER", age_band="INFANT", start_age=0, end_age=3, price_cents=0, max_travelers_per_booking=2, requires_adult_for_booking=True),
        # TOWER1
        "TT_TOWER1_ADT": TicketType(ticket_type_id="TT_TOWER1_ADT", option_code="OPTBEEF", age_band="ADULT", start_age=18, end_age=99, price_cents=3500, min_travelers_per_booking=1, max_travelers_per_booking=15),
        "TT_TOWER1_CHD": TicketType(ticket_type_id="TT_TOWER1_CHD", option_code="OPTBEEF", age_band="CHILD", start_age=5, end_age=17, price_cents=2500, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_TOWER1_INF": TicketType(ticket_type_id="TT_TOWER1_INF", option_code="OPTBEEF", age_band="INFANT", start_age=0, end_age=4, price_cents=0, max_travelers_per_booking=3, requires_adult_for_booking=True),
        # STATUE1
        "TT_STATUE1_ADT": TicketType(ticket_type_id="TT_STATUE1_ADT", option_code="OPTFERRY", age_band="ADULT", start_age=13, end_age=99, price_cents=3200, min_travelers_per_booking=1, max_travelers_per_booking=15),
        "TT_STATUE1_CHD": TicketType(ticket_type_id="TT_STATUE1_CHD", option_code="OPTFERRY", age_band="CHILD", start_age=4, end_age=12, price_cents=2600, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_STATUE1_INF": TicketType(ticket_type_id="TT_STATUE1_INF", option_code="OPTFERRY", age_band="INFANT", start_age=0, end_age=3, price_cents=0, max_travelers_per_booking=3, requires_adult_for_booking=True),
        # EMPIRE1
        "TT_EMPIRE1_ADT": TicketType(ticket_type_id="TT_EMPIRE1_ADT", option_code="OPTEMPIRE", age_band="ADULT", start_age=18, end_age=99, price_cents=4400, min_travelers_per_booking=1, max_travelers_per_booking=15),
        "TT_EMPIRE1_CHD": TicketType(ticket_type_id="TT_EMPIRE1_CHD", option_code="OPTEMPIRE", age_band="CHILD", start_age=6, end_age=17, price_cents=3800, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_EMPIRE1_INF": TicketType(ticket_type_id="TT_EMPIRE1_INF", option_code="OPTEMPIRE", age_band="INFANT", start_age=0, end_age=5, price_cents=0, max_travelers_per_booking=2, requires_adult_for_booking=True),
        # COLOS1
        "TT_COLOS1_ADT": TicketType(ticket_type_id="TT_COLOS1_ADT", option_code="OPTCOLOS", age_band="ADULT", start_age=18, end_age=99, price_cents=6000, min_travelers_per_booking=1, max_travelers_per_booking=15),
        "TT_COLOS1_YTH": TicketType(ticket_type_id="TT_COLOS1_YTH", option_code="OPTCOLOS", age_band="YOUTH", start_age=12, end_age=17, price_cents=4000, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_COLOS1_CHD": TicketType(ticket_type_id="TT_COLOS1_CHD", option_code="OPTCOLOS", age_band="CHILD", start_age=4, end_age=11, price_cents=2500, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_COLOS1_INF": TicketType(ticket_type_id="TT_COLOS1_INF", option_code="OPTCOLOS", age_band="INFANT", start_age=0, end_age=3, price_cents=0, max_travelers_per_booking=3, requires_adult_for_booking=True),
        # NIGHT option for Colosseum
        "TT_COLOS1_NIGHT_ADT": TicketType(ticket_type_id="TT_COLOS1_NIGHT_ADT", option_code="OPTNIGHT", age_band="ADULT", start_age=18, end_age=99, price_cents=7500, min_travelers_per_booking=1, max_travelers_per_booking=15),
        "TT_COLOS1_NIGHT_YTH": TicketType(ticket_type_id="TT_COLOS1_NIGHT_YTH", option_code="OPTNIGHT", age_band="YOUTH", start_age=12, end_age=17, price_cents=5000, max_travelers_per_booking=5, requires_adult_for_booking=True),
        # VATICAN1
        "TT_VATICAN1_ADT": TicketType(ticket_type_id="TT_VATICAN1_ADT", option_code="OPTVATICAN", age_band="ADULT", start_age=18, end_age=99, price_cents=7000, min_travelers_per_booking=1, max_travelers_per_booking=15),
        "TT_VATICAN1_YTH": TicketType(ticket_type_id="TT_VATICAN1_YTH", option_code="OPTVATICAN", age_band="YOUTH", start_age=12, end_age=17, price_cents=5000, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_VATICAN1_CHD": TicketType(ticket_type_id="TT_VATICAN1_CHD", option_code="OPTVATICAN", age_band="CHILD", start_age=4, end_age=11, price_cents=0, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_VATICAN1_INF": TicketType(ticket_type_id="TT_VATICAN1_INF", option_code="OPTVATICAN", age_band="INFANT", start_age=0, end_age=3, price_cents=0, max_travelers_per_booking=3, requires_adult_for_booking=True),
        # MTFUJI1
        "TT_FUJI1_ADT": TicketType(ticket_type_id="TT_FUJI1_ADT", option_code="OPTFUJI", age_band="ADULT", start_age=18, end_age=99, price_cents=15000, min_travelers_per_booking=1, max_travelers_per_booking=20),
        "TT_FUJI1_YTH": TicketType(ticket_type_id="TT_FUJI1_YTH", option_code="OPTFUJI", age_band="YOUTH", start_age=12, end_age=17, price_cents=12000, max_travelers_per_booking=10, requires_adult_for_booking=True),
        "TT_FUJI1_CHD": TicketType(ticket_type_id="TT_FUJI1_CHD", option_code="OPTFUJI", age_band="CHILD", start_age=4, end_age=11, price_cents=8000, max_travelers_per_booking=10, requires_adult_for_booking=True),
        "TT_FUJI1_INF": TicketType(ticket_type_id="TT_FUJI1_INF", option_code="OPTFUJI", age_band="INFANT", start_age=0, end_age=3, price_cents=0, max_travelers_per_booking=5, requires_adult_for_booking=True),
        # SUSHI1
        "TT_SUSHI1_ADT": TicketType(ticket_type_id="TT_SUSHI1_ADT", option_code="OPTSUSHI", age_band="ADULT", start_age=18, end_age=99, price_cents=9500, min_travelers_per_booking=1, max_travelers_per_booking=10),
        "TT_SUSHI1_CHD": TicketType(ticket_type_id="TT_SUSHI1_CHD", option_code="OPTSUSHI", age_band="CHILD", start_age=6, end_age=17, price_cents=7000, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_SUSHI1_INF": TicketType(ticket_type_id="TT_SUSHI1_INF", option_code="OPTSUSHI", age_band="INFANT", start_age=0, end_age=5, price_cents=0, max_travelers_per_booking=2, requires_adult_for_booking=True),
        # BOATNYC1
        "TT_BOAT1_TRV": TicketType(ticket_type_id="TT_BOAT1_TRV", option_code="OPTBOATNYC", age_band="TRAVELER", start_age=0, end_age=120, price_cents=190000, min_travelers_per_booking=1, max_travelers_per_booking=6),
        # BIKEPAR1
        "TT_BIKEPAR1_ADT": TicketType(ticket_type_id="TT_BIKEPAR1_ADT", option_code="OPTBIKE", age_band="ADULT", start_age=18, end_age=99, price_cents=3500, min_travelers_per_booking=1, max_travelers_per_booking=15),
        "TT_BIKEPAR1_YTH": TicketType(ticket_type_id="TT_BIKEPAR1_YTH", option_code="OPTBIKE", age_band="YOUTH", start_age=12, end_age=17, price_cents=2500, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_BIKEPAR1_CHD": TicketType(ticket_type_id="TT_BIKEPAR1_CHD", option_code="OPTBIKE", age_band="CHILD", start_age=6, end_age=11, price_cents=2000, max_travelers_per_booking=5, requires_adult_for_booking=True),
        "TT_BIKEPAR1_INF": TicketType(ticket_type_id="TT_BIKEPAR1_INF", option_code="OPTBIKE", age_band="INFANT", start_age=0, end_age=5, price_cents=0, max_travelers_per_booking=3, requires_adult_for_booking=True),
    }


def _default_cancellation_policy_tiers() -> Dict[str, CancellationPolicyTier]:
    """Build cancellation policy tiers for activities."""
    tiers = {}
    idx = [0]

    def add(act_code, from_db, to_db, refund_pct):
        idx[0] += 1
        tid = _make_id("TIER", idx[0])
        tiers[tid] = CancellationPolicyTier(
            tier_id=tid, activity_code=act_code,
            from_days_before=from_db, to_days_before=to_db,
            refund_percent=refund_pct,
        )

    # STANDARD policies
    for ac in ["EIFFEL1", "LOUVRE1", "TOWER1", "STATUE1", "COLOS1", "MTFUJI1", "BOATNYC1", "BIKEPAR1"]:
        add(ac, None, 1, 100.0)   # ≥24h → 100%
        add(ac, 1, None, 0.0)     # <24h → 0%

    # CUSTOM: THAMES1 — null→14→100%, 14→7→50%, 7→3→25%, 3→0→0%
    add("THAMES1", None, 14, 100.0)
    add("THAMES1", 14, 7, 50.0)
    add("THAMES1", 7, 3, 25.0)
    add("THAMES1", 3, None, 0.0)

    # CUSTOM: VATICAN1 — null→7→100%, 7→3→50%, 3→1→25%, 1→0→0%
    add("VATICAN1", None, 7, 100.0)
    add("VATICAN1", 7, 3, 50.0)
    add("VATICAN1", 3, 1, 25.0)
    add("VATICAN1", 1, None, 0.0)

    # CUSTOM: SUSHI1 — null→3→100%, 3→1→50%, 1→0→0%
    add("SUSHI1", None, 3, 100.0)
    add("SUSHI1", 3, 1, 50.0)
    add("SUSHI1", 1, None, 0.0)

    # ALL_SALES_FINAL: EMPIRE1
    add("EMPIRE1", None, None, 0.0)

    return tiers


# ---------------------------------------------------------------------------
# Main Scenario Model
# ---------------------------------------------------------------------------

class ActivityBookingScenario(BaseModel):
    """Top-level scenario holding the complete ActivityBooking state."""
    current_time: str = Field(default="2025-06-01T12:00:00Z", description="Current time ISO 8601")
    destinations: Dict[str, Destination] = Field(default_factory=_default_destinations, description="Destinations keyed by code")
    suppliers: Dict[str, Supplier] = Field(default_factory=_default_suppliers, description="Suppliers keyed by code")
    activities: Dict[str, Activity] = Field(default_factory=_default_activities, description="Activities keyed by code")
    product_options: Dict[str, ProductOption] = Field(default_factory=_default_product_options, description="Options keyed by code")
    ticket_types: Dict[str, TicketType] = Field(default_factory=_default_ticket_types, description="Ticket types keyed by ID")
    availability_slots: Dict[str, AvailabilitySlot] = Field(default_factory=dict, description="Slots keyed by slot_id")
    offers: Dict[str, ActivityOffer] = Field(default_factory=dict, description="Active offers keyed by offer_id")
    bookings: Dict[str, Booking] = Field(default_factory=dict, description="Bookings keyed by booking_id")
    travellers: Dict[str, Traveller] = Field(default_factory=dict, description="Travellers keyed by traveller_id")
    cancellation_policy_tiers: Dict[str, CancellationPolicyTier] = Field(
        default_factory=_default_cancellation_policy_tiers, description="Policy tiers"
    )
    cancellation_quotes: Dict[str, CancellationQuote] = Field(default_factory=dict, description="Cancellation quotes")
    tags: List[TagInfo] = Field(default_factory=_default_tags, description="Category tags")
    cancellation_reasons: List[dict] = Field(default_factory=_default_cancellation_reasons, description="Reason codes")
    # Counters for deterministic ID generation
    next_offer_number: int = Field(default=0, ge=0, description="Counter for offer IDs")
    next_booking_number: int = Field(default=0, ge=0, description="Counter for booking refs")
    next_quote_number: int = Field(default=0, ge=0, description="Counter for quote IDs")
    next_traveller_number: int = Field(default=0, ge=0, description="Counter for traveller IDs")
    next_hold_number: int = Field(default=0, ge=0, description="Counter for hold IDs")
    next_slot_number: int = Field(default=0, ge=0, description="Counter for dynamically created slot IDs")
    holds: Dict[str, dict] = Field(default_factory=dict, description="Active holds keyed by hold_id")
    offer_hold_counts: Dict[str, int] = Field(default_factory=dict, description="Hold attempts per offer")
    consumed_offer_tokens: List[str] = Field(default_factory=list, description="Tokens that have been used for booking")


DATABASE_SCHEMA = [
    Destination, Supplier, Activity, ProductOption, TicketType, AvailabilitySlot,
    ActivityOffer, Traveller, Booking, CancellationPolicyTier, CancellationQuote,
    TagInfo, ActivityBookingScenario,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class ActivityBooking:
    """Tours and activities marketplace environment."""

    def __init__(self, config: dict):
        self.config = ActivityBookingScenario(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _rng(self) -> random.Random:
        """Deterministic RNG seeded from state counters."""
        seed = f"{self.config.current_time}-{self.config.next_offer_number}-{self.config.next_booking_number}-{self.config.next_quote_number}"
        return random.Random(seed)

    def _check_expired_bookings(self):
        """Auto-expire PENDING bookings older than 48 hours."""
        now = _now_dt(self.config.current_time)
        for bid, bk in self.config.bookings.items():
            if bk.status == "PENDING":
                created = datetime.fromisoformat(bk.created_at.replace("Z", "+00:00"))
                delta = now - created
                if delta.total_seconds() >= 48 * 3600:
                    slot = self.config.availability_slots.get(bk.slot_id)
                    if slot:
                        total_pax = sum(
                            1 for t in self.config.travellers.values()
                            if t.booking_id == bid
                        )
                        if slot.status != "FREESALE":
                            slot.remaining_capacity += total_pax
                            if slot.remaining_capacity > 0 and slot.status == "SOLD_OUT":
                                slot.status = "AVAILABLE"
                    bk.status = "EXPIRED"

    def _update_slot_status(self, slot: AvailabilitySlot):
        """Update slot status based on remaining capacity."""
        if slot.status == "CLOSED" or slot.status == "SOLD_OUT":
            return
        if slot.remaining_capacity <= 0:
            slot.status = "SOLD_OUT"
        elif slot.remaining_capacity < slot.total_capacity * 0.5:
            slot.status = "LIMITED"
        else:
            slot.status = "AVAILABLE"

    def _get_activity(self, activity_code: str) -> Activity:
        act = self.config.activities.get(activity_code)
        if act is None:
            raise ValueError("ACTIVITY_NOT_FOUND")
        return act

    def _get_option(self, option_code: str) -> ProductOption:
        opt = self.config.product_options.get(option_code)
        if opt is None:
            raise ValueError("OPTION_NOT_FOUND")
        return opt

    def _get_slot(self, slot_id: str) -> AvailabilitySlot:
        slot = self.config.availability_slots.get(slot_id)
        if slot is None:
            raise ValueError("SLOT_NOT_FOUND")
        return slot

    def _get_booking_by_ref(self, ref: str) -> Booking:
        for bk in self.config.bookings.values():
            if bk.booking_reference == ref or bk.booking_id == ref:
                return bk
        raise ValueError("BOOKING_NOT_FOUND")

    def _get_ticket_types_for_option(self, option_code: str) -> List[TicketType]:
        return [tt for tt in self.config.ticket_types.values() if tt.option_code == option_code]

    def _get_ticket_type(self, age_band: str, option_code: str) -> Optional[TicketType]:
        for tt in self.config.ticket_types.values():
            if tt.option_code == option_code and tt.age_band == age_band:
                return tt
        return None

    def _find_slots(self, option_code: str, local_date: str) -> List[AvailabilitySlot]:
        matching = [s for s in self.config.availability_slots.values()
                    if s.option_code == option_code and s.local_date == local_date]
        if matching:
            return matching
        opt = self._get_option(option_code)
        act_code = opt.activity_code
        act = self._get_activity(act_code)

        time_map = {
            "EIFFEL1": [("09:00", "11:00"), ("11:00", "13:00"), ("14:00", "16:00")],
            "LOUVRE1": [("09:30", "12:30"), ("13:00", "16:00")],
            "THAMES1": [("19:00", "21:30")],
            "TOWER1": [("10:00", "12:00"), ("13:00", "15:00")],
            "STATUE1": [("08:00", "12:00"), ("12:30", "16:30")],
            "EMPIRE1": [("06:00", "07:30"), ("07:30", "09:00")],
            "COLOS1": [("08:30", "11:30"), ("12:00", "15:00"), ("15:30", "18:30")],
            "VATICAN1": [("08:00", "11:30"), ("13:00", "16:30")],
            "MTFUJI1": [("06:00", "17:00")],
            "SUSHI1": [("10:00", "13:00"), ("14:00", "17:00"), ("18:00", "21:00")],
            "BOATNYC1": [("10:00", "12:00"), ("13:00", "15:00"), ("16:00", "18:00"), ("19:00", "21:00")],
            "BIKEPAR1": [("09:00", "12:30"), ("14:00", "17:30")],
        }
        time_slots = time_map.get(act_code, [("09:00", "12:00")])

        slots = []
        for start_time, end_time in time_slots:
            self.config.next_slot_number += 1
            slot_id = _make_id("SLOT", self.config.next_slot_number)
            capacity = act.max_travelers_per_booking * 3
            slot = AvailabilitySlot(
                slot_id=slot_id, option_code=option_code,
                local_date=local_date, start_time=start_time, end_time=end_time,
                total_capacity=capacity, remaining_capacity=capacity,
                status="AVAILABLE", utc_cutoff_at=None,
            )
            self.config.availability_slots[slot_id] = slot
            slots.append(slot)
        return slots

    def _get_cancellation_tiers(self, activity_code: str) -> List[CancellationPolicyTier]:
        tiers = [t for t in self.config.cancellation_policy_tiers.values()
                 if t.activity_code == activity_code]

        def sort_key(t):
            fd = t.from_days_before
            return -(fd if fd is not None else 999999)
        tiers.sort(key=sort_key)
        return tiers

    def _compute_refund(self, booking: Booking, activity: Activity) -> dict:
        now = self.config.current_time
        slot = self.config.availability_slots.get(booking.slot_id)
        if slot is None:
            return {"refund_amount_cents": 0, "penalty_amount_cents": booking.total_price_cents, "tier_applied": "No slot found"}

        start_dt_str = f"{slot.local_date}T{slot.start_time}:00Z"
        days_before = _days_before(start_dt_str, now)
        total = booking.total_price_cents

        if activity.cancellation_policy_type == "STANDARD":
            if days_before >= 1.0:
                return {"refund_amount_cents": total, "penalty_amount_cents": 0, "tier_applied": "Standard: 100% refund (>=24h)"}
            else:
                return {"refund_amount_cents": 0, "penalty_amount_cents": total, "tier_applied": "Standard: 0% refund (<24h)"}

        elif activity.cancellation_policy_type == "CUSTOM":
            tiers = self._get_cancellation_tiers(activity.activity_code)
            for t in tiers:
                lower = t.to_days_before if t.to_days_before is not None else 0
                upper = t.from_days_before if t.from_days_before is not None else 999999
                if lower <= days_before < upper:
                    refund = int(total * t.refund_percent / 100.0)
                    return {
                        "refund_amount_cents": refund,
                        "penalty_amount_cents": total - refund,
                        "tier_applied": f"Custom: {t.refund_percent}% refund ({lower} <= days < {upper})",
                    }
            return {"refund_amount_cents": 0, "penalty_amount_cents": total, "tier_applied": "Custom: no matching tier"}

        elif activity.cancellation_policy_type == "ALL_SALES_FINAL":
            if activity.cancel_if_bad_weather:
                rng = self._rng()
                if rng.random() < 0.1:
                    return {"refund_amount_cents": total, "penalty_amount_cents": 0, "tier_applied": "Weather exception: 100% refund"}
            if activity.cancel_if_insufficient_travelers:
                rng = self._rng()
                if rng.random() < 0.1:
                    return {"refund_amount_cents": total, "penalty_amount_cents": 0, "tier_applied": "Insufficient travelers exception: 100% refund"}
            return {"refund_amount_cents": 0, "penalty_amount_cents": total, "tier_applied": "All sales final: 0% refund"}

        return {"refund_amount_cents": 0, "penalty_amount_cents": total, "tier_applied": "Unknown policy"}

    def _cancel_booking_internal(self, booking: Booking, reason_code: str, refund_amount_cents: int):
        booking.status = "CANCELLED"
        booking.cancellation_reason = reason_code
        booking.refund_amount_cents = refund_amount_cents
        slot = self.config.availability_slots.get(booking.slot_id)
        if slot and slot.status != "FREESALE":
            total_pax = sum(1 for t in self.config.travellers.values() if t.booking_id == booking.booking_id)
            slot.remaining_capacity += total_pax
            self._update_slot_status(slot)

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def search_activities(
        self,
        destination_code: str,
        check_in: str,
        check_out: Optional[str] = None,
        travellers: Optional[dict] = None,
        activity_codes: Optional[list] = None,
        tags: Optional[list] = None,
        min_rating: Optional[float] = None,
        max_price_cents: Optional[int] = None,
        duration_min: Optional[int] = None,
        duration_max: Optional[int] = None,
        confirmation_type: Optional[str] = None,
        sort_by: str = "PRICE",
        sort_order: str = "ASCENDING",
        currency: str = "USD",
        max_results: int = 20,
    ) -> list:
        """Search for available activities at a destination.

        Args:
            destination_code: 3-letter destination code (e.g., 'PAR').
            check_in: Start date YYYY-MM-DD. Must be today or later.
            check_out: End date YYYY-MM-DD (optional).
            travellers: Breakdown dict {adults, children, infants, seniors, youths}.
            activity_codes: Filter to specific activity codes.
            tags: Filter by category tags.
            min_rating: Minimum rating (1.0-5.0).
            max_price_cents: Maximum total price filter.
            duration_min: Minimum duration in minutes.
            duration_max: Maximum duration in minutes.
            confirmation_type: INSTANT, MANUAL, or None.
            sort_by: PRICE, RATING, or DURATION.
            sort_order: ASCENDING or DESCENDING.
            currency: ISO 4217 currency code.
            max_results: Max results (1-50).

        Returns:
            List of activity summaries with from_price_cents.
        """
        dest = self.config.destinations.get(destination_code)
        if dest is None or not dest.is_active:
            return [{"error": "INVALID_DESTINATION", "message": f"Destination '{destination_code}' not found or inactive"}]

        today = _date_from_str(self.config.current_time[:10])
        check_in_dt = _date_from_str(check_in)
        if check_in_dt < today:
            return [{"error": "PAST_DATE", "message": "Check-in date is in the past"}]

        if check_out:
            check_out_dt = _date_from_str(check_out)
            if check_out_dt < check_in_dt:
                return [{"error": "INVALID_DATE", "message": "Check-out must be >= check-in"}]
            delta = (check_out_dt - check_in_dt).days
            if delta > 365:
                return [{"error": "DATE_RANGE_TOO_LARGE", "message": "Date range exceeds 365 days"}]

        if travellers is not None:
            total = sum(travellers.get(k, 0) for k in ["adults", "children", "infants", "seniors", "youths"])
            if total == 0:
                return [{"error": "INVALID_TRAVELLER_COUNT", "message": "At least one traveller required"}]

        results = []
        for act in self.config.activities.values():
            if not act.is_active:
                continue
            if act.destination_code != destination_code:
                continue
            if activity_codes and act.activity_code not in activity_codes:
                continue
            if tags and not any(t in act.tags for t in tags):
                continue
            if min_rating is not None and (act.rating is None or act.rating < min_rating):
                continue
            if duration_min is not None and act.duration_minutes < duration_min:
                continue
            if duration_max is not None and act.duration_minutes > duration_max:
                continue
            if confirmation_type and act.confirmation_type != confirmation_type:
                continue

            primary_opt = None
            for opt in self.config.product_options.values():
                if opt.activity_code == act.activity_code and opt.default_option:
                    primary_opt = opt
                    break
            if primary_opt is None:
                for opt in self.config.product_options.values():
                    if opt.activity_code == act.activity_code and opt.is_active:
                        primary_opt = opt
                        break
            if primary_opt is None:
                continue

            min_pax = act.min_travelers_per_booking
            ticket_types = [tt for tt in self.config.ticket_types.values()
                            if tt.option_code == primary_opt.option_code]

            if act.pricing_type == "UNIT":
                unit_tt = next((tt for tt in ticket_types if tt.age_band == "TRAVELER"), None)
                from_price = unit_tt.price_cents if unit_tt else 0
            else:
                if ticket_types:
                    # Filter out zero-price tickets (e.g. INFANT) that cannot form a valid group alone
                    meaningful_tts = [tt for tt in ticket_types if tt.price_cents > 0]
                    if meaningful_tts:
                        cheapest_valid = min(tt.price_cents for tt in meaningful_tts)
                        cheapest_tt = next(tt for tt in meaningful_tts if tt.price_cents == cheapest_valid)
                        if cheapest_tt.requires_adult_for_booking:
                            # Need at least one adult/senior in the group
                            adult_tts = [tt for tt in meaningful_tts if tt.age_band in ("ADULT", "SENIOR")]
                            if adult_tts:
                                cheapest_adult = min(tt.price_cents for tt in adult_tts)
                                if min_pax == 1:
                                    from_price = cheapest_adult
                                else:
                                    # 1 adult + (min_pax - 1) cheapest tickets
                                    from_price = cheapest_adult + cheapest_valid * (min_pax - 1)
                            else:
                                from_price = cheapest_valid * min_pax
                        else:
                            from_price = cheapest_valid * min_pax
                    else:
                        from_price = 0
                else:
                    from_price = 0

            if max_price_cents is not None and from_price > max_price_cents:
                continue

            results.append({
                "activity_code": act.activity_code,
                "name": act.name,
                "short_description": act.short_description,
                "duration_minutes": act.duration_minutes,
                "rating": act.rating,
                "review_count": act.review_count,
                "tags": act.tags,
                "from_price_cents": from_price,
                "currency": currency,
                "pricing_type": act.pricing_type,
                "unit_type": act.unit_type,
                "confirmation_type": act.confirmation_type,
                "primary_option_code": primary_opt.option_code,
            })

        reverse = sort_order.upper() == "DESCENDING"
        if sort_by.upper() == "PRICE":
            results.sort(key=lambda r: r["from_price_cents"], reverse=reverse)
        elif sort_by.upper() == "RATING":
            results.sort(key=lambda r: r["rating"] if r["rating"] is not None else 0, reverse=reverse)
        elif sort_by.upper() == "DURATION":
            results.sort(key=lambda r: r["duration_minutes"], reverse=reverse)

        results = results[:min(max_results, 50)]
        return results

    @tool
    def get_activity_details(
        self,
        activity_code: str,
        locale: str = "en",
    ) -> dict:
        """Get full details for a single activity.

        Args:
            activity_code: The activity to fetch.
            locale: Language tag for descriptions.

        Returns:
            Full activity object with nested options, ticket types, policy.
        """
        act = self._get_activity(activity_code)
        if not act.is_active:
            return {"error": "ACTIVITY_INACTIVE", "message": f"Activity '{activity_code}' is inactive"}

        options = []
        for opt in self.config.product_options.values():
            if opt.activity_code == activity_code and opt.is_active:
                ticket_types = []
                for tt in self.config.ticket_types.values():
                    if tt.option_code == opt.option_code:
                        ticket_types.append(tt.model_dump())
                opt_dict = opt.model_dump()
                opt_dict["ticket_types"] = ticket_types
                options.append(opt_dict)

        policy_tiers = [t.model_dump() for t in self._get_cancellation_tiers(activity_code)]

        result = act.model_dump()
        result["product_options"] = options
        result["cancellation_policy_tiers"] = policy_tiers
        return result

    @tool
    def check_availability(
        self,
        activity_code: str,
        option_code: str,
        local_date: str,
        travellers: list,
        currency: str = "USD",
    ) -> list:
        """Real-time availability and pricing for a specific option, date, and passenger mix.

        Args:
            activity_code: The activity code.
            option_code: The product option code.
            local_date: Date YYYY-MM-DD in destination timezone.
            travellers: List of [{age_band, quantity}].
            currency: ISO 4217 currency.

        Returns:
            List of ActivityOffer objects.
        """
        act = self._get_activity(activity_code)
        if not act.is_active:
            return [{"error": "ACTIVITY_NOT_FOUND", "message": "Activity not found or inactive"}]

        opt = self._get_option(option_code)
        if opt.activity_code != activity_code:
            return [{"error": "OPTION_NOT_FOUND", "message": "Option does not belong to this activity"}]
        if not opt.is_active:
            return [{"error": "OPTION_NOT_FOUND", "message": "Option is inactive"}]

        check_in_dt = _date_from_str(local_date)
        now = _now_dt(self.config.current_time)
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if check_in_dt < today:
            return [{"error": "DATE_NOT_AVAILABLE", "message": "Date is in the past"}]
        max_future = today + timedelta(days=365)
        if check_in_dt > max_future:
            return [{"error": "DATE_NOT_AVAILABLE", "message": "Date is more than 365 days in the future"}]

        ticket_types = self._get_ticket_types_for_option(option_code)
        available_bands = {tt.age_band for tt in ticket_types}

        total_travellers = 0
        for t in travellers:
            band = t["age_band"]
            qty = t["quantity"]
            if band not in available_bands:
                return [{"error": "INVALID_AGE_BAND", "message": f"Age band '{band}' not available for this option"}]
            total_travellers += qty

        if total_travellers < act.min_travelers_per_booking:
            return [{"error": "MIN_TRAVELLERS_NOT_MET", "message": f"Minimum {act.min_travelers_per_booking} travellers required"}]
        if total_travellers > act.max_travelers_per_booking:
            return [{"error": "MAX_TRAVELLERS_EXCEEDED", "message": f"Maximum {act.max_travelers_per_booking} travellers allowed"}]

        if act.requires_adult_for_booking:
            has_adult = any(t["age_band"] in ("ADULT", "SENIOR") and t["quantity"] > 0 for t in travellers)
            if not has_adult:
                return [{"error": "ADULT_REQUIRED", "message": "At least one adult or senior traveller is required"}]

        for t in travellers:
            band = t["age_band"]
            qty = t["quantity"]
            tt = self._get_ticket_type(band, option_code)
            if tt:
                if tt.requires_adult_for_booking and qty > 0:
                    has_adult = any(
                        ot["age_band"] in ("ADULT", "SENIOR") and ot["quantity"] > 0
                        for ot in travellers if ot["age_band"] != band
                    )
                    if not has_adult:
                        return [{"error": "ADULT_REQUIRED", "message": f"Band '{band}' requires an adult or senior in the booking"}]
                if qty < tt.min_travelers_per_booking:
                    return [{"error": "MIN_TRAVELLERS_NOT_MET", "message": f"Band '{band}' requires at least {tt.min_travelers_per_booking} travellers"}]
                if qty > tt.max_travelers_per_booking:
                    return [{"error": "MAX_TRAVELLERS_EXCEEDED", "message": f"Band '{band}' max {tt.max_travelers_per_booking} travellers per booking"}]

        slots = self._find_slots(option_code, local_date)
        valid_slots = [s for s in slots if s.status not in ("CLOSED", "SOLD_OUT")]

        if not valid_slots:
            return [{"error": "DATE_NOT_AVAILABLE", "message": "No availability for this date"}]

        rng = self._rng()
        offers = []

        for slot in valid_slots:
            if slot.status == "CLOSED":
                return [{"error": "SLOT_CLOSED", "message": f"Slot {slot.start_time} is closed"}]

            if slot.utc_cutoff_at:
                cutoff = datetime.fromisoformat(slot.utc_cutoff_at.replace("Z", "+00:00"))
                if now > cutoff:
                    return [{"error": "PAST_CUTOFF", "message": f"Slot {slot.start_time} past cutoff time"}]

            if rng.random() < 0.05:
                slot.status = "SOLD_OUT"
                continue

            if slot.status != "FREESALE" and slot.remaining_capacity < total_travellers:
                continue

            ticket_breakdown = []
            total_price = 0

            for t in travellers:
                band = t["age_band"]
                qty = t["quantity"]
                tt = self._get_ticket_type(band, option_code)
                if tt is None:
                    continue
                unit_price = tt.price_cents
                if rng.random() < 0.15:
                    fluctuation = rng.uniform(-0.05, 0.05)
                    unit_price = int(unit_price * (1 + fluctuation))
                subtotal = unit_price * qty
                total_price += subtotal
                ticket_breakdown.append({
                    "ticket_type_id": tt.ticket_type_id,
                    "age_band": band,
                    "quantity": qty,
                    "unit_price_cents": unit_price,
                    "subtotal_cents": subtotal,
                })

            tax = int(total_price * 0.05)
            gross = total_price + tax

            cancel_tiers = []
            for ct in self._get_cancellation_tiers(activity_code):
                cancel_tiers.append({"from_days": ct.from_days_before, "refund_percent": ct.refund_percent})

            self.config.next_offer_number += 1
            offer_id = _make_id("OFF", self.config.next_offer_number)
            expires_at_dt = now + timedelta(minutes=30)
            expires_at_str = expires_at_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            offer_token = f"TOK-{offer_id}-{rng.randint(100000, 999999)}"

            offer = ActivityOffer(
                offer_id=offer_id, activity_code=activity_code, option_code=option_code,
                slot_id=slot.slot_id, ticket_breakdown=ticket_breakdown,
                total_price_cents=total_price, total_tax_cents=tax, total_gross_cents=gross,
                currency=currency, extra_charges_cents=0,
                cancellation_policy_summary={
                    "type": act.cancellation_policy_type,
                    "description": f"{act.cancellation_policy_type} policy",
                    "tiers": cancel_tiers,
                },
                expires_at=expires_at_str, offer_token=offer_token,
            )
            self.config.offers[offer_id] = offer
            offers.append(offer.model_dump())

        if not offers:
            return [{"error": "SOLD_OUT", "message": "No available slots found"}]

        return offers

    @tool
    def hold_availability(
        self,
        offer_id: str,
        expiration_minutes: int = 15,
    ) -> dict:
        """Temporarily hold availability and price for an offer.

        Args:
            offer_id: The offer to hold.
            expiration_minutes: Minutes to hold (max 30).

        Returns:
            Hold object with hold_id, expires_at, price_held_cents.
        """
        offer = self.config.offers.get(offer_id)
        if offer is None:
            return {"error": "OFFER_EXPIRED", "message": "Offer not found or expired"}

        expires_at = datetime.fromisoformat(offer.expires_at.replace("Z", "+00:00"))
        now = _now_dt(self.config.current_time)
        if now > expires_at:
            return {"error": "OFFER_EXPIRED", "message": "Offer has expired"}

        hold_count = self.config.offer_hold_counts.get(offer_id, 0)
        if hold_count >= 3:
            return {"error": "HOLD_LIMIT_REACHED", "message": "Maximum 3 hold attempts per offer"}

        slot = self.config.availability_slots.get(offer.slot_id)
        if slot and slot.status != "FREESALE":
            total_travellers = sum(t["quantity"] for t in offer.ticket_breakdown)
            if slot.remaining_capacity < total_travellers:
                return {"error": "SOLD_OUT", "message": "Not enough remaining capacity"}

        self.config.next_hold_number += 1
        hold_id = _make_id("HOLD", self.config.next_hold_number)
        exp_min = min(expiration_minutes, 30)

        hold_expiry = now + timedelta(minutes=exp_min)
        self.config.holds[hold_id] = {
            "hold_id": hold_id, "offer_id": offer_id,
            "expires_at": hold_expiry.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "price_held_cents": offer.total_gross_cents,
            "currency": offer.currency,
        }
        self.config.offer_hold_counts[offer_id] = hold_count + 1

        return {
            "hold_id": hold_id, "offer_id": offer_id,
            "expires_at": self.config.holds[hold_id]["expires_at"],
            "price_held_cents": offer.total_gross_cents,
            "currency": offer.currency,
        }

    @tool
    def create_booking(
        self,
        offer_id: str,
        travellers: list,
        contact: dict,
        special_requirements: Optional[str] = None,
        hold_id: Optional[str] = None,
    ) -> dict:
        """Create a booking for an activity.

        Args:
            offer_id: Valid, non-expired offer ID.
            travellers: List of [{first_name, last_name, age, age_band, ...}].
            contact: {full_name, email, phone?}.
            special_requirements: Max 2000 chars.
            hold_id: If booking from a hold.

        Returns:
            Full Booking object.
        """
        self._check_expired_bookings()
        offer = self.config.offers.get(offer_id)
        if offer is None:
            return {"error": "OFFER_EXPIRED", "message": "Offer not found"}

        now = _now_dt(self.config.current_time)
        expires_at = datetime.fromisoformat(offer.expires_at.replace("Z", "+00:00"))
        if now > expires_at:
            return {"error": "OFFER_EXPIRED", "message": "Offer has expired"}

        if hold_id:
            hold = self.config.holds.get(hold_id)
            if hold is None:
                return {"error": "HOLD_EXPIRED", "message": "Hold not found"}
            hold_expiry = datetime.fromisoformat(hold["expires_at"].replace("Z", "+00:00"))
            if now > hold_expiry:
                return {"error": "HOLD_EXPIRED", "message": "Hold has expired"}
            if hold["offer_id"] != offer_id:
                return {"error": "HOLD_MISMATCH", "message": "Hold does not match this offer"}

        if offer.offer_token in self.config.consumed_offer_tokens:
            return {"error": "OFFER_EXPIRED", "message": "Offer already used"}

        rng = self._rng()
        slot = self.config.availability_slots.get(offer.slot_id)
        if slot is None:
            return {"error": "SOLD_OUT", "message": "Slot not found"}

        if slot.status != "FREESALE" and rng.random() < 0.03:
            return {"error": "SOLD_OUT", "message": "Availability changed since offer was created"}

        act = self._get_activity(offer.activity_code)
        current_total = 0
        for tb in offer.ticket_breakdown:
            tt = self.config.ticket_types.get(tb["ticket_type_id"])
            if tt:
                current_total += tt.price_cents * tb["quantity"]
        tolerance = 0.02
        max_allowed = int(offer.total_price_cents * (1 + tolerance))
        if current_total > max_allowed:
            return {"error": "PRICE_CHANGED", "message": f"Price changed from {offer.total_price_cents} to {current_total}"}

        total_travellers = len(travellers)
        if total_travellers > 50:
            return {"error": "MAX_TRAVELLERS_EXCEEDED", "message": "Maximum 50 travellers per booking"}

        for t in travellers:
            band = t["age_band"]
            age = t["age"]
            tt_type = self._get_ticket_type(band, offer.option_code)
            if tt_type is None:
                return {"error": "TRAVELLER_AGE_MISMATCH", "message": f"Age band '{band}' not available"}
            if age < tt_type.start_age or age > tt_type.end_age:
                return {"error": "TRAVELLER_AGE_MISMATCH", "message": f"Age {age} not in range {tt_type.start_age}-{tt_type.end_age} for '{band}'"}

        band_counts = {}
        for t in travellers:
            band = t["age_band"]
            band_counts[band] = band_counts.get(band, 0) + 1

        if total_travellers < act.min_travelers_per_booking:
            return {"error": "MIN_TRAVELLERS_NOT_MET", "message": f"Minimum {act.min_travelers_per_booking} travellers required"}
        if total_travellers > act.max_travelers_per_booking:
            return {"error": "MAX_TRAVELLERS_EXCEEDED", "message": f"Maximum {act.max_travelers_per_booking} travellers allowed"}

        if act.requires_adult_for_booking:
            has_adult = any(t["age_band"] in ("ADULT", "SENIOR") for t in travellers)
            if not has_adult:
                return {"error": "ADULT_REQUIRED", "message": "At least one adult or senior required"}

        for band, count in band_counts.items():
            tt = self._get_ticket_type(band, offer.option_code)
            if tt:
                if count < tt.min_travelers_per_booking:
                    return {"error": "MIN_TRAVELLERS_NOT_MET", "message": f"Band '{band}' needs at least {tt.min_travelers_per_booking}"}
                if count > tt.max_travelers_per_booking:
                    return {"error": "MAX_TRAVELLERS_EXCEEDED", "message": f"Band '{band}' max {tt.max_travelers_per_booking}"}
                if tt.requires_adult_for_booking and count > 0:
                    has_adult = any(ot["age_band"] in ("ADULT", "SENIOR") for ot in travellers if ot["age_band"] != band)
                    if not has_adult:
                        return {"error": "ADULT_REQUIRED", "message": f"Band '{band}' requires an adult/senior"}

        for t in travellers:
            for existing_bk in self.config.bookings.values():
                if existing_bk.slot_id == offer.slot_id and existing_bk.status not in ("CANCELLED", "EXPIRED", "FAILED"):
                    for existing_tr in self.config.travellers.values():
                        if existing_tr.booking_id == existing_bk.booking_id:
                            if (existing_tr.first_name == t["first_name"] and
                                existing_tr.last_name == t["last_name"] and
                                existing_tr.age == t["age"]):
                                return {"error": "PASSENGER_MIX_INVALID", "message": "Traveller already booked on this slot"}

        if slot.status != "FREESALE" and slot.remaining_capacity < total_travellers:
            return {"error": "SOLD_OUT", "message": "Not enough remaining capacity"}

        self.config.next_booking_number += 1
        booking_id = _make_id("BKG", self.config.next_booking_number)
        ref = _booking_ref(self.config.next_booking_number)

        is_instant = act.confirmation_type in ("INSTANT", "INSTANT_THEN_MANUAL")
        if is_instant:
            status = "CONFIRMED"
            utc_confirmed = self.config.current_time
            if slot.status != "FREESALE":
                slot.remaining_capacity -= total_travellers
                self._update_slot_status(slot)
        else:
            status = "PENDING"
            utc_confirmed = None

        supplier_ref = None
        if is_instant and rng.random() < 0.7:
            supplier_ref = f"SUP-REF-{ref[3:]}"

        voucher_qr = None
        voucher_url = None
        if is_instant:
            voucher_qr = f"QR-{ref}"
            voucher_url = f"https://vouchers.example.com/{ref}.pdf"

        booking = Booking(
            booking_id=booking_id, booking_reference=ref, status=status,
            activity_code=offer.activity_code, option_code=offer.option_code,
            slot_id=offer.slot_id, offer_token=offer.offer_token,
            supplier_reference=supplier_ref,
            total_price_cents=offer.total_gross_cents, currency=offer.currency,
            contact_full_name=contact["full_name"], contact_email=contact["email"],
            contact_phone=contact.get("phone"),
            special_requirements=special_requirements,
            voucher_qr_code=voucher_qr, voucher_document_url=voucher_url,
            utc_confirmed_at=utc_confirmed, created_at=self.config.current_time,
        )
        self.config.bookings[booking_id] = booking

        if offer.offer_token not in self.config.consumed_offer_tokens:
            self.config.consumed_offer_tokens.append(offer.offer_token)

        for t in travellers:
            self.config.next_traveller_number += 1
            traveller_id = _make_id("TRV", self.config.next_traveller_number)
            tt = self._get_ticket_type(t["age_band"], offer.option_code)
            tr = Traveller(
                traveller_id=traveller_id, booking_id=booking_id,
                first_name=t["first_name"], last_name=t["last_name"], age=t["age"],
                ticket_type_id=tt.ticket_type_id if tt else "",
                passport_number=t.get("passport_number"), nationality=t.get("nationality"),
                contact_email=t.get("email"), contact_phone=t.get("phone"),
            )
            self.config.travellers[traveller_id] = tr

        result = booking.model_dump()
        booking_travellers = [t.model_dump() for t in self.config.travellers.values() if t.booking_id == booking_id]
        result["travellers"] = booking_travellers
        return result

    @tool
    def get_booking(self, booking_reference: str) -> dict:
        """Get full booking details by reference or ID.

        Args:
            booking_reference: Reference code (BR-XXXXXXXXX) or UUID.

        Returns:
            Full Booking object with travellers.
        """
        self._check_expired_bookings()
        try:
            bk = self._get_booking_by_ref(booking_reference)
        except ValueError as e:
            return {"error": "BOOKING_NOT_FOUND", "message": str(e)}
        result = bk.model_dump()
        booking_travellers = [t.model_dump() for t in self.config.travellers.values() if t.booking_id == bk.booking_id]
        result["travellers"] = booking_travellers
        return result

    @tool
    def list_bookings(
        self,
        status: Optional[str] = None,
        destination_code: Optional[str] = None,
        activity_code: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        travel_date_from: Optional[str] = None,
        travel_date_to: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list:
        """List bookings with optional filters.

        Args:
            status: Filter by status.
            destination_code: Filter by destination.
            activity_code: Filter by activity.
            date_from: Created after YYYY-MM-DD.
            date_to: Created before YYYY-MM-DD.
            travel_date_from: Travel date from YYYY-MM-DD.
            travel_date_to: Travel date to YYYY-MM-DD.
            limit: Max results (1-100).
            offset: Pagination offset.

        Returns:
            List of booking summaries.
        """
        self._check_expired_bookings()
        results = []
        for bk in self.config.bookings.values():
            if status and bk.status != status:
                continue
            if activity_code and bk.activity_code != activity_code:
                continue
            if destination_code:
                act = self.config.activities.get(bk.activity_code)
                if not act or act.destination_code != destination_code:
                    continue
            if date_from:
                df = _date_from_str(date_from)
                created = _date_from_str(bk.created_at[:10])
                if created < df:
                    continue
            if date_to:
                dt = _date_from_str(date_to) + timedelta(days=1)
                created = _date_from_str(bk.created_at[:10])
                if created >= dt:
                    continue
            if travel_date_from or travel_date_to:
                slot = self.config.availability_slots.get(bk.slot_id)
                if slot:
                    slot_date = _date_from_str(slot.local_date)
                    if travel_date_from:
                        tdf = _date_from_str(travel_date_from)
                        if slot_date < tdf:
                            continue
                    if travel_date_to:
                        tdt = _date_from_str(travel_date_to) + timedelta(days=1)
                        if slot_date >= tdt:
                            continue

            traveller_count = sum(1 for t in self.config.travellers.values() if t.booking_id == bk.booking_id)
            results.append({
                "booking_id": bk.booking_id, "booking_reference": bk.booking_reference,
                "status": bk.status, "activity_code": bk.activity_code,
                "option_code": bk.option_code, "total_price_cents": bk.total_price_cents,
                "currency": bk.currency, "contact_full_name": bk.contact_full_name,
                "traveller_count": traveller_count, "created_at": bk.created_at,
                "utc_confirmed_at": bk.utc_confirmed_at,
            })

        results.sort(key=lambda r: r["created_at"], reverse=True)
        limit = min(max(1, limit), 100)
        results = results[offset:offset + limit]
        return results

    @tool
    def get_cancellation_quote(self, booking_reference: str) -> dict:
        """Get a cancellation quote showing refund and penalty.

        Args:
            booking_reference: The booking to check.

        Returns:
            CancellationQuote object.
        """
        self._check_expired_bookings()
        try:
            bk = self._get_booking_by_ref(booking_reference)
        except ValueError as e:
            return {"error": "BOOKING_NOT_FOUND", "message": str(e)}

        if bk.status == "CANCELLED":
            return {"error": "BOOKING_ALREADY_CANCELLED", "message": "Booking is already cancelled"}
        if bk.status == "REDEEMED":
            return {"error": "BOOKING_REDEEMED", "message": "Booking already redeemed"}

        slot = self.config.availability_slots.get(bk.slot_id)
        if slot:
            start_dt_str = f"{slot.local_date}T{slot.start_time}:00Z"
            hours_before = _hours_before(start_dt_str, self.config.current_time)
            if hours_before < 0:
                return {"error": "PAST_TRAVEL_DATE", "message": "Travel date has passed; contact support"}

        act = self._get_activity(bk.activity_code)
        refund_info = self._compute_refund(bk, act)

        self.config.next_quote_number += 1
        quote_id = _make_id("QTE", self.config.next_quote_number)
        now = _now_dt(self.config.current_time)
        expires_at = now + timedelta(minutes=15)

        quote = CancellationQuote(
            quote_id=quote_id, booking_id=bk.booking_id,
            refund_amount_cents=refund_info["refund_amount_cents"],
            penalty_amount_cents=refund_info["penalty_amount_cents"],
            tier_applied=refund_info["tier_applied"],
            expires_at=expires_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        self.config.cancellation_quotes[quote_id] = quote
        return quote.model_dump()

    @tool
    def cancel_booking(
        self,
        booking_reference: str,
        quote_id: str,
        reason_code: str,
        confirm: bool,
    ) -> dict:
        """Cancel a booking with a valid quote and reason.

        Args:
            booking_reference: Booking to cancel.
            quote_id: Valid, non-expired cancellation quote ID.
            reason_code: One of the cancellation reason codes.
            confirm: Must be true.

        Returns:
            Cancellation result.
        """
        self._check_expired_bookings()
        if not confirm:
            return {"error": "INVALID_CONFIRMATION", "message": "confirm must be true"}

        try:
            bk = self._get_booking_by_ref(booking_reference)
        except ValueError as e:
            return {"error": "BOOKING_NOT_FOUND", "message": str(e)}

        if bk.status == "CANCELLED":
            return {"error": "BOOKING_ALREADY_CANCELLED", "message": "Booking is already cancelled"}
        if bk.status == "REDEEMED":
            return {"error": "BOOKING_REDEEMED", "message": "Booking already redeemed"}

        quote = self.config.cancellation_quotes.get(quote_id)
        if quote is None:
            return {"error": "QUOTE_INVALID", "message": "Quote not found"}
        if quote.booking_id != bk.booking_id:
            return {"error": "QUOTE_INVALID", "message": "Quote does not match this booking"}

        now = _now_dt(self.config.current_time)
        quote_expiry = datetime.fromisoformat(quote.expires_at.replace("Z", "+00:00"))
        if now > quote_expiry:
            return {"error": "QUOTE_EXPIRED", "message": "Quote has expired"}

        valid_reasons = {r["reason_code"] for r in self.config.cancellation_reasons}
        if reason_code not in valid_reasons:
            return {"error": "INVALID_REASON_CODE", "message": f"Invalid reason code: {reason_code}"}

        slot = self.config.availability_slots.get(bk.slot_id)
        if slot:
            start_dt_str = f"{slot.local_date}T{slot.start_time}:00Z"
            hours_before = _hours_before(start_dt_str, self.config.current_time)
            if hours_before < 0:
                return {"error": "POST_TRAVEL", "message": "Travel date has passed; contact support"}

        refund_amount = 0 if bk.status == "PENDING" else quote.refund_amount_cents
        self._cancel_booking_internal(bk, reason_code, refund_amount)

        return {
            "booking_id": bk.booking_id, "status": "CANCELLED",
            "refund_amount_cents": refund_amount,
            "cancellation_reference": f"CNCL-{bk.booking_reference[3:]}",
        }

    @tool
    def get_cancellation_reasons(self) -> list:
        """Get the list of valid cancellation reason codes.

        Returns:
            List of {reason_code, reason_text}.
        """
        return self.config.cancellation_reasons

    @tool
    def modify_booking(
        self,
        booking_reference: str,
        mode: str = "SIMULATION",
        new_option_code: Optional[str] = None,
        new_local_date: Optional[str] = None,
        new_start_time: Optional[str] = None,
        traveller_changes: Optional[list] = None,
        new_special_requirements: Optional[str] = None,
    ) -> dict:
        """Modify an existing booking (simulate or execute).

        Args:
            booking_reference: Booking to modify.
            mode: SIMULATION or UPDATE.
            new_option_code: Change to a different option.
            new_local_date: New date YYYY-MM-DD.
            new_start_time: New start time HH:MM.
            traveller_changes: Updated traveller details.
            new_special_requirements: Updated special requirements.

        Returns:
            SIMULATION -> {current_total_cents, ...} or UPDATE -> new Booking.
        """
        self._check_expired_bookings()
        try:
            bk = self._get_booking_by_ref(booking_reference)
        except ValueError as e:
            return {"error": "BOOKING_NOT_FOUND", "message": str(e)}

        act = self._get_activity(bk.activity_code)
        if act.cancellation_policy_type == "ALL_SALES_FINAL":
            return {"error": "NON_REFUNDABLE", "message": "All sales final bookings cannot be modified"}

        slot = self.config.availability_slots.get(bk.slot_id)
        if slot:
            start_dt_str = f"{slot.local_date}T{slot.start_time}:00Z"
            hours_before = _hours_before(start_dt_str, self.config.current_time)
            if hours_before < 24:
                return {"error": "PAST_MODIFICATION_WINDOW", "message": "Modifications must be >=24h before start time"}

        if mode == "SIMULATION":
            return {
                "current_total_cents": bk.total_price_cents,
                "new_total_cents": bk.total_price_cents,
                "change_fee_cents": 0,
                "difference_cents": 0,
                "is_possible": True,
            }
        elif mode == "UPDATE":
            self._cancel_booking_internal(bk, "CS.WRONG_DATE", bk.total_price_cents)
            return {
                "error": "MODIFICATION_PARTIAL",
                "message": "Original booking cancelled. Please create a new booking via check_availability + create_booking.",
                "original_cancelled": bk.booking_reference,
            }
        return {"error": "INVALID_MODE", "message": "Mode must be SIMULATION or UPDATE"}

    @tool
    def get_supplier_confirmation(self, booking_reference: str) -> dict:
        """Poll for async supplier confirmation on MANUAL-confirmation bookings.

        Args:
            booking_reference: The booking to check.

        Returns:
            {booking_reference, status, supplier_reference}.
        """
        self._check_expired_bookings()
        try:
            bk = self._get_booking_by_ref(booking_reference)
        except ValueError as e:
            return {"error": "BOOKING_NOT_FOUND", "message": str(e)}

        act = self._get_activity(bk.activity_code)
        if act.confirmation_type not in ("MANUAL",):
            return {"error": "INSTANT_CONFIRMATION", "message": "Not a manual-confirmation booking"}

        if bk.status != "PENDING":
            return {
                "booking_reference": bk.booking_reference,
                "status": bk.status,
                "supplier_reference": bk.supplier_reference,
            }

        bk.supplier_poll_count += 1
        rng = self._rng()

        if bk.supplier_poll_count >= 2:
            if rng.random() < 0.7:
                bk.status = "CONFIRMED"
                bk.utc_confirmed_at = self.config.current_time
                bk.supplier_reference = f"SUP-REF-{rng.randint(10000, 99999)}"
                slot = self.config.availability_slots.get(bk.slot_id)
                if slot and slot.status != "FREESALE":
                    total_pax = sum(1 for t in self.config.travellers.values() if t.booking_id == bk.booking_id)
                    slot.remaining_capacity = max(0, slot.remaining_capacity - total_pax)
                    self._update_slot_status(slot)
                bk.voucher_qr_code = f"QR-{bk.booking_reference}"
                bk.voucher_document_url = f"https://vouchers.example.com/{bk.booking_reference}.pdf"
                return {
                    "booking_reference": bk.booking_reference,
                    "status": "CONFIRMED",
                    "supplier_reference": bk.supplier_reference,
                }
            else:
                bk.status = "FAILED"
                return {
                    "booking_reference": bk.booking_reference,
                    "status": "REJECTED",
                    "supplier_reference": None,
                }

        return {
            "booking_reference": bk.booking_reference,
            "status": "PENDING",
            "supplier_reference": None,
        }

    @tool
    def list_destinations(
        self,
        country_code: Optional[str] = None,
        search: Optional[str] = None,
    ) -> list:
        """Get all supported destinations.

        Args:
            country_code: Filter by ISO alpha-2 country code.
            search: Search by name (partial match).

        Returns:
            List of Destination objects.
        """
        results = []
        for dest in self.config.destinations.values():
            if not dest.is_active:
                continue
            if country_code and dest.country_code != country_code:
                continue
            if search and search.lower() not in dest.name.lower():
                continue
            results.append(dest.model_dump())
        results.sort(key=lambda d: d["name"])
        return results

    @tool
    def get_tags(self) -> list:
        """Get all category/feature tags for filtering.

        Returns:
            List of {tag_id, name, parent_tag_id}.
        """
        return [t.model_dump() for t in self.config.tags]


TOOL_CLASS = ActivityBooking
