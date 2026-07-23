"""
CinemaPro — Movie Theater Ticket Booking & Concessions Platform
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Entity Models
# ---------------------------------------------------------------------------

class Movie(BaseModel):
    id: str = Field(..., description="Unique movie identifier")
    name: str = Field(..., max_length=200, description="Full movie title")
    sortable_name: str = Field(..., max_length=200, description="Sortable title (leading articles moved)")
    synopsis: str = Field(..., max_length=2000, description="Plot summary")
    genre: str = Field(..., description="Primary genre: ACTION, COMEDY, DRAMA, HORROR, SCI_FI, THRILLER, ROMANCE, ANIMATION, DOCUMENTARY, OTHER")
    mpaa_rating: str = Field(..., description="MPAA rating: G, PG, PG-13, R, NC-17, NR")
    rating_descriptors: Optional[str] = Field(default=None, max_length=500, description="Content descriptors")
    runtime_minutes: int = Field(..., ge=1, le=600, description="Feature film duration")
    release_date_utc: str = Field(..., description="Public release date (ISO 8601)")
    distributor_code: Optional[str] = Field(default=None, max_length=20, description="Distributor identifier")
    imdb_id: Optional[str] = Field(default=None, pattern=r"^tt\d+$", description="IMDb identifier")
    poster_url: Optional[str] = Field(default=None, description="Movie poster URL")
    trailer_url: Optional[str] = Field(default=None, description="Movie trailer URL")
    has_scheduled_showtimes: bool = Field(default=False, description="Whether showtimes are scheduled")
    is_now_playing: bool = Field(default=False, description="Available in theatres now")
    is_coming_soon: bool = Field(default=False, description="Pre-release")
    active: bool = Field(default=True, description="Whether movie is active")


class Theatre(BaseModel):
    id: str = Field(..., description="Unique theatre identifier")
    name: str = Field(..., max_length=150, description="Theatre brand name")
    long_name: str = Field(..., max_length=300, description="Full theatre name with location")
    slug: str = Field(..., max_length=100, description="URL slug")
    address_line_1: str = Field(..., max_length=200, description="Street address")
    address_line_2: Optional[str] = Field(default=None, max_length=200, description="Suite/floor")
    city: str = Field(..., max_length=100, description="City")
    state: str = Field(..., max_length=50, description="State/province code")
    postal_code: str = Field(..., max_length=20, description="ZIP/Postal code")
    country: str = Field(default="US", max_length=2, description="ISO 3166-1 alpha-2")
    latitude: float = Field(..., ge=-90, le=90, description="Latitude")
    longitude: float = Field(..., ge=-180, le=180, description="Longitude")
    timezone: str = Field(..., description="IANA timezone")
    utc_offset: str = Field(..., pattern=r"^[+-]\d{2}:\d{2}$", description="UTC offset")
    phone_number: Optional[str] = Field(default=None, description="Phone number (E.164)")
    is_closed: bool = Field(default=False, description="Whether permanently closed")
    market_id: Optional[str] = Field(default=None, max_length=50, description="Market identifier")
    brand: Optional[str] = Field(default=None, max_length=100, description="Sub-brand")
    amenities: List[str] = Field(default_factory=list, description="Feature flags")


class Screen(BaseModel):
    id: str = Field(..., description="Unique screen identifier")
    theatre_id: str = Field(..., description="FK to Theatre")
    screen_number: int = Field(..., ge=1, description="Local screen number")
    name: Optional[str] = Field(default=None, max_length=100, description="Screen name")
    premium_format: str = Field(default="STANDARD", description="STANDARD, IMAX, DOLBY_CINEMA, REAL_D_3D, IMAX_3D, D_BOX, RPX")
    is_allocated_seating: bool = Field(default=True, description="Whether seats can be pre-selected")
    seat_layout_id: str = Field(..., description="FK to SeatLayout")
    accessibility_features: List[str] = Field(default_factory=list, description="Accessibility features")


class Seat(BaseModel):
    row: int = Field(..., ge=0, description="Row index (0-based)")
    column: int = Field(..., ge=0, description="Column index (0-based)")
    seat_name: str = Field(..., max_length=10, description="Display name (e.g., A1)")
    type: str = Field(..., description="CanReserve, NotASeat, Blocked, Wheelchair, Companion, GeneralAdmission, NA, LoveSeatLeft, LoveSeatRight")
    seat_tier: str = Field(default="Standard", description="Value, Standard, Premier, or empty")
    wheelchair_linked_seat_id: Optional[str] = Field(default=None, description="If Companion, linked Wheelchair seat ID")
    sofa_group_id: Optional[str] = Field(default=None, description="If LoveSeat, groups paired seats")


class SeatLayout(BaseModel):
    id: str = Field(..., description="Unique layout identifier")
    screen_id: str = Field(..., description="FK to Screen")
    version_number: int = Field(default=1, ge=1, description="Layout version")
    rows: int = Field(..., ge=1, le=100, description="Number of rows")
    columns: int = Field(..., ge=1, le=100, description="Number of columns")
    seats: List[Seat] = Field(..., description="All seats in layout")
    created_at: str = Field(..., description="Layout creation timestamp (ISO 8601)")


class Showtime(BaseModel):
    id: str = Field(..., description="Unique showtime identifier")
    movie_id: str = Field(..., description="FK to Movie")
    screen_id: str = Field(..., description="FK to Screen")
    theatre_id: str = Field(..., description="FK to Theatre")
    performance_number: int = Field(..., description="Performance number")
    show_date_time_utc: str = Field(..., description="Screening start (ISO 8601)")
    show_date_time_local: str = Field(..., description="Local screening start (ISO 8601)")
    sell_until_date_time_utc: str = Field(..., description="Online sales deadline (ISO 8601)")
    trailer_duration_minutes: int = Field(default=15, ge=0, le=45, description="Pre-show content duration")
    cleanup_duration_minutes: int = Field(default=15, ge=0, le=30, description="Post-show cleanup")
    feature_start_date_time_utc: str = Field(..., description="Feature start = show + trailers (ISO 8601)")
    feature_end_date_time_utc: str = Field(..., description="Feature end = feature_start + runtime (ISO 8601)")
    is_allocated_seating: bool = Field(default=True, description="Supports seat selection")
    seat_layout_id: str = Field(..., description="FK to SeatLayout for this showtime")
    status: str = Field(default="SCHEDULED", description="SCHEDULED, ON_SALE, SOLD_OUT, CANCELLED")
    attributes: List[str] = Field(default_factory=list, description="Premium format flags")
    created_at: str = Field(..., description="Record creation timestamp (ISO 8601)")


class TicketType(BaseModel):
    id: str = Field(..., description="Unique ticket type identifier")
    code: str = Field(..., max_length=20, description="Short code (e.g., ADULT)")
    name: str = Field(..., max_length=100, description="Display name")
    description: Optional[str] = Field(default=None, max_length=500, description="Eligibility description")
    min_age: Optional[int] = Field(default=None, ge=0, description="Minimum age")
    max_age: Optional[int] = Field(default=None, ge=0, description="Maximum age")
    active: bool = Field(default=True, description="Whether available")


class TicketPrice(BaseModel):
    id: str = Field(..., description="Unique price identifier")
    showtime_id: str = Field(..., description="FK to Showtime")
    ticket_type_id: str = Field(..., description="FK to TicketType")
    area_category_code: str = Field(default="DEFAULT", max_length=20, description="Sightline zone (VALUE, STANDARD, PREMIER)")
    price_including_tax: float = Field(..., ge=0, description="Price including tax")
    price_excluding_tax: float = Field(..., ge=0, description="Price before tax")
    tax_amount: float = Field(default=0.0, ge=0, description="Tax component")
    booking_fee_including_tax: float = Field(default=0.0, ge=0, description="Online booking fee")
    is_default: bool = Field(default=False, description="Default price for showtime")
    restrictions: List[str] = Field(default_factory=list, description="Restriction types")
    reward_id: Optional[str] = Field(default=None, description="If MemberReward restriction, which Reward")
    active: bool = Field(default=True, description="Whether current")


class ConcessionModifierGroup(BaseModel):
    id: str = Field(..., description="Unique modifier group identifier")
    name: str = Field(..., max_length=100, description="Display name")
    is_required: bool = Field(default=True, description="Whether selection is mandatory")
    max_selections: int = Field(default=1, ge=1, description="Maximum choices")
    options: List[dict] = Field(default_factory=list, description="ModifierOption dicts")


class ConcessionProduct(BaseModel):
    id: str = Field(..., description="Unique product identifier")
    theatre_id: str = Field(..., description="FK to Theatre")
    name: str = Field(..., max_length=200, description="Display name")
    description: Optional[str] = Field(default=None, max_length=1000, description="Description")
    category: str = Field(..., max_length=100, description="Category")
    group: Optional[str] = Field(default=None, max_length=100, description="Sub-group")
    price: float = Field(..., ge=0, description="Price including tax")
    estimated_price_with_fees: float = Field(..., ge=0, description="Price with estimated fees")
    tax: float = Field(default=0.0, ge=0, description="Tax component")
    sku: str = Field(..., max_length=50, description="SKU")
    prep_time_minutes: int = Field(default=5, ge=0, description="Preparation time")
    is_combo: bool = Field(default=False, description="Whether this is a combo")
    combo_component_ids: List[str] = Field(default_factory=list, description="If combo, constituent product IDs")
    modifier_group_ids: List[str] = Field(default_factory=list, description="Modifier group IDs")
    upsell_group_id: Optional[str] = Field(default=None, description="Upsell suggestion group")
    image_small_url: Optional[str] = Field(default=None, description="Small product image URL")
    image_large_url: Optional[str] = Field(default=None, description="Large product image URL")
    disabled_thru_date: Optional[str] = Field(default=None, description="If disabled, expiry of disablement")
    active: bool = Field(default=True, description="Whether available")


class Order(BaseModel):
    id: str = Field(..., description="Unique order identifier")
    status: str = Field(default="Pending", description="Pending, InProgress, Submitted, Fulfilled, Errored, RefundInProgress, Refunded, PartiallyRefunded, Cancelled, Abandoned")
    theatre_id: str = Field(..., description="FK to Theatre")
    customer_email: Optional[str] = Field(default=None, max_length=200, description="Contact email")
    customer_phone: Optional[str] = Field(default=None, description="Contact phone (E.164)")
    subtotal: float = Field(default=0.0, ge=0, description="Sum of item prices before tax/fees")
    tax: float = Field(default=0.0, ge=0, description="Total tax amount")
    booking_fees: float = Field(default=0.0, ge=0, description="Total convenience/booking fees")
    savings: float = Field(default=0.0, ge=0, description="Discounts and waived fees")
    total: float = Field(default=0.0, ge=0, description="Grand total")
    paid: float = Field(default=0.0, ge=0, description="Amount covered by payments")
    expires_at: str = Field(..., description="Timestamp when order auto-cancels (ISO 8601)")
    created_date_utc: str = Field(..., description="Creation timestamp (ISO 8601)")
    submitted_date_utc: Optional[str] = Field(default=None, description="Submission timestamp")
    confirmation_url: Optional[str] = Field(default=None, description="Confirmation page URL")
    loyalty_card_number: Optional[str] = Field(default=None, description="Associated loyalty card")
    amc_account_id: Optional[str] = Field(default=None, description="Associated account ID")


class OrderLineItem(BaseModel):
    id: str = Field(..., description="Unique line item identifier")
    order_id: str = Field(..., description="FK to Order")
    line_number: int = Field(..., ge=1, description="Display line number")
    item_type: str = Field(..., description="TICKET or CONCESSION")
    quantity: int = Field(default=1, ge=1, description="Quantity")
    unit_price: float = Field(..., ge=0, description="Price per unit")
    total_price: float = Field(..., ge=0, description="quantity * unit_price")
    ticket_type_id: Optional[str] = Field(default=None, description="If TICKET, FK to TicketType")
    showtime_id: Optional[str] = Field(default=None, description="If TICKET, FK to Showtime")
    seat_row: Optional[int] = Field(default=None, description="If TICKET, selected seat row")
    seat_column: Optional[int] = Field(default=None, description="If TICKET, selected seat column")
    seat_name: Optional[str] = Field(default=None, description="If TICKET, selected seat name")
    seat_tier: Optional[str] = Field(default=None, description="If TICKET, seat Sightline tier")
    premium_surcharge: float = Field(default=0.0, description="If TICKET, premium format surcharge")
    concession_product_id: Optional[str] = Field(default=None, description="If CONCESSION, FK to ConcessionProduct")
    modifier_choices: Optional[List[str]] = Field(default=None, description="If CONCESSION, selected modifier option IDs")
    delivery_method: str = Field(default="EXPRESS_PICKUP", description="EXPRESS_PICKUP, DELIVERY_TO_SEAT, THEATRE_PURCHASE")
    delivery_time_id: Optional[str] = Field(default=None, description="If DELIVERY_TO_SEAT, slot ID")
    is_refunded: bool = Field(default=False, description="Whether refunded")
    refunded_amount: Optional[float] = Field(default=None, description="Amount refunded")


class Payment(BaseModel):
    id: str = Field(..., description="Unique payment identifier")
    order_id: str = Field(..., description="FK to Order")
    line_number: int = Field(..., ge=1, description="Payment sequence number")
    type: str = Field(..., description="CREDIT_CARD, LOYALTY_POINTS, GIFT_CARD, STORED_VALUE")
    amount: float = Field(..., ge=0, description="Amount tendered")
    card_type: Optional[str] = Field(default=None, description="If CREDIT_CARD: VISA, MASTERCARD, AMEX, DISCOVER")
    last_four: Optional[str] = Field(default=None, pattern=r"^\d{4}$", description="Last 4 digits")
    token: Optional[str] = Field(default=None, description="Payment token")
    gift_card_number: Optional[str] = Field(default=None, description="If GIFT_CARD, card number")
    loyalty_points_used: Optional[int] = Field(default=None, description="If LOYALTY_POINTS, points redeemed")
    status: str = Field(default="AUTHORIZED", description="AUTHORIZED, CAPTURED, REFUNDED, FAILED")
    created_at: str = Field(..., description="Payment creation timestamp (ISO 8601)")


class LoyaltyAccount(BaseModel):
    id: str = Field(..., description="Unique account identifier")
    card_number: str = Field(..., max_length=20, description="Loyalty card number")
    tier: str = Field(default="INSIDER", description="INSIDER, PREMIER, A_LIST")
    first_name: str = Field(..., max_length=100, description="First name")
    last_name: str = Field(..., max_length=100, description="Last name")
    email: str = Field(..., max_length=200, description="Email")
    phone: Optional[str] = Field(default=None, description="Phone (E.164)")
    points_balance: int = Field(default=0, ge=0, description="Current available points")
    points_earned_lifetime: int = Field(default=0, ge=0, description="Total points earned")
    status: str = Field(default="Active", description="Active, Inactive, Closed")
    is_earn_enabled: bool = Field(default=True, description="Can earn points")
    is_redeem_enabled: bool = Field(default=True, description="Can redeem points")
    favorite_theatre_id: Optional[str] = Field(default=None, description="Preferred theatre")
    birth_date: Optional[str] = Field(default=None, description="Birth date (ISO 8601)")
    created_at: str = Field(..., description="Account creation date (ISO 8601)")
    expires_at: Optional[str] = Field(default=None, description="Points expiry date (ISO 8601)")
    point_batches: List[dict] = Field(default_factory=list, description="FIFO point batches for expiration tracking")


class Reward(BaseModel):
    id: str = Field(..., description="Unique reward identifier")
    name: str = Field(..., max_length=200, description="Display name")
    description: Optional[str] = Field(default=None, max_length=500, description="Description")
    type: str = Field(..., description="FREE_TICKET, DISCOUNTED_TICKET, FREE_CONCESSION, DISCOUNTED_CONCESSION, POINTS_MULTIPLIER")
    points_cost: int = Field(..., ge=0, description="Points needed to redeem")
    ticket_type_id: Optional[str] = Field(default=None, description="If ticket reward, applicable ticket type")
    concession_product_id: Optional[str] = Field(default=None, description="If concession reward, applicable product")
    discount_percentage: Optional[float] = Field(default=None, description="If discount, percentage off")
    discount_amount: Optional[float] = Field(default=None, description="If fixed discount, amount off")
    applicable_tiers: List[str] = Field(default_factory=list, description="Which loyalty tiers can use this")
    active: bool = Field(default=True, description="Whether available")


class ConcessionDeliveryTime(BaseModel):
    id: str = Field(..., description="Unique slot identifier")
    showtime_id: str = Field(..., description="FK to Showtime")
    delivery_date_time_utc: str = Field(..., description="Delivery time (ISO 8601)")
    delivery_date_time_local: str = Field(..., description="Local delivery time (ISO 8601)")
    available_slots: int = Field(..., ge=0, description="Remaining capacity")
    is_default: bool = Field(default=False, description="Default suggested time")


# ---------------------------------------------------------------------------
# Default Reference Data
# ---------------------------------------------------------------------------

def _build_default_movies() -> Dict[str, Movie]:
    data = [
        ("mov-1", "Starfall: The Awakening", "Starfall: The Awakening", "A cosmic journey begins as ancient artifacts awaken across the galaxy.", "SCI_FI", "PG-13", None, 148, "2026-06-19"),
        ("mov-2", "The Last Detective", "Last Detective, The", "A retired detective is pulled back into a case that hits too close to home.", "THRILLER", "R", "Sequences of violence, language throughout", 132, "2026-06-12"),
        ("mov-3", "Ocean's Whisper", "Ocean's Whisper", "A marine biologist discovers a secret communication network among ocean creatures.", "DRAMA", "PG", None, 118, "2026-05-29"),
        ("mov-4", "Laugh Factory 3", "Laugh Factory 3", "The comedy troupe returns for their biggest laughs yet.", "COMEDY", "PG-13", "Crude humor, suggestive material", 96, "2026-06-26"),
        ("mov-5", "Midnight Coven", "Midnight Coven", "A group of teens stumbles upon a witch's coven in the woods.", "HORROR", "R", "Horror violence, gore, language", 108, "2026-06-05"),
        ("mov-6", "Dragon Realm", "Dragon Realm", "A young dragon must find the courage to save their magical kingdom.", "ANIMATION", "G", None, 92, "2026-06-12"),
        ("mov-7", "Circuit Breaker", "Circuit Breaker", "A hacker races against time to prevent a global cyber catastrophe.", "ACTION", "PG-13", "Intense action sequences, brief language", 135, "2026-07-03"),
        ("mov-8", "Echoes of Tomorrow", "Echoes of Tomorrow", "Time travelers from the future arrive with a dire warning.", "SCI_FI", "PG-13", "Sci-fi violence, thematic elements", 142, "2026-07-10"),
        ("mov-9", "The Art of Falling", "Art of Falling, The", "Two dancers from rival schools find love on the competition stage.", "ROMANCE", "PG-13", "Romantic themes, mild language", 104, "2026-06-19"),
        ("mov-10", "Desert Storm", "Desert Storm", "An elite squad navigates enemy territory on a high-stakes rescue mission.", "ACTION", "R", "Strong violence, language", 128, "2026-05-22"),
        ("mov-11", "Pixel Perfect", "Pixel Perfect", "A video game character comes to life and must find their way back home.", "COMEDY", "PG", None, 88, "2026-05-15"),
        ("mov-12", "Shadow Protocol", "Shadow Protocol", "A covert agent uncovers a conspiracy within their own agency.", "THRILLER", "R", "Violence, sexual content, language", 140, "2026-07-17"),
        ("mov-13", "The Cookie Thief", "Cookie Thief, The", "A mischievous cookie bandit causes chaos in a tiny village.", "ANIMATION", "G", None, 78, "2026-06-05"),
        ("mov-14", "Among the Stars", "Among the Stars", "A breathtaking documentary about the life cycle of stars.", "DOCUMENTARY", "G", None, 95, "2026-05-08"),
        ("mov-15", "Neon Nights", "Neon Nights", "A jazz musician navigates love and loss in 1980s Tokyo.", "DRAMA", "R", "Drug use, language, sexual content", 121, "2026-07-24"),
    ]
    movies = {}
    for i, (mid, name, sortable, synopsis, genre, mpaa, desc, runtime, release) in enumerate(data):
        imdb_id = f"tt{1000000 + i}"
        movies[mid] = Movie(
            id=mid, name=name, sortable_name=sortable, synopsis=synopsis,
            genre=genre, mpaa_rating=mpaa, rating_descriptors=desc,
            runtime_minutes=runtime, release_date_utc=release,
            distributor_code="DIST01", imdb_id=imdb_id,
            poster_url=f"https://cinemapro.example/posters/{mid}.jpg",
            trailer_url=f"https://cinemapro.example/trailers/{mid}.mp4",
            has_scheduled_showtimes=True,
            is_now_playing=release <= "2026-06-15",
            is_coming_soon=release > "2026-06-15",
            active=True,
        )
    return movies


def _build_default_theatres() -> Dict[str, Theatre]:
    data = [
        ("thr-1", "AMC Empire 25", "AMC Empire 25 - New York, NY", "amc-empire-25", "234 W 42nd St", None, "New York", "NY", "10036", 40.7579, -73.9888, "America/New_York", "-05:00", "+12123980000", "new-york-city", None, ["IMAX", "DOLBY_CINEMA", "REAL_D_3D", "RESERVED_SEATING"]),
        ("thr-2", "AMC Lincoln Square 13", "AMC Lincoln Square 13 - New York, NY", "amc-lincoln-square-13", "1998 Broadway", None, "New York", "NY", "10023", 40.7740, -73.9820, "America/New_York", "-05:00", "+12123365000", "new-york-city", None, ["IMAX", "DOLBY_CINEMA", "RESERVED_SEATING"]),
        ("thr-3", "AMC Burbank 16", "AMC Burbank 16 - Burbank, CA", "amc-burbank-16", "125 E Palm Ave", None, "Burbank", "CA", "91502", 34.1808, -118.3090, "America/Los_Angeles", "-08:00", "+18188467500", "los-angeles", None, ["IMAX", "REAL_D_3D", "D_BOX", "RESERVED_SEATING"]),
        ("thr-4", "AMC Century City 15", "AMC Century City 15 - Los Angeles, CA", "amc-century-city-15", "10250 Santa Monica Blvd", None, "Los Angeles", "CA", "90067", 34.0594, -118.4179, "America/Los_Angeles", "-08:00", "+13105531234", "los-angeles", None, ["DOLBY_CINEMA", "REAL_D_3D", "RESERVED_SEATING"]),
        ("thr-5", "AMC River East 21", "AMC River East 21 - Chicago, IL", "amc-river-east-21", "322 E Illinois St", None, "Chicago", "IL", "60611", 41.8917, -87.6198, "America/Chicago", "-06:00", "+13125960333", "chicago", None, ["IMAX", "DOLBY_CINEMA", "REAL_D_3D", "RESERVED_SEATING"]),
        ("thr-6", "AMC Metreon 16", "AMC Metreon 16 - San Francisco, CA", "amc-metreon-16", "301 4th St", None, "San Francisco", "CA", "94103", 37.7849, -122.4034, "America/Los_Angeles", "-08:00", "+14155377000", "san-francisco", None, ["IMAX", "DOLBY_CINEMA", "REAL_D_3D", "D_BOX", "RESERVED_SEATING"]),
        ("thr-7", "AMC Georgetown 14", "AMC Georgetown 14 - Washington, DC", "amc-georgetown-14", "3111 K St NW", None, "Washington", "DC", "20007", 38.9027, -77.0618, "America/New_York", "-05:00", "+12022958000", "washington-dc", None, ["IMAX", "REAL_D_3D", "RESERVED_SEATING"]),
        ("thr-8", "AMC Boston Common 19", "AMC Boston Common 19 - Boston, MA", "amc-boston-common-19", "175 Tremont St", None, "Boston", "MA", "02111", 42.3533, -71.0646, "America/New_York", "-05:00", "+16174235999", "boston", None, ["IMAX", "DOLBY_CINEMA", "REAL_D_3D", "RESERVED_SEATING"]),
        ("thr-9", "AMC Houston 8", "AMC Houston 8 - Houston, TX", "amc-houston-8", "510 Texas St", None, "Houston", "TX", "77002", 29.7604, -95.3698, "America/Chicago", "-06:00", "+17132212345", "houston", None, ["REAL_D_3D", "RESERVED_SEATING"]),
        ("thr-10", "AMC Northpark 15", "AMC Northpark 15 - Dallas, TX", "amc-northpark-15", "8687 N Central Expy", None, "Dallas", "TX", "75225", 32.8661, -96.7773, "America/Chicago", "-06:00", "+12143612434", "dallas", None, ["IMAX", "DOLBY_CINEMA", "RESERVED_SEATING"]),
        ("thr-11", "AMC Southcenter 16", "AMC Southcenter 16 - Seattle, WA", "amc-southcenter-16", "3000 S 144th St", None, "Seattle", "WA", "98188", 47.4677, -122.2582, "America/Los_Angeles", "-08:00", "+12062482345", "seattle", None, ["IMAX", "REAL_D_3D", "RESERVED_SEATING"]),
        ("thr-12", "AMC Miami Lakes 13", "AMC Miami Lakes 13 - Miami, FL", "amc-miami-lakes-13", "6701 Main St", None, "Miami", "FL", "33014", 25.9111, -80.3212, "America/New_York", "-05:00", "+13058231234", "miami", None, ["REAL_D_3D", "RESERVED_SEATING"]),
    ]
    theatres = {}
    for rec in data:
        tid, name, long_name, slug, addr1, addr2, city, state, zipc, lat, lng, tz, utco, phone, market, brand, amenities = rec
        theatres[tid] = Theatre(
            id=tid, name=name, long_name=long_name, slug=slug,
            address_line_1=addr1, address_line_2=addr2, city=city, state=state,
            postal_code=zipc, country="US", latitude=lat, longitude=lng,
            timezone=tz, utc_offset=utco, phone_number=phone,
            is_closed=False, market_id=market, brand=brand, amenities=amenities,
        )
    return theatres


def _build_default_screens(theatre_ids: List[str]) -> Dict[str, Screen]:
    screens = {}
    counter = 0
    for tid in theatre_ids:
        for snum in range(1, 9):
            counter += 1
            sid = f"scr-{counter}"
            fmt = "STANDARD"
            if snum == 1:
                fmt = "IMAX"
            elif snum == 2:
                fmt = "DOLBY_CINEMA"
            elif snum == 3:
                fmt = "REAL_D_3D"
            layout_id = f"lay-{counter}"
            screens[sid] = Screen(
                id=sid, theatre_id=tid, screen_number=snum,
                name=f"Auditorium {snum}", premium_format=fmt,
                is_allocated_seating=True, seat_layout_id=layout_id,
                accessibility_features=[],
            )
    return screens


def _build_seat_layout(screen_id: str, layout_id: str, rows: int, cols: int, created_at: str) -> SeatLayout:
    """Build a seat layout matching the reference pattern in section 8.4."""
    seats = []
    love_pairs = [(1, 2), (3, 4), (5, 6), (7, 8)]

    for r in range(rows):
        row_letter = chr(65 + r)
        for c in range(cols):
            seat_name = f"{row_letter}{cols - c}"
            seat_type = "CanReserve"
            seat_tier = "Standard"
            sofa_group_id = None
            wheelchair_linked = None

            if r == 0:
                if c == 0:
                    seat_type = "NotASeat"
                    seat_tier = ""
                elif c == cols - 1:
                    seat_type = "NotASeat" if cols % 2 == 1 else "CanReserve"
                    seat_tier = "" if seat_type == "NotASeat" else "Premier"
                else:
                    for pair_idx, (left_c, right_c) in enumerate(love_pairs):
                        if c == left_c:
                            seat_type = "LoveSeatLeft"
                            seat_tier = "Premier"
                            sofa_group_id = f"sofa-r0-p{pair_idx}"
                            break
                        elif c == right_c:
                            seat_type = "LoveSeatRight"
                            seat_tier = "Premier"
                            sofa_group_id = f"sofa-r0-p{pair_idx}"
                            break
            elif r == 4:
                if c == 0:
                    seat_type = "Wheelchair"
                    seat_tier = "Standard"
                    wheelchair_linked = f"{layout_id}-s-{r}-{1}"
                elif c == 1:
                    seat_type = "Companion"
                    seat_tier = "Standard"
                    wheelchair_linked = f"{layout_id}-s-{r}-{0}"
                elif c == cols - 1:
                    seat_type = "NotASeat"
                    seat_tier = ""
                else:
                    seat_type = "CanReserve"
                    seat_tier = "Standard"
            elif r >= 5:
                if c == 0:
                    seat_type = "CanReserve"
                    seat_tier = "Value"
                elif c == cols - 1:
                    seat_type = "NotASeat"
                    seat_tier = ""
                else:
                    seat_type = "CanReserve"
                    seat_tier = "Value"
            else:
                if c == 0:
                    seat_type = "NotASeat"
                    seat_tier = ""
                elif c == cols - 1:
                    seat_type = "NotASeat" if r >= 4 else "CanReserve"
                    seat_tier = "" if seat_type == "NotASeat" else "Standard"
                else:
                    seat_type = "CanReserve"
                    seat_tier = "Standard"

            seats.append(Seat(
                row=r, column=c, seat_name=seat_name,
                type=seat_type, seat_tier=seat_tier,
                wheelchair_linked_seat_id=wheelchair_linked,
                sofa_group_id=sofa_group_id,
            ))

    return SeatLayout(
        id=layout_id, screen_id=screen_id, version_number=1,
        rows=rows, columns=cols, seats=seats, created_at=created_at,
    )


def _build_default_seat_layouts(screens: Dict[str, Screen], created_at: str) -> Dict[str, SeatLayout]:
    layouts = {}
    rows, cols = 7, 9
    for sid, screen in screens.items():
        lid = screen.seat_layout_id
        layouts[lid] = _build_seat_layout(sid, lid, rows, cols, created_at)
    return layouts


def _build_default_ticket_types() -> Dict[str, TicketType]:
    return {
        "tt-1": TicketType(id="tt-1", code="ADULT", name="Adult", description="Standard adult admission", min_age=13, max_age=64, active=True),
        "tt-2": TicketType(id="tt-2", code="CHILD", name="Child", description="Child admission (ages 2-12)", min_age=2, max_age=12, active=True),
        "tt-3": TicketType(id="tt-3", code="SENIOR", name="Senior", description="Senior admission (ages 65+)", min_age=65, max_age=None, active=True),
        "tt-4": TicketType(id="tt-4", code="INFANT", name="Infant", description="Infant on lap (no seat)", min_age=0, max_age=1, active=True),
    }


def _build_default_showtimes(movies: Dict[str, Movie], screens: Dict[str, Screen], theatres: Dict[str, Theatre]) -> Dict[str, Showtime]:
    showtimes = {}
    counter = 0
    base_date = "2026-06-19"
    for mid, movie in movies.items():
        if not movie.is_now_playing:
            continue
        thr_id = "thr-1"
        thr = theatres[thr_id]
        thr_screens = {k: v for k, v in screens.items() if v.theatre_id == thr_id}
        for idx, (sid, screen) in enumerate(list(thr_screens.items())[:3]):
            for hour_offset in [14, 17, 20]:
                counter += 1
                sh_id = f"shw-{counter}"
                hour_str = f"{hour_offset:02d}:00:00"
                show_utc = f"{base_date}T{hour_str}Z"
                show_local = f"{base_date}T{hour_str}"
                feat_hour = hour_offset
                feat_min = 15
                if feat_min >= 60:
                    feat_hour += 1
                    feat_min -= 60
                feature_start_utc = f"{base_date}T{feat_hour:02d}:{feat_min:02d}:00Z"
                sell_hour = feat_hour
                sell_min = feat_min + 15
                if sell_min >= 60:
                    sell_hour += 1
                    sell_min -= 60
                sell_until = f"{base_date}T{sell_hour:02d}:{sell_min:02d}:00Z"
                end_min_total = feat_hour * 60 + feat_min + movie.runtime_minutes
                end_hour = end_min_total // 60
                end_min = end_min_total % 60
                feature_end = f"{base_date}T{end_hour:02d}:{end_min:02d}:00Z"

                fmt_flags = []
                if screen.premium_format != "STANDARD":
                    fmt_flags.append(screen.premium_format)

                showtimes[sh_id] = Showtime(
                    id=sh_id, movie_id=mid, screen_id=sid, theatre_id=thr_id,
                    performance_number=counter,
                    show_date_time_utc=show_utc, show_date_time_local=show_local,
                    sell_until_date_time_utc=sell_until,
                    trailer_duration_minutes=15, cleanup_duration_minutes=15,
                    feature_start_date_time_utc=feature_start_utc,
                    feature_end_date_time_utc=feature_end,
                    is_allocated_seating=True,
                    seat_layout_id=screen.seat_layout_id,
                    status="ON_SALE", attributes=fmt_flags,
                    created_at="2026-06-01T00:00:00Z",
                )
    return showtimes


def _build_default_ticket_prices(showtimes: Dict[str, Showtime]) -> Dict[str, TicketPrice]:
    prices = {}
    counter = 0
    base_prices = {
        "ADULT": {"incl": 12.50, "excl": 11.36, "tax": 1.14, "fee": 1.50},
        "CHILD": {"incl": 8.50, "excl": 7.73, "tax": 0.77, "fee": 1.50},
        "SENIOR": {"incl": 9.50, "excl": 8.64, "tax": 0.86, "fee": 1.50},
        "INFANT": {"incl": 0.00, "excl": 0.00, "tax": 0.00, "fee": 0.00},
    }
    ticket_type_by_code = {"ADULT": "tt-1", "CHILD": "tt-2", "SENIOR": "tt-3", "INFANT": "tt-4"}
    area_codes = ["VALUE", "STANDARD", "PREMIER"]

    for sh_id, showtime in showtimes.items():
        for code, ttid in ticket_type_by_code.items():
            bp = base_prices[code]
            for area in area_codes:
                counter += 1
                area_mult = 1.0
                if area == "VALUE":
                    area_mult = 0.85
                elif area == "PREMIER":
                    area_mult = 1.15
                p_incl = round(bp["incl"] * area_mult, 2)
                p_excl = round(bp["excl"] * area_mult, 2)
                p_tax = round(bp["tax"] * area_mult, 2)
                prices[f"tp-{counter}"] = TicketPrice(
                    id=f"tp-{counter}", showtime_id=sh_id, ticket_type_id=ttid,
                    area_category_code=area, price_including_tax=p_incl,
                    price_excluding_tax=p_excl, tax_amount=p_tax,
                    booking_fee_including_tax=bp["fee"],
                    is_default=(area == "STANDARD" and code == "ADULT"),
                    restrictions=[], reward_id=None, active=True,
                )
    return prices


def _build_default_modifier_groups() -> Dict[str, ConcessionModifierGroup]:
    flavor_options = [
        {"id": "mo-1", "modifier_group_id": "mg-1", "name": "Coca-Cola", "price_adjustment": 0.0, "sort_order": 0},
        {"id": "mo-2", "modifier_group_id": "mg-1", "name": "Diet Coke", "price_adjustment": 0.0, "sort_order": 1},
        {"id": "mo-3", "modifier_group_id": "mg-1", "name": "Sprite", "price_adjustment": 0.0, "sort_order": 2},
        {"id": "mo-4", "modifier_group_id": "mg-1", "name": "Dr Pepper", "price_adjustment": 0.0, "sort_order": 3},
        {"id": "mo-5", "modifier_group_id": "mg-1", "name": "Lemonade", "price_adjustment": 0.0, "sort_order": 4},
        {"id": "mo-6", "modifier_group_id": "mg-1", "name": "Orange Fanta", "price_adjustment": 0.0, "sort_order": 5},
    ]
    cheese_options = [
        {"id": "mo-7", "modifier_group_id": "mg-2", "name": "Regular Cheese", "price_adjustment": 0.0, "sort_order": 0},
        {"id": "mo-8", "modifier_group_id": "mg-2", "name": "Jalapeño Cheese", "price_adjustment": 0.0, "sort_order": 1},
        {"id": "mo-9", "modifier_group_id": "mg-2", "name": "Nacho Cheese", "price_adjustment": 0.0, "sort_order": 2},
    ]
    candy_options = [
        {"id": "mo-10", "modifier_group_id": "mg-3", "name": "M&Ms", "price_adjustment": 0.0, "sort_order": 0},
        {"id": "mo-11", "modifier_group_id": "mg-3", "name": "Skittles", "price_adjustment": 0.0, "sort_order": 1},
        {"id": "mo-12", "modifier_group_id": "mg-3", "name": "Twix", "price_adjustment": 0.0, "sort_order": 2},
        {"id": "mo-13", "modifier_group_id": "mg-3", "name": "Snickers", "price_adjustment": 0.0, "sort_order": 3},
        {"id": "mo-14", "modifier_group_id": "mg-3", "name": "Reese's", "price_adjustment": 0.0, "sort_order": 4},
    ]
    return {
        "mg-1": ConcessionModifierGroup(id="mg-1", name="Choose your drink flavor", is_required=True, max_selections=1, options=flavor_options),
        "mg-2": ConcessionModifierGroup(id="mg-2", name="Choose your cheese", is_required=True, max_selections=1, options=cheese_options),
        "mg-3": ConcessionModifierGroup(id="mg-3", name="Choose your candy", is_required=True, max_selections=1, options=candy_options),
    }


def _build_default_concession_products(theatre_ids: List[str]) -> Dict[str, ConcessionProduct]:
    products = {}
    counter = 0
    for tid in theatre_ids[:3]:
        base_products = [
            ("cp-1", "Small Popcorn", "POPCORN", None, 6.99, 7.49, 0.50, "POP-SM"),
            ("cp-2", "Medium Popcorn", "POPCORN", None, 8.49, 9.09, 0.60, "POP-MD"),
            ("cp-3", "Large Popcorn", "POPCORN", None, 9.99, 10.69, 0.70, "POP-LG"),
            ("cp-4", "Small Soft Drink", "DRINKS", "SMALL_DRINKS", 5.49, 5.99, 0.40, "DRK-SM"),
            ("cp-5", "Medium Soft Drink", "DRINKS", "MEDIUM_DRINKS", 6.49, 7.09, 0.50, "DRK-MD"),
            ("cp-6", "Large Soft Drink", "DRINKS", "LARGE_DRINKS", 7.49, 8.19, 0.60, "DRK-LG"),
            ("cp-7", "Bottled Water", "DRINKS", None, 4.99, 5.49, 0.40, "WATER"),
            ("cp-8", "Nachos", "NACHOS", None, 7.99, 8.69, 0.60, "NACHOS"),
            ("cp-9", "Candy Box", "CANDY", None, 4.99, 5.49, 0.40, "CANDY"),
            ("cp-10", "Medium Combo", "COMBO", None, 12.99, 13.89, 0.90, "COMBO-MD"),
            ("cp-11", "Large Combo", "COMBO", None, 15.99, 17.09, 1.10, "COMBO-LG"),
            ("cp-12", "Kids' Pack", "COMBO", None, 8.99, 9.69, 0.60, "KIDS-PACK"),
        ]

        modifier_map = {
            "cp-4": ["mg-1"], "cp-5": ["mg-1"], "cp-6": ["mg-1"],
            "cp-8": ["mg-2"], "cp-9": ["mg-3"],
            "cp-10": ["mg-1"], "cp-11": ["mg-1"],
        }
        combo_map = {
            "cp-10": ["cp-2", "cp-5"],
            "cp-11": ["cp-3", "cp-6"],
            "cp-12": ["cp-1", "cp-4", "cp-9"],
        }

        for pid, name, category, group, price, est_price, tax, sku in base_products:
            counter += 1
            full_pid = f"{pid}-{tid}"
            is_combo = category == "COMBO"
            products[full_pid] = ConcessionProduct(
                id=full_pid, theatre_id=tid, name=name,
                description=None, category=category, group=group,
                price=price, estimated_price_with_fees=est_price, tax=tax,
                sku=sku, prep_time_minutes=5, is_combo=is_combo,
                combo_component_ids=[f"{x}-{tid}" for x in combo_map.get(pid, [])],
                modifier_group_ids=modifier_map.get(pid, []),
                upsell_group_id=None, image_small_url=None, image_large_url=None,
                disabled_thru_date=None, active=True,
            )
    return products


def _build_default_rewards() -> Dict[str, Reward]:
    return {
        "rew-1": Reward(id="rew-1", name="Free Small Popcorn", description="Redeem for one small popcorn", type="FREE_CONCESSION", points_cost=100, concession_product_id="cp-1-thr-1", applicable_tiers=["INSIDER", "PREMIER", "A_LIST"], active=True),
        "rew-2": Reward(id="rew-2", name="Free Small Drink", description="Redeem for one small soft drink", type="FREE_CONCESSION", points_cost=100, concession_product_id="cp-4-thr-1", applicable_tiers=["INSIDER", "PREMIER", "A_LIST"], active=True),
        "rew-3": Reward(id="rew-3", name="Free Standard Ticket", description="Any standard 2D ticket before 4pm", type="FREE_TICKET", points_cost=500, ticket_type_id="tt-1", applicable_tiers=["INSIDER", "PREMIER", "A_LIST"], active=True),
        "rew-4": Reward(id="rew-4", name="Free Any Ticket (up to $13)", description="Covers standard ticket, pay surcharge for premium", type="FREE_TICKET", points_cost=750, ticket_type_id="tt-1", discount_amount=13.00, applicable_tiers=["PREMIER", "A_LIST"], active=True),
        "rew-5": Reward(id="rew-5", name="$5 Concession Credit", description="$5 off any concession purchase", type="DISCOUNTED_CONCESSION", points_cost=200, discount_amount=5.00, applicable_tiers=["INSIDER", "PREMIER", "A_LIST"], active=True),
        "rew-6": Reward(id="rew-6", name="20% Off Ticket", description="20% off one ticket", type="DISCOUNTED_TICKET", points_cost=300, ticket_type_id="tt-1", discount_percentage=20.0, applicable_tiers=["INSIDER", "PREMIER", "A_LIST"], active=True),
    }


def _build_default_loyalty_accounts() -> Dict[str, LoyaltyAccount]:
    return {
        "loy-1": LoyaltyAccount(id="loy-1", card_number="LOYAL1001", tier="INSIDER", first_name="Alice", last_name="Johnson", email="alice@example.com", phone="+12125550001", points_balance=200, points_earned_lifetime=500, status="Active", is_earn_enabled=True, is_redeem_enabled=True, favorite_theatre_id="thr-1", birth_date="1990-05-15", created_at="2025-01-15T00:00:00Z", expires_at="2027-01-15T00:00:00Z"),
        "loy-2": LoyaltyAccount(id="loy-2", card_number="LOYAL1002", tier="PREMIER", first_name="Bob", last_name="Smith", email="bob@example.com", phone="+13105550002", points_balance=750, points_earned_lifetime=2000, status="Active", is_earn_enabled=True, is_redeem_enabled=True, favorite_theatre_id="thr-2", birth_date="1985-10-20", created_at="2024-06-01T00:00:00Z", expires_at="2026-06-01T00:00:00Z"),
        "loy-3": LoyaltyAccount(id="loy-3", card_number="LOYAL1003", tier="A_LIST", first_name="Carol", last_name="Williams", email="carol@example.com", phone="+13105550003", points_balance=1500, points_earned_lifetime=5000, status="Active", is_earn_enabled=True, is_redeem_enabled=True, favorite_theatre_id="thr-3", birth_date="1992-03-08", created_at="2024-01-01T00:00:00Z", expires_at="2026-01-01T00:00:00Z"),
        "loy-4": LoyaltyAccount(id="loy-4", card_number="LOYAL1004", tier="INSIDER", first_name="David", last_name="Brown", email="david@example.com", phone="+12125550004", points_balance=50, points_earned_lifetime=100, status="Active", is_earn_enabled=True, is_redeem_enabled=True, favorite_theatre_id=None, birth_date="2000-11-30", created_at="2026-03-01T00:00:00Z", expires_at="2027-03-01T00:00:00Z"),
    }


def _build_default_gift_cards() -> Dict[str, float]:
    return {
        "GIFT-1001-ABCD": 50.00,
        "GIFT-1002-EFGH": 25.00,
        "GIFT-1003-IJKL": 100.00,
        "GIFT-1004-MNOP": 10.00,
    }


def _build_default_delivery_times(showtimes: Dict[str, Showtime]) -> Dict[str, ConcessionDeliveryTime]:
    times = {}
    counter = 0
    for sh_id, showtime in list(showtimes.items())[:20]:
        sh_hour = int(showtime.show_date_time_utc[11:13])
        sh_min = int(showtime.show_date_time_utc[14:16])
        for offset in [30, 60]:
            counter += 1
            dt_id = f"dt-{counter}"
            total_min = sh_hour * 60 + sh_min + offset
            dt_hour = total_min // 60
            dt_min = total_min % 60
            dt_utc = f"{showtime.show_date_time_utc[:11]}{dt_hour:02d}:{dt_min:02d}:00Z"
            dt_local = f"{showtime.show_date_time_local[:11]}{dt_hour:02d}:{dt_min:02d}:00"
            times[dt_id] = ConcessionDeliveryTime(
                id=dt_id, showtime_id=sh_id,
                delivery_date_time_utc=dt_utc, delivery_date_time_local=dt_local,
                available_slots=10, is_default=(offset == 30),
            )
    return times


PREMIUM_SURCHARGE_MAP = {
    "STANDARD": 0.00,
    "REAL_D_3D": 4.00,
    "IMAX": 6.00,
    "IMAX_3D": 9.00,
    "DOLBY_CINEMA": 5.00,
    "D_BOX": 5.00,
    "RPX": 4.00,
}

# ---------------------------------------------------------------------------
# Main Config Model
# ---------------------------------------------------------------------------

class CinemaProConfig(BaseModel):
    """Top-level scenario model holding the complete CinemaPro state."""
    system_current_time_utc: str = Field(default="2026-06-19T10:00:00Z", description="Simulated current UTC time")

    movies: Dict[str, Movie] = Field(default_factory=lambda: _build_default_movies())
    theatres: Dict[str, Theatre] = Field(default_factory=lambda: _build_default_theatres())
    screens: Dict[str, Screen] = Field(default_factory=lambda: _build_default_screens(list(_build_default_theatres().keys())))
    seat_layouts: Dict[str, SeatLayout] = Field(default_factory=lambda: _build_default_seat_layouts(
        _build_default_screens(list(_build_default_theatres().keys())), "2026-06-01T00:00:00Z"))
    showtimes: Dict[str, Showtime] = Field(default_factory=lambda: _build_default_showtimes(
        _build_default_movies(),
        _build_default_screens(list(_build_default_theatres().keys())),
        _build_default_theatres()))
    ticket_types: Dict[str, TicketType] = Field(default_factory=_build_default_ticket_types)
    ticket_prices: Dict[str, TicketPrice] = Field(default_factory=lambda: _build_default_ticket_prices(
        _build_default_showtimes(
            _build_default_movies(),
            _build_default_screens(list(_build_default_theatres().keys())),
            _build_default_theatres())))

    concession_products: Dict[str, ConcessionProduct] = Field(default_factory=lambda: _build_default_concession_products(list(_build_default_theatres().keys())))
    modifier_groups: Dict[str, ConcessionModifierGroup] = Field(default_factory=_build_default_modifier_groups)

    orders: Dict[str, Order] = Field(default_factory=dict)
    line_items: Dict[str, OrderLineItem] = Field(default_factory=dict)
    payments: Dict[str, Payment] = Field(default_factory=dict)

    loyalty_accounts: Dict[str, LoyaltyAccount] = Field(default_factory=_build_default_loyalty_accounts)
    rewards: Dict[str, Reward] = Field(default_factory=_build_default_rewards)
    gift_cards: Dict[str, float] = Field(default_factory=_build_default_gift_cards)
    delivery_times: Dict[str, ConcessionDeliveryTime] = Field(default_factory=lambda: _build_default_delivery_times(
        _build_default_showtimes(
            _build_default_movies(),
            _build_default_screens(list(_build_default_theatres().keys())),
            _build_default_theatres())))

    # Seat availability per showtime: showtime_id -> "row,col" -> status (Available, Held, Sold, Blocked)
    seat_availability: Dict[str, Dict[str, str]] = Field(default_factory=dict)

    # ID counters for auto-generation
    order_counter: int = Field(default=0, ge=0, description="Counter for generating order IDs")
    line_item_counter: int = Field(default=0, ge=0, description="Counter for generating line item IDs")
    payment_counter: int = Field(default=0, ge=0, description="Counter for generating payment IDs")


DATABASE_SCHEMA = [
    Movie, Theatre, Screen, Seat, SeatLayout, Showtime,
    TicketType, TicketPrice, ConcessionProduct, ConcessionModifierGroup,
    Order, OrderLineItem, Payment, LoyaltyAccount, Reward, ConcessionDeliveryTime,
    CinemaProConfig,
]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class CinemaPro:
    """Movie theater ticket booking and concessions platform."""

    def __init__(self, config: dict):
        self.config = CinemaProConfig(**config)
        self._init_seat_availability()
        self._fix_seeded_orders()

    def _init_seat_availability(self):
        """Initialize seat availability for ALL showtimes from seat layouts, overwriting any partial state."""
        for sh_id, showtime in self.config.showtimes.items():
            if showtime.seat_layout_id not in self.config.seat_layouts:
                continue
            layout = self.config.seat_layouts[showtime.seat_layout_id]
            # Always rebuild from scratch
            avail = {}
            for seat in layout.seats:
                key = f"{seat.row},{seat.column}"
                if seat.type in ("NotASeat", "NA", "Blocked"):
                    avail[key] = "Blocked"
                else:
                    avail[key] = "Available"
            # If seed had Held/Sold seats, preserve them
            if sh_id in self.config.seat_availability:
                for key, status in self.config.seat_availability[sh_id].items():
                    if status in ("Held", "Sold"):
                        avail[key] = status
            self.config.seat_availability[sh_id] = avail

    def _fix_seeded_orders(self):
        """Reconcile any seeded orders: set counters past existing items and recalc totals."""
        max_li = 0
        max_ord = 0
        max_pay = 0
        for li_id in self.config.line_items:
            # Parse numeric part
            num_str = li_id.replace("li-", "")
            try:
                num = int(num_str)
                if num > max_li:
                    max_li = num
            except ValueError:
                pass
        for oid in self.config.orders:
            num_str = oid.replace("ord-", "")
            try:
                num = int(num_str)
                if num > max_ord:
                    max_ord = num
            except ValueError:
                pass
        for pid in self.config.payments:
            num_str = pid.replace("pay-", "")
            try:
                num = int(num_str)
                if num > max_pay:
                    max_pay = num
            except ValueError:
                pass
        self.config.line_item_counter = max_li
        self.config.order_counter = max_ord
        self.config.payment_counter = max_pay

        # Recalculate all seeded order totals
        for order in self.config.orders.values():
            self._recalc_order_totals(order)

    def _utc_now(self) -> str:
        return self.config.system_current_time_utc

    def _parse_iso_datetime(self, dt_str: str) -> tuple:
        """Parse ISO 8601 datetime string to (year, month, day, hour, minute)."""
        dt_str = dt_str.replace("Z", "")
        date_part, time_part = dt_str.split("T")
        year, month, day = [int(x) for x in date_part.split("-")]
        hour, minute, _ = [int(x) for x in time_part.split(":")]
        return (year, month, day, hour, minute)

    def _compare_datetime(self, dt1: str, dt2: str) -> int:
        """Compare two ISO datetime strings. Return -1 if dt1 < dt2, 0 if equal, 1 if dt1 > dt2."""
        t1 = self._parse_iso_datetime(dt1)
        t2 = self._parse_iso_datetime(dt2)
        if t1 < t2:
            return -1
        if t1 > t2:
            return 1
        return 0

    def _datetime_add_minutes(self, dt_str: str, minutes: int) -> str:
        """Add minutes to an ISO datetime string."""
        dt_str_clean = dt_str.replace("Z", "")
        date_part, time_part = dt_str_clean.split("T")
        year, month, day = [int(x) for x in date_part.split("-")]
        hour, minute, second = [int(x) for x in time_part.split(":")]
        total_min = hour * 60 + minute + minutes
        new_hour = total_min // 60
        new_min = total_min % 60
        if new_hour >= 24:
            day += 1
            new_hour -= 24
        return f"{year:04d}-{month:02d}-{day:02d}T{new_hour:02d}:{new_min:02d}:{second:02d}Z"

    def _get_local_date(self, showtime: Showtime) -> str:
        """Get the local date (YYYY-MM-DD) from a showtime's local time."""
        return showtime.show_date_time_local[:10]

    def _is_tuesday(self, date_str: str) -> bool:
        """Check if the given ISO date is a Tuesday."""
        from datetime import datetime
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return dt.weekday() == 1

    def _get_surcharge(self, showtime: Showtime) -> float:
        """Get premium format surcharge for a showtime from its screen format."""
        if showtime.screen_id in self.config.screens:
            screen = self.config.screens[showtime.screen_id]
            fmt = screen.premium_format
            if fmt == "IMAX_3D":
                return PREMIUM_SURCHARGE_MAP.get("IMAX", 0.0) + PREMIUM_SURCHARGE_MAP.get("REAL_D_3D", 0.0)
            return PREMIUM_SURCHARGE_MAP.get(fmt, 0.0)
        return 0.0

    def _get_ticket_price_for_showtime(self, showtime_id: str, ticket_type_id: str, area_category: str, loyalty_card: Optional[str]) -> Optional[TicketPrice]:
        """Find the matching TicketPrice for given parameters."""
        for tp in self.config.ticket_prices.values():
            if tp.showtime_id == showtime_id and tp.ticket_type_id == ticket_type_id and tp.area_category_code == area_category and tp.active:
                if "Member" in tp.restrictions and not loyalty_card:
                    continue
                if "MemberReward" in tp.restrictions and not loyalty_card:
                    continue
                return tp
        return None

    def _refresh_order_expiry_internal(self, order: Order):
        """Reset order expiry to now + 10 minutes."""
        order.expires_at = self._datetime_add_minutes(self._utc_now(), 10)

    def _calc_booking_fee_multiplier(self, order: Order) -> float:
        """Calculate booking fee multiplier based on loyalty tier (G31)."""
        if not order.loyalty_card_number:
            return 1.0
        loyalty = self._find_loyalty_by_card(order.loyalty_card_number)
        if not loyalty:
            return 1.0
        if loyalty.tier in ("PREMIER", "A_LIST"):
            return 0.0
        elif loyalty.tier == "INSIDER":
            return 0.5
        return 1.0

    def _recalc_order_totals(self, order: Order):
        """Recalculate order subtotal, tax, booking_fees, savings, total."""
        order.subtotal = 0.0
        order.tax = 0.0
        order.booking_fees = 0.0
        order.savings = 0.0

        fee_rate = self._calc_booking_fee_multiplier(order)

        # Sum up line items and booking fees
        for li in self.config.line_items.values():
            if li.order_id == order.id and not li.is_refunded:
                order.subtotal += li.total_price
                if li.item_type == "TICKET" and li.showtime_id:
                    tier_for_lookup = (li.seat_tier or "STANDARD").upper()
                    for tp in self.config.ticket_prices.values():
                        if tp.showtime_id == li.showtime_id and tp.ticket_type_id == li.ticket_type_id and tp.area_category_code == tier_for_lookup:
                            order.booking_fees += tp.booking_fee_including_tax * fee_rate * li.quantity
                            break
        order.total = max(0.0, order.subtotal + order.booking_fees - order.savings)

    def _find_loyalty_by_card(self, card_number: str) -> Optional[LoyaltyAccount]:
        for acct in self.config.loyalty_accounts.values():
            if acct.card_number == card_number and acct.status == "Active":
                return acct
        return None

    def _find_seat_in_layout(self, layout_id: str, row: int, col: int) -> Optional[Seat]:
        layout = self.config.seat_layouts.get(layout_id)
        if not layout:
            return None
        for s in layout.seats:
            if s.row == row and s.column == col:
                return s
        return None

    def _check_gap_rule(self, layout_id: str, showtime_id: str, selected_seats: List[tuple]) -> bool:
        """Check seat selection gap rule (G8) - no single seat isolated between selected seats."""
        layout = self.config.seat_layouts.get(layout_id)
        if not layout:
            return True
        avail = self.config.seat_availability.get(showtime_id, {})

        seats_by_row: Dict[int, List[int]] = {}
        for r, c in selected_seats:
            if r not in seats_by_row:
                seats_by_row[r] = []
            seats_by_row[r].append(c)

        for row, cols in seats_by_row.items():
            cols_sorted = sorted(cols)
            for i in range(len(cols_sorted) - 1):
                col_a = cols_sorted[i]
                col_b = cols_sorted[i + 1]
                gap_size = col_b - col_a - 1
                if gap_size == 1:
                    mid_col = col_a + 1
                    seat_obj = self._find_seat_in_layout(layout_id, row, mid_col)
                    if seat_obj and seat_obj.type not in ("NotASeat", "NA", "Blocked"):
                        return False
        return True

    def _check_wheelchair_companion(self, layout_id: str, selected_seats: List[tuple]) -> bool:
        """Check wheelchair-companion pairing (G9)."""
        for r, c in selected_seats:
            seat = self._find_seat_in_layout(layout_id, r, c)
            if seat and seat.type == "Companion":
                linked_id = seat.wheelchair_linked_seat_id
                if linked_id:
                    parts = linked_id.split("-")
                    if len(parts) >= 4:
                        try:
                            lr = int(parts[-2])
                            lc = int(parts[-1])
                            if (lr, lc) not in selected_seats:
                                return False
                        except (ValueError, IndexError):
                            pass
        return True

    def _check_sofa_integrity(self, layout_id: str, selected_seats: List[tuple]) -> bool:
        """Check love-seat/sofa group integrity (G10)."""
        sofa_groups: Dict[str, List[tuple]] = {}
        for r, c in selected_seats:
            seat = self._find_seat_in_layout(layout_id, r, c)
            if seat and seat.sofa_group_id:
                if seat.sofa_group_id not in sofa_groups:
                    sofa_groups[seat.sofa_group_id] = []
                sofa_groups[seat.sofa_group_id].append((r, c))

        for group_id, positions in sofa_groups.items():
            all_in_group = []
            layout = self.config.seat_layouts.get(layout_id)
            if layout:
                for s in layout.seats:
                    if s.sofa_group_id == group_id:
                        all_in_group.append((s.row, s.column))
            if set(positions) != set(all_in_group):
                return False
        return True

    def _check_mpaa_restrictions(self, showtime: Showtime, movie: Movie, ticket_type_id: str) -> Optional[str]:
        """Check MPAA age restrictions (G11, G12). Return error message or None."""
        tt = self.config.ticket_types.get(ticket_type_id)
        if not tt:
            return "INVALID_TICKET_TYPE"

        # G12: enforce ticket type age range - ticket types with age ranges must have a customer age
        # If the ticket type has a min_age > 0, we need to validate. Without a customer age param,
        # check that the ticket type itself is valid for the movie rating.
        if not tt.active:
            return "INVALID_TICKET_TYPE"

        if movie.mpaa_rating == "NC-17":
            if tt.max_age is not None and tt.max_age < 17:
                return "RATING_AGE_RESTRICTION_VIOLATED"

        if movie.mpaa_rating == "R":
            if tt.code in ("INFANT",) or (tt.min_age is not None and tt.min_age < 6):
                local_time = showtime.show_date_time_local
                local_hour = int(local_time[11:13])
                if local_hour >= 18:
                    return "RATING_AGE_RESTRICTION_VIOLATED"

        return None

    def _check_ticket_type_age(self, ticket_type_id: str, customer_age: Optional[int]) -> Optional[str]:
        """Enforce ticket type min_age/max_age (G12). Return error message or None."""
        tt = self.config.ticket_types.get(ticket_type_id)
        if not tt or not tt.active:
            return "INVALID_TICKET_TYPE"
        if customer_age is not None:
            if tt.min_age is not None and customer_age < tt.min_age:
                return "RATING_AGE_RESTRICTION_VIOLATED"
            if tt.max_age is not None and customer_age > tt.max_age:
                return "RATING_AGE_RESTRICTION_VIOLATED"
        return None

    def _check_sell_by(self, showtime: Showtime) -> bool:
        """Check if current time is before sell_until."""
        return self._compare_datetime(self._utc_now(), showtime.sell_until_date_time_utc) < 0

    def _check_order_expired(self, order: Order) -> bool:
        """Check if order has expired."""
        return self._compare_datetime(self._utc_now(), order.expires_at) >= 0

    def _check_order_modifiable(self, order: Order) -> Optional[str]:
        """Check if order can be modified. Return error or None."""
        if order.status not in ("Pending", "InProgress"):
            return "ORDER_WRONG_STATUS"
        if self._check_order_expired(order):
            if order.status == "InProgress":
                order.status = "Abandoned"
                self._release_order_seats(order)
            return "ORDER_EXPIRED"
        return None

    def _release_order_seats(self, order: Order):
        """Release all held seats for an order's ticket line items."""
        for li in self.config.line_items.values():
            if li.order_id == order.id and li.item_type == "TICKET" and li.showtime_id and li.seat_row is not None and li.seat_column is not None:
                key = f"{li.seat_row},{li.seat_column}"
                avail = self.config.seat_availability.get(li.showtime_id)
                if avail and avail.get(key) == "Held":
                    avail[key] = "Available"

    def _get_order_response(self, order: Order) -> dict:
        """Build a response dict for an order including its line items and payments."""
        items = []
        for li in self.config.line_items.values():
            if li.order_id == order.id:
                items.append(li.model_dump())
        pays = []
        for p in self.config.payments.values():
            if p.order_id == order.id:
                pays.append(p.model_dump())
        result = order.model_dump()
        result["line_items"] = items
        result["payments"] = pays
        return result

    def _paginate(self, items: list, page: int, per_page: int) -> dict:
        """Paginate a list of items."""
        total = len(items)
        total_pages = max(1, (total + per_page - 1) // per_page)
        if page < 1 or page > total_pages:
            raise ValueError("PAGE_OUT_OF_RANGE")
        start = (page - 1) * per_page
        end = start + per_page
        return {
            "items": items[start:end],
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": total_pages,
        }

    # -----------------------------------------------------------------------
    # TOOLS
    # -----------------------------------------------------------------------

    @tool
    def search_movies(self, name: Optional[str] = None, view: str = "now_playing",
                      genre: Optional[str] = None, mpaa_rating: Optional[str] = None,
                      include_attributes: Optional[list] = None,
                      exclude_attributes: Optional[list] = None,
                      start_date: Optional[str] = None, end_date: Optional[str] = None,
                      page: int = 1, per_page: int = 20) -> dict:
        """Searches movies by criteria.

        Args:
            name: Partial movie title to search.
            view: now_playing, coming_soon, advance, all.
            genre: Filter by genre.
            mpaa_rating: Filter by MPAA rating.
            include_attributes: Movies must have all listed attributes.
            exclude_attributes: Movies must not have these attributes.
            start_date: Filter release date >= (ISO 8601 date).
            end_date: Filter release date <= (ISO 8601 date).
            page: Page number (1-indexed).
            per_page: Results per page (max 100).

        Returns:
            Paginated list of Movie objects.
        """
        valid_views = {"now_playing", "coming_soon", "advance", "all"}
        if view not in valid_views:
            return {"error": "INVALID_VIEW"}

        if start_date and end_date:
            if start_date > end_date:
                return {"error": "INVALID_DATE_RANGE"}

        if page < 1:
            return {"error": "PAGE_OUT_OF_RANGE"}
        per_page = min(per_page, 100)

        results = []
        for movie in self.config.movies.values():
            if not movie.active:
                continue

            if view == "now_playing" and not movie.is_now_playing:
                continue
            if view == "coming_soon" and not movie.is_coming_soon:
                continue

            if name and name.lower() not in movie.name.lower():
                continue
            if genre and movie.genre != genre:
                continue
            if mpaa_rating and movie.mpaa_rating != mpaa_rating:
                continue
            if start_date and movie.release_date_utc < start_date:
                continue
            if end_date and movie.release_date_utc > end_date:
                continue

            if include_attributes:
                has_attrs = False
                for sh in self.config.showtimes.values():
                    if sh.movie_id == movie.id and sh.status == "ON_SALE":
                        if all(attr in sh.attributes for attr in include_attributes):
                            has_attrs = True
                            break
                if not has_attrs:
                    continue

            if exclude_attributes:
                for sh in self.config.showtimes.values():
                    if sh.movie_id == movie.id:
                        if any(attr in sh.attributes for attr in exclude_attributes):
                            break
                else:
                    results.append(movie.model_dump())
                    continue
                continue

            results.append(movie.model_dump())

        try:
            return self._paginate(results, page, per_page)
        except ValueError as e:
            return {"error": str(e)}

    @tool
    def search_theatres(self, latitude: Optional[float] = None, longitude: Optional[float] = None,
                        radius: int = 50, state: Optional[str] = None, city: Optional[str] = None,
                        name: Optional[str] = None, include_attributes: Optional[list] = None,
                        page: int = 1, per_page: int = 20) -> dict:
        """Searches theatres by location or name.

        Args:
            latitude: Latitude of search center (required with longitude).
            longitude: Longitude of search center (required with latitude).
            radius: Search radius in miles (max 100).
            state: Filter by state/province code.
            city: Filter by city name.
            name: Filter by theatre name (partial).
            include_attributes: Require all listed amenities.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated list of Theatre objects with distance.
        """
        if (latitude is not None) != (longitude is not None):
            return {"error": "INVALID_COORDINATES"}
        if latitude is not None and (latitude < -90 or latitude > 90 or longitude < -180 or longitude > 180):
            return {"error": "INVALID_COORDINATES"}
        if radius > 100:
            return {"error": "INVALID_RADIUS"}
        if page < 1:
            return {"error": "PAGE_OUT_OF_RANGE"}
        per_page = min(per_page, 100)

        results = []
        for theatre in self.config.theatres.values():
            if theatre.is_closed:
                continue
            if state and theatre.state.lower() != state.lower():
                continue
            if city and city.lower() not in theatre.city.lower():
                continue
            if name and name.lower() not in theatre.name.lower():
                continue
            if include_attributes:
                if not all(attr in theatre.amenities for attr in include_attributes):
                    continue

            theatre_dict = theatre.model_dump()
            if latitude is not None:
                import math
                dlat = math.radians(theatre.latitude - latitude)
                dlon = math.radians(theatre.longitude - longitude)
                a = math.sin(dlat/2)**2 + math.cos(math.radians(latitude)) * math.cos(math.radians(theatre.latitude)) * math.sin(dlon/2)**2
                c = 2 * math.asin(math.sqrt(a))
                dist_miles = 3959 * c
                theatre_dict["distance_miles"] = round(dist_miles, 1)
                if dist_miles > radius:
                    continue
            results.append(theatre_dict)

        try:
            return self._paginate(results, page, per_page)
        except ValueError as e:
            return {"error": str(e)}

    @tool
    def get_movie_details(self, movie_id: str) -> dict:
        """Retrieves full movie metadata.

        Args:
            movie_id: ID of the movie.

        Returns:
            Movie with extended fields.
        """
        movie = self.config.movies.get(movie_id)
        if not movie:
            return {"error": "MOVIE_NOT_FOUND"}
        result = movie.model_dump()
        result["showtimes"] = []
        for sh in self.config.showtimes.values():
            if sh.movie_id == movie_id:
                result["showtimes"].append(sh.model_dump())
        return result

    @tool
    def get_showtimes(self, movie_id: str, theatre_id: Optional[str] = None,
                      latitude: Optional[float] = None, longitude: Optional[float] = None,
                      date: Optional[str] = None, radius: int = 50,
                      include_attributes: Optional[list] = None,
                      exclude_attributes: Optional[list] = None) -> dict:
        """Retrieves showtimes for a movie.

        Args:
            movie_id: Movie ID.
            theatre_id: Theatre ID (mutually exclusive with lat/lng).
            latitude: Latitude for location search.
            longitude: Longitude for location search.
            date: Date in ISO 8601 (YYYY-MM-DD).
            radius: Search radius in miles.
            include_attributes: Only showtimes with all these attributes.
            exclude_attributes: Exclude showtimes with these attributes.

        Returns:
            List of Showtime objects.
        """
        if movie_id not in self.config.movies:
            return {"error": "MOVIE_NOT_FOUND"}
        if theatre_id and theatre_id not in self.config.theatres:
            return {"error": "THEATRE_NOT_FOUND"}
        if not date:
            return {"error": "INVALID_DATE"}

        results = []
        for sh in self.config.showtimes.values():
            if sh.movie_id != movie_id:
                continue
            if sh.status == "CANCELLED":
                continue
            if theatre_id and sh.theatre_id != theatre_id:
                continue
            if date and not sh.show_date_time_utc.startswith(date):
                continue
            if include_attributes:
                if not all(attr in sh.attributes for attr in include_attributes):
                    continue
            if exclude_attributes:
                if any(attr in sh.attributes for attr in exclude_attributes):
                    continue

            result = sh.model_dump()
            screen = self.config.screens.get(sh.screen_id)
            if screen:
                result["screen"] = screen.model_dump()
            prices = []
            for tp in self.config.ticket_prices.values():
                if tp.showtime_id == sh.id and tp.active:
                    prices.append(tp.model_dump())
            result["ticket_prices"] = prices
            results.append(result)

        if not results:
            return {"error": "NO_SHOWTIMES_FOUND"}
        return {"showtimes": results}

    @tool
    def get_seat_layout(self, showtime_id: str, loyalty_card_number: Optional[str] = None) -> dict:
        """Retrieves the full seat layout grid for a showtime.

        Args:
            showtime_id: Showtime ID.
            loyalty_card_number: Optional loyalty card for Premier tier visibility.

        Returns:
            SeatLayout object with seat availability.
        """
        showtime = self.config.showtimes.get(showtime_id)
        if not showtime:
            return {"error": "SHOWTIME_NOT_FOUND"}
        if not showtime.is_allocated_seating:
            return {"error": "SHOWTIME_NO_ALLOCATED_SEATING"}

        layout = self.config.seat_layouts.get(showtime.seat_layout_id)
        if not layout:
            return {"error": "SHOWTIME_NOT_FOUND"}

        avail = self.config.seat_availability.get(showtime_id, {})

        seats_with_avail = []
        for seat in layout.seats:
            seat_dict = seat.model_dump()
            key = f"{seat.row},{seat.column}"
            seat_dict["available"] = avail.get(key, "Blocked") == "Available"
            seats_with_avail.append(seat_dict)

        result = layout.model_dump()
        result["seats"] = seats_with_avail
        return result

    @tool
    def get_ticket_prices(self, showtime_id: str, loyalty_card_number: Optional[str] = None) -> dict:
        """Retrieves available ticket prices for a showtime.

        Args:
            showtime_id: Showtime ID.
            loyalty_card_number: Optional loyalty card for member-restricted prices.

        Returns:
            List of TicketPrice objects.
        """
        if showtime_id not in self.config.showtimes:
            return {"error": "SHOWTIME_NOT_FOUND"}

        prices = []
        for tp in self.config.ticket_prices.values():
            if tp.showtime_id == showtime_id and tp.active:
                if "Member" in tp.restrictions and not loyalty_card_number:
                    continue
                prices.append(tp.model_dump())
        return {"ticket_prices": prices}

    @tool
    def create_order(self, theatre_id: str, customer_email: Optional[str] = None,
                     customer_phone: Optional[str] = None, loyalty_card_number: Optional[str] = None) -> dict:
        """Creates a new empty order for a theatre.

        Args:
            theatre_id: Theatre ID.
            customer_email: Contact email.
            customer_phone: Contact phone.
            loyalty_card_number: Optional loyalty card.

        Returns:
            Order object with id, status 'Pending', expires_at.
        """
        if theatre_id not in self.config.theatres:
            return {"error": "THEATRE_NOT_FOUND"}
        if loyalty_card_number:
            loyalty = self._find_loyalty_by_card(loyalty_card_number)
            if not loyalty:
                return {"error": "INVALID_LOYALTY_CARD"}

        self.config.order_counter += 1
        order_id = f"ord-{self.config.order_counter}"
        now = self._utc_now()
        expires = self._datetime_add_minutes(now, 10)

        order = Order(
            id=order_id, status="Pending", theatre_id=theatre_id,
            customer_email=customer_email, customer_phone=customer_phone,
            subtotal=0.0, tax=0.0, booking_fees=0.0, savings=0.0, total=0.0, paid=0.0,
            expires_at=expires, created_date_utc=now,
            loyalty_card_number=loyalty_card_number,
        )
        self.config.orders[order_id] = order
        return self._get_order_response(order)

    @tool
    def add_tickets_to_order(self, order_id: str, tickets: list) -> dict:
        """Adds ticket line items to an order.

        Args:
            order_id: Order ID.
            tickets: List of dicts with showtime_id, seat_row, seat_column, ticket_type_id,
                     optional apply_reward_id, optional customer_age.

        Returns:
            Updated Order with line items and totals.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "ORDER_NOT_FOUND"}

        err = self._check_order_modifiable(order)
        if err:
            return {"error": err}

        if not tickets:
            return {"error": "SEAT_SELECTION_RULE_VIOLATED"}

        # Group tickets by showtime
        by_showtime: Dict[str, List[dict]] = {}
        for t in tickets:
            sh_id = t.get("showtime_id")
            if sh_id not in by_showtime:
                by_showtime[sh_id] = []
            by_showtime[sh_id].append(t)

        for sh_id, showtime_tickets in by_showtime.items():
            showtime = self.config.showtimes.get(sh_id)
            if not showtime:
                return {"error": "SHOWTIME_NOT_FOUND"}

            if not self._check_sell_by(showtime):
                return {"error": "SHOWTIME_NOT_FOUND"}

            if showtime.theatre_id != order.theatre_id:
                return {"error": f"Theatre mismatch: showtime theatre {showtime.theatre_id} != order theatre {order.theatre_id}"}

            if len(showtime_tickets) < 1:
                return {"error": "SEAT_SELECTION_RULE_VIOLATED"}

            # Count existing tickets for this showtime and total
            existing_sh_count = sum(
                1 for li in self.config.line_items.values()
                if li.order_id == order_id and li.item_type == "TICKET" and li.showtime_id == sh_id and not li.is_refunded
            )
            existing_total = sum(
                1 for li in self.config.line_items.values()
                if li.order_id == order_id and li.item_type == "TICKET" and not li.is_refunded
            )

            if existing_total + len(showtime_tickets) > 15:
                return {"error": "MAX_TICKETS_EXCEEDED"}
            if existing_sh_count + len(showtime_tickets) > 10:
                return {"error": "MAX_TICKETS_EXCEEDED"}

            # Collect selected seats
            selected_seats = []
            for tkt in showtime_tickets:
                seat_row = tkt.get("seat_row")
                seat_col = tkt.get("seat_column")
                tt_id = tkt.get("ticket_type_id")

                if seat_row is None or seat_col is None or not tt_id:
                    return {"error": "SEAT_SELECTION_RULE_VIOLATED"}

                selected_seats.append((seat_row, seat_col))

                tt = self.config.ticket_types.get(tt_id)
                if not tt or not tt.active:
                    return {"error": "INVALID_TICKET_TYPE"}

                # G12: Ticket type age range check
                customer_age = tkt.get("customer_age")
                age_err = self._check_ticket_type_age(tt_id, customer_age)
                if age_err:
                    return {"error": age_err}

                seat = self._find_seat_in_layout(showtime.seat_layout_id, seat_row, seat_col)
                if not seat:
                    return {"error": "SEAT_UNAVAILABLE"}

                key = f"{seat_row},{seat_col}"
                avail = self.config.seat_availability.get(sh_id, {})
                if avail.get(key) != "Available":
                    return {"error": "SEAT_ALREADY_RESERVED"}

                if seat.type in ("NotASeat", "NA", "Blocked"):
                    return {"error": "SEAT_UNAVAILABLE"}

            # G8: Gap rule
            if not self._check_gap_rule(showtime.seat_layout_id, sh_id, selected_seats):
                return {"error": "SEAT_SELECTION_RULE_VIOLATED"}

            # G9: Wheelchair-companion
            if not self._check_wheelchair_companion(showtime.seat_layout_id, selected_seats):
                return {"error": "SEAT_SELECTION_RULE_VIOLATED"}

            # G10: Sofa integrity
            if not self._check_sofa_integrity(showtime.seat_layout_id, selected_seats):
                return {"error": "SEAT_SELECTION_RULE_VIOLATED"}

            # MPAA checks
            movie = self.config.movies.get(showtime.movie_id)
            if movie:
                for tkt in showtime_tickets:
                    err_mpaa = self._check_mpaa_restrictions(showtime, movie, tkt.get("ticket_type_id"))
                    if err_mpaa:
                        return {"error": err_mpaa}

            local_date = self._get_local_date(showtime)
            is_discount_tuesday = self._is_tuesday(local_date)

            surcharge = self._get_surcharge(showtime)

            # Add line items
            for tkt in showtime_tickets:
                seat_row = tkt["seat_row"]
                seat_col = tkt["seat_column"]
                tt_id = tkt["ticket_type_id"]
                reward_id = tkt.get("apply_reward_id")

                seat = self._find_seat_in_layout(showtime.seat_layout_id, seat_row, seat_col)
                raw_tier = seat.seat_tier if seat and seat.seat_tier else "STANDARD"
                area_code = raw_tier.upper()

                # G15: Sightline tier restrictions
                if area_code == "VALUE" and not order.loyalty_card_number:
                    return {"error": "SEAT_SELECTION_RULE_VIOLATED"}

                # Determine if A_LIST gets Premier at Standard price
                effective_area = area_code
                is_a_list_premier = False
                if area_code == "PREMIER" and order.loyalty_card_number:
                    loyalty = self._find_loyalty_by_card(order.loyalty_card_number)
                    if loyalty and loyalty.tier == "A_LIST":
                        effective_area = "STANDARD"
                        is_a_list_premier = True

                tp = self._get_ticket_price_for_showtime(sh_id, tt_id, effective_area, order.loyalty_card_number)
                if not tp:
                    tp = self._get_ticket_price_for_showtime(sh_id, tt_id, "STANDARD", order.loyalty_card_number)
                if not tp:
                    return {"error": "INVALID_TICKET_TYPE"}

                if is_discount_tuesday:
                    base_price = 5.00
                else:
                    base_price = tp.price_including_tax

                # G15: Premier-tier seats add a premium surcharge unless the loyalty tier is A_LIST.
                # So for A_LIST members on Premier seats, the format surcharge is waived.
                total_price = base_price
                if not is_a_list_premier:
                    total_price += surcharge

                self.config.line_item_counter += 1
                li_id = f"li-{self.config.line_item_counter}"

                existing_line_items = [li for li in self.config.line_items.values() if li.order_id == order_id]
                max_ln = max([li.line_number for li in existing_line_items], default=0)

                li = OrderLineItem(
                    id=li_id, order_id=order_id, line_number=max_ln + 1,
                    item_type="TICKET", quantity=1,
                    unit_price=total_price, total_price=total_price,
                    ticket_type_id=tt_id, showtime_id=sh_id,
                    seat_row=seat_row, seat_column=seat_col,
                    seat_name=seat.seat_name if seat else None,
                    seat_tier=area_code,
                    premium_surcharge=surcharge,
                )
                self.config.line_items[li_id] = li

                if sh_id in self.config.seat_availability:
                    self.config.seat_availability[sh_id][f"{seat_row},{seat_col}"] = "Held"

        # Apply rewards
        for tkt in tickets:
            reward_id = tkt.get("apply_reward_id")
            if reward_id:
                reward = self.config.rewards.get(reward_id)
                if not reward or not reward.active:
                    return {"error": "REWARD_INVALID"}
                for li in self.config.line_items.values():
                    if li.order_id == order_id and li.item_type == "TICKET" and li.showtime_id == tkt["showtime_id"] and li.seat_row == tkt["seat_row"] and li.seat_column == tkt["seat_column"]:
                        if reward.type == "FREE_TICKET":
                            li.total_price = 0.0
                            li.unit_price = 0.0
                        elif reward.type == "DISCOUNTED_TICKET" and reward.discount_percentage:
                            discount = li.total_price * reward.discount_percentage / 100.0
                            li.total_price = max(0.0, li.total_price - discount)
                            li.unit_price = li.total_price
                        elif reward.type == "DISCOUNTED_TICKET" and reward.discount_amount:
                            li.total_price = max(0.0, li.total_price - reward.discount_amount)
                            li.unit_price = li.total_price
                        break

        order.status = "InProgress"
        self._refresh_order_expiry_internal(order)

        self._recalc_order_totals(order)

        return self._get_order_response(order)

    @tool
    def add_concessions_to_order(self, order_id: str, concessions: list) -> dict:
        """Adds concession line items to an order.

        Args:
            order_id: Order ID.
            concessions: List of dicts with product_id, quantity, modifier_choices, delivery_method, delivery_time_id.

        Returns:
            Updated Order with added line items.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "ORDER_NOT_FOUND"}

        err = self._check_order_modifiable(order)
        if err:
            return {"error": err}

        for item in concessions:
            product_id = item.get("product_id")
            quantity = item.get("quantity", 1)
            modifier_choices = item.get("modifier_choices", [])
            delivery_method = item.get("delivery_method", "EXPRESS_PICKUP")
            delivery_time_id = item.get("delivery_time_id")

            product = self.config.concession_products.get(product_id)
            if not product:
                return {"error": "PRODUCT_NOT_FOUND"}

            if product.theatre_id != order.theatre_id:
                return {"error": f"Theatre mismatch: product theatre {product.theatre_id} != order theatre {order.theatre_id}"}

            if not product.active:
                return {"error": "PRODUCT_UNAVAILABLE"}
            if product.disabled_thru_date:
                if self._compare_datetime(self._utc_now(), product.disabled_thru_date) < 0:
                    return {"error": "PRODUCT_UNAVAILABLE"}

            if quantity < 1 or quantity > 50:
                return {"error": "PRODUCT_NOT_FOUND"}

            for mg_id in product.modifier_group_ids:
                mg = self.config.modifier_groups.get(mg_id)
                if not mg:
                    continue
                if mg.is_required:
                    selected = [c for c in modifier_choices if any(
                        opt.get("id") == c for opt in mg.options
                    )]
                    if len(selected) < mg.max_selections:
                        return {"error": "MISSING_REQUIRED_MODIFIER"}

            if delivery_method == "DELIVERY_TO_SEAT":
                if not delivery_time_id:
                    return {"error": "INVALID_DELIVERY_METHOD"}
                dt = self.config.delivery_times.get(delivery_time_id)
                if not dt:
                    return {"error": "INVALID_DELIVERY_METHOD"}
                if dt.available_slots <= 0:
                    return {"error": "DELIVERY_TIME_UNAVAILABLE"}
            elif delivery_method not in ("EXPRESS_PICKUP", "DELIVERY_TO_SEAT", "THEATRE_PURCHASE"):
                return {"error": "INVALID_DELIVERY_METHOD"}

            unit_price = product.price
            total_price = unit_price * quantity

            self.config.line_item_counter += 1
            li_id = f"li-{self.config.line_item_counter}"
            existing_line_items = [li for li in self.config.line_items.values() if li.order_id == order_id]
            max_ln = max([li.line_number for li in existing_line_items], default=0)

            li = OrderLineItem(
                id=li_id, order_id=order_id, line_number=max_ln + 1,
                item_type="CONCESSION", quantity=quantity,
                unit_price=unit_price, total_price=total_price,
                concession_product_id=product_id,
                modifier_choices=modifier_choices if modifier_choices else None,
                delivery_method=delivery_method,
                delivery_time_id=delivery_time_id,
            )
            self.config.line_items[li_id] = li

        order.status = "InProgress"
        self._refresh_order_expiry_internal(order)
        self._recalc_order_totals(order)
        return self._get_order_response(order)

    @tool
    def remove_line_item_from_order(self, order_id: str, line_number: int) -> dict:
        """Removes a line item from an in-progress order.

        Args:
            order_id: Order ID.
            line_number: Line number of item to remove.

        Returns:
            Updated Order with removed item and recalculated totals.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "ORDER_NOT_FOUND"}

        err = self._check_order_modifiable(order)
        if err:
            return {"error": err}

        if order.status != "InProgress":
            return {"error": "ORDER_WRONG_STATUS"}

        li_to_remove = None
        for li in self.config.line_items.values():
            if li.order_id == order_id and li.line_number == line_number:
                li_to_remove = li
                break

        if not li_to_remove:
            return {"error": "LINE_ITEM_NOT_FOUND"}

        if li_to_remove.item_type == "TICKET" and li_to_remove.showtime_id and li_to_remove.seat_row is not None and li_to_remove.seat_column is not None:
            key = f"{li_to_remove.seat_row},{li_to_remove.seat_column}"
            avail = self.config.seat_availability.get(li_to_remove.showtime_id)
            if avail and avail.get(key) == "Held":
                avail[key] = "Available"

        del self.config.line_items[li_to_remove.id]

        remaining = sorted(
            [li for li in self.config.line_items.values() if li.order_id == order_id],
            key=lambda x: x.line_number
        )
        for idx, li in enumerate(remaining):
            li.line_number = idx + 1

        self._refresh_order_expiry_internal(order)
        self._recalc_order_totals(order)
        return self._get_order_response(order)

    @tool
    def get_order(self, order_id: str) -> dict:
        """Retrieves full order details.

        Args:
            order_id: Order ID.

        Returns:
            Order with all line items, payments, and status.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "ORDER_NOT_FOUND"}
        return self._get_order_response(order)

    @tool
    def list_orders(self, status: Optional[str] = None, customer_email: Optional[str] = None,
                    theatre_id: Optional[str] = None, showtime_id: Optional[str] = None,
                    date_from: Optional[str] = None, date_to: Optional[str] = None,
                    page: int = 1, per_page: int = 20) -> dict:
        """Lists orders with optional filters.

        Args:
            status: Filter by order status.
            customer_email: Filter by customer email.
            theatre_id: Filter by theatre.
            showtime_id: Filter by showtime.
            date_from: Start date (ISO 8601).
            date_to: End date (ISO 8601).
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated list of Order summaries.
        """
        if date_from and date_to and date_from > date_to:
            return {"error": "INVALID_DATE_RANGE"}
        if page < 1:
            return {"error": "PAGE_OUT_OF_RANGE"}
        per_page = min(per_page, 100)

        results = []
        for order in self.config.orders.values():
            if status and order.status != status:
                continue
            if customer_email and order.customer_email != customer_email:
                continue
            if theatre_id and order.theatre_id != theatre_id:
                continue
            if date_from and order.created_date_utc[:10] < date_from:
                continue
            if date_to and order.created_date_utc[:10] > date_to:
                continue
            if showtime_id:
                has_showtime = any(
                    li.showtime_id == showtime_id for li in self.config.line_items.values()
                    if li.order_id == order.id
                )
                if not has_showtime:
                    continue

            results.append({
                "id": order.id, "status": order.status, "theatre_id": order.theatre_id,
                "total": order.total, "created_date_utc": order.created_date_utc,
            })

        try:
            return self._paginate(results, page, per_page)
        except ValueError as e:
            return {"error": str(e)}

    @tool
    def add_payment_to_order(self, order_id: str, payment: dict) -> dict:
        """Adds a payment tender to an order.

        Args:
            order_id: Order ID.
            payment: Payment details dict with type and type-specific fields.

        Returns:
            Updated Order with payment added.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "ORDER_NOT_FOUND"}

        err = self._check_order_modifiable(order)
        if err:
            return {"error": err}

        existing_payments = [p for p in self.config.payments.values() if p.order_id == order_id]
        if existing_payments:
            return {"error": "PAYMENT_ALREADY_EXISTS"}

        ptype = payment.get("type")
        if ptype not in ("CREDIT_CARD", "LOYALTY_POINTS", "GIFT_CARD"):
            return {"error": "PAYMENT_ALREADY_EXISTS"}

        amount = 0.0
        gift_card_number = None
        points = 0
        card_type = None
        last_four = None
        token = None

        if ptype == "CREDIT_CARD":
            card_number = payment.get("card_number", "")
            if not self._luhn_check(card_number):
                return {"error": "INVALID_CARD_NUMBER"}
            if len(card_number) < 13 or len(card_number) > 19:
                return {"error": "INVALID_CARD_NUMBER"}

            expiry_month = payment.get("expiry_month")
            expiry_year = payment.get("expiry_year")
            cvv = str(payment.get("cvv", ""))

            if not self._check_card_expiry(expiry_month, expiry_year):
                return {"error": "INVALID_CARD_EXPIRY"}

            if not cvv.isdigit() or len(cvv) not in (3, 4):
                return {"error": "INVALID_CVV"}

            card_type = self._detect_card_type(card_number)
            last_four = card_number[-4:]
            amount = order.total - order.paid
            token = f"tok_{card_number[:6]}_{last_four}"

        elif ptype == "LOYALTY_POINTS":
            points = payment.get("points_to_redeem", 0)
            if not order.loyalty_card_number:
                return {"error": "INSUFFICIENT_LOYALTY_POINTS"}
            loyalty = self._find_loyalty_by_card(order.loyalty_card_number)
            if not loyalty:
                return {"error": "INSUFFICIENT_LOYALTY_POINTS"}
            if loyalty.points_balance < points:
                return {"error": "INSUFFICIENT_LOYALTY_POINTS"}
            loyalty.points_balance -= points
            amount = points / 100.0

        elif ptype == "GIFT_CARD":
            gift_card_number = payment.get("gift_card_number", "")
            balance = self.config.gift_cards.get(gift_card_number, -1)
            if balance < 0:
                return {"error": "INVALID_GIFT_CARD"}
            amount = min(order.total - order.paid, balance)
            if amount <= 0:
                return {"error": "GIFT_CARD_BALANCE_INSUFFICIENT"}
            self.config.gift_cards[gift_card_number] = balance - amount
            token = f"gift_{gift_card_number}"

        self.config.payment_counter += 1
        pay_id = f"pay-{self.config.payment_counter}"

        pay = Payment(
            id=pay_id, order_id=order_id, line_number=len(existing_payments) + 1,
            type=ptype, amount=amount,
            card_type=card_type, last_four=last_four, token=token,
            gift_card_number=gift_card_number if ptype == "GIFT_CARD" else None,
            loyalty_points_used=points if ptype == "LOYALTY_POINTS" else None,
            status="AUTHORIZED", created_at=self._utc_now(),
        )
        self.config.payments[pay_id] = pay
        order.paid += amount

        return self._get_order_response(order)

    @tool
    def submit_order(self, order_id: str, send_confirmation_email: bool = True) -> dict:
        """Submits/finalizes the order.

        Args:
            order_id: Order ID.
            send_confirmation_email: Whether to send confirmation email.

        Returns:
            Order with status transitioned.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "ORDER_NOT_FOUND"}

        if order.status not in ("InProgress", "Pending"):
            return {"error": "ORDER_WRONG_STATUS"}

        if self._check_order_expired(order):
            order.status = "Abandoned"
            self._release_order_seats(order)
            return {"error": "ORDER_EXPIRED"}

        payments = [p for p in self.config.payments.values() if p.order_id == order_id]
        if not payments:
            return {"error": "ORDER_NO_PAYMENT"}

        total_paid = sum(p.amount for p in payments)
        if abs(total_paid - order.total) > 0.01:
            return {"error": "INSUFFICIENT_PAYMENT"}

        for li in self.config.line_items.values():
            if li.order_id == order_id and li.item_type == "TICKET" and li.showtime_id and li.seat_row is not None and li.seat_column is not None:
                key = f"{li.seat_row},{li.seat_column}"
                avail = self.config.seat_availability.get(li.showtime_id, {})
                if avail.get(key) != "Held":
                    return {"error": "SEAT_LOST"}

        showtime_has_allocated = False
        for li in self.config.line_items.values():
            if li.order_id == order_id and li.item_type == "TICKET" and li.showtime_id:
                sh = self.config.showtimes.get(li.showtime_id)
                if sh and sh.is_allocated_seating:
                    showtime_has_allocated = True
                    break

        if showtime_has_allocated:
            order.status = "Fulfilled"
            for li in self.config.line_items.values():
                if li.order_id == order_id and li.item_type == "TICKET" and li.showtime_id and li.seat_row is not None and li.seat_column is not None:
                    key = f"{li.seat_row},{li.seat_column}"
                    avail = self.config.seat_availability.get(li.showtime_id)
                    if avail and avail.get(key) == "Held":
                        avail[key] = "Sold"
        else:
            order.status = "Submitted"

        order.submitted_date_utc = self._utc_now()
        order.confirmation_url = f"https://cinemapro.example/orders/{order_id}/confirmation"

        for p in payments:
            p.status = "CAPTURED"

        return self._get_order_response(order)

    @tool
    def refresh_order_expiry(self, order_id: str) -> dict:
        """Extends the expiry of an in-progress order.

        Args:
            order_id: Order ID.

        Returns:
            Order with refreshed expiry.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "ORDER_NOT_FOUND"}

        if order.status not in ("Pending", "InProgress"):
            return {"error": "ORDER_CANNOT_BE_EXTENDED"}

        for li in self.config.line_items.values():
            if li.order_id == order_id and li.item_type == "TICKET" and li.showtime_id:
                sh = self.config.showtimes.get(li.showtime_id)
                if sh:
                    if self._compare_datetime(self._utc_now(), sh.sell_until_date_time_utc) >= 0:
                        return {"error": "ORDER_CANNOT_BE_EXTENDED"}

        self._refresh_order_expiry_internal(order)
        # Do NOT call _recalc_order_totals here - just refresh expiry
        return self._get_order_response(order)

    @tool
    def cancel_order(self, order_id: str) -> dict:
        """Cancels/abandons an in-progress order.

        Args:
            order_id: Order ID.

        Returns:
            Updated Order with status 'Cancelled'.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "ORDER_NOT_FOUND"}

        if order.status in ("Fulfilled", "Submitted"):
            return {"error": "ORDER_ALREADY_FULFILLED"}

        if order.status in ("Pending", "InProgress"):
            order.status = "Cancelled"
            self._release_order_seats(order)

        return self._get_order_response(order)

    @tool
    def refund_order(self, order_id: str, line_numbers: Optional[list] = None,
                     reason: Optional[str] = None, self_service: bool = True) -> dict:
        """Refunds all or part of a submitted/fulfilled order.

        Args:
            order_id: Order ID.
            line_numbers: Line numbers to refund. If omitted, refund all refundable items.
            reason: Reason for refund.
            self_service: Whether this is a self-service refund.

        Returns:
            Refund summary.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "ORDER_NOT_FOUND"}

        if order.status not in ("Submitted", "Fulfilled", "PartiallyRefunded"):
            return {"error": "ORDER_NOT_REFUNDABLE"}

        order_items = sorted(
            [li for li in self.config.line_items.values() if li.order_id == order_id and not li.is_refunded],
            key=lambda x: x.line_number
        )

        if line_numbers:
            items_to_refund = [li for li in order_items if li.line_number in line_numbers]
        else:
            items_to_refund = order_items

        if not items_to_refund:
            return {"error": "LINE_ITEM_NOT_REFUNDABLE"}

        total_refundable_amount = 0.0
        total_booking_fees_on_order = order.booking_fees
        refund_results = []

        # Count total non-refunded items and items being refunded now
        total_items = len(order_items)
        items_being_refunded = len(items_to_refund)

        for li in items_to_refund:
            if li.item_type == "TICKET" and li.showtime_id:
                sh = self.config.showtimes.get(li.showtime_id)
                if sh:
                    if self._compare_datetime(self._utc_now(), sh.feature_start_date_time_utc) >= 0:
                        refund_results.append({
                            "line_number": li.line_number,
                            "refundable": False,
                            "reason": "PAST_REFUND_WINDOW",
                        })
                        continue

            if li.is_refunded:
                refund_results.append({
                    "line_number": li.line_number,
                    "refundable": False,
                    "reason": "LINE_ITEM_ALREADY_REFUNDED",
                })
                continue

            # G30: Booking fees are non-refundable for partial refunds.
            # For each ticket refunded, subtract proportional booking fee.
            # The booking fee is baked into the order total separately from line items.
            refund_amount = li.total_price

            li.is_refunded = True
            li.refunded_amount = refund_amount
            total_refundable_amount += refund_amount

            if li.item_type == "TICKET" and li.showtime_id and li.seat_row is not None and li.seat_column is not None:
                key = f"{li.seat_row},{li.seat_column}"
                avail = self.config.seat_availability.get(li.showtime_id)
                if avail and avail.get(key) == "Sold":
                    avail[key] = "Available"

            refund_results.append({
                "line_number": li.line_number,
                "refundable": True,
                "refunded_amount": refund_amount,
            })

        # After refunding, recalculate order totals which will adjust booking_fees
        self._recalc_order_totals(order)

        remaining_items = [li for li in self.config.line_items.values() if li.order_id == order_id and not li.is_refunded]
        if not remaining_items:
            order.status = "Refunded"
        else:
            order.status = "PartiallyRefunded"

        payments = [p for p in self.config.payments.values() if p.order_id == order_id]
        for p in payments:
            p.status = "REFUNDED"

        order.paid = max(0.0, order.paid - total_refundable_amount)

        return {
            "order_id": order_id,
            "order_status": order.status,
            "total_refunded": total_refundable_amount,
            "items": refund_results,
        }

    @tool
    def check_refund_eligibility(self, order_id: str) -> dict:
        """Checks whether order items can be refunded.

        Args:
            order_id: Order ID.

        Returns:
            Per-line-item refund eligibility.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "ORDER_NOT_FOUND"}

        results = []
        for li in self.config.line_items.values():
            if li.order_id != order_id:
                continue

            refundable = True
            self_service_refundable = True
            picked_up = False
            non_refundable_reason = None

            if li.is_refunded:
                refundable = False
                non_refundable_reason = "LINE_ITEM_ALREADY_REFUNDED"
            elif li.item_type == "TICKET" and li.showtime_id:
                sh = self.config.showtimes.get(li.showtime_id)
                if sh and self._compare_datetime(self._utc_now(), sh.feature_start_date_time_utc) >= 0:
                    refundable = False
                    self_service_refundable = False
                    non_refundable_reason = "PAST_REFUND_WINDOW"

            results.append({
                "line_number": li.line_number,
                "item_type": li.item_type,
                "refundable": refundable,
                "self_service_refundable": self_service_refundable,
                "picked_up": picked_up,
                "non_refundable_reason": non_refundable_reason,
            })

        return {"items": results}

    @tool
    def get_concessions_for_theatre(self, theatre_id: str, category: Optional[str] = None,
                                    group: Optional[str] = None) -> dict:
        """Lists available concession products for a theatre.

        Args:
            theatre_id: Theatre ID.
            category: Filter by category.
            group: Filter by group.

        Returns:
            List of ConcessionProduct objects.
        """
        if theatre_id not in self.config.theatres:
            return {"error": "THEATRE_NOT_FOUND"}

        results = []
        for prod in self.config.concession_products.values():
            if prod.theatre_id != theatre_id:
                continue
            if not prod.active:
                continue
            if category and prod.category != category:
                continue
            if group and prod.group != group:
                continue

            result = prod.model_dump()
            result["modifier_groups"] = []
            for mg_id in prod.modifier_group_ids:
                mg = self.config.modifier_groups.get(mg_id)
                if mg:
                    result["modifier_groups"].append(mg.model_dump())
            results.append(result)

        return {"concession_products": results}

    @tool
    def get_concession_delivery_times(self, showtime_id: str) -> dict:
        """Retrieves available delivery-to-seat time slots for a showtime.

        Args:
            showtime_id: Showtime ID.

        Returns:
            List of ConcessionDeliveryTime objects.
        """
        if showtime_id not in self.config.showtimes:
            return {"error": "SHOWTIME_NOT_FOUND"}

        results = []
        for dt in self.config.delivery_times.values():
            if dt.showtime_id == showtime_id:
                results.append(dt.model_dump())
        return {"delivery_times": results}

    @tool
    def get_loyalty_account(self, card_number: Optional[str] = None, email: Optional[str] = None) -> dict:
        """Looks up a loyalty account.

        Args:
            card_number: Loyalty card number.
            email: Account email.

        Returns:
            LoyaltyAccount with points balance and tier.
        """
        if not card_number and not email:
            return {"error": "INVALID_CREDENTIALS"}

        for acct in self.config.loyalty_accounts.values():
            if acct.status != "Active":
                continue
            if card_number and acct.card_number == card_number:
                return acct.model_dump()
            if email and acct.email == email:
                return acct.model_dump()

        return {"error": "LOYALTY_ACCOUNT_NOT_FOUND"}

    @tool
    def get_loyalty_rewards(self, loyalty_card_number: str, showtime_id: Optional[str] = None) -> dict:
        """Lists available rewards for a loyalty account.

        Args:
            loyalty_card_number: Loyalty card number.
            showtime_id: Optional filter by showtime.

        Returns:
            List of Reward objects filtered by tier eligibility.
        """
        loyalty = self._find_loyalty_by_card(loyalty_card_number)
        if not loyalty:
            return {"error": "LOYALTY_ACCOUNT_NOT_FOUND"}

        results = []
        for reward in self.config.rewards.values():
            if not reward.active:
                continue
            if loyalty.tier not in reward.applicable_tiers:
                continue
            results.append(reward.model_dump())

        return {"rewards": results}

    @tool
    def apply_loyalty_reward_to_order(self, order_id: str, reward_id: str, line_numbers: Optional[list] = None) -> dict:
        """Applies a loyalty reward to order line items.

        Args:
            order_id: Order ID.
            reward_id: Reward ID.
            line_numbers: Specific line numbers to apply reward to.

        Returns:
            Updated Order with reward discounts reflected.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "ORDER_NOT_FOUND"}

        err = self._check_order_modifiable(order)
        if err:
            return {"error": err}

        if not order.loyalty_card_number:
            return {"error": "REWARD_NOT_APPLICABLE"}

        loyalty = self._find_loyalty_by_card(order.loyalty_card_number)
        if not loyalty:
            return {"error": "REWARD_NOT_FOUND"}

        reward = self.config.rewards.get(reward_id)
        if not reward or not reward.active:
            return {"error": "REWARD_NOT_FOUND"}

        if loyalty.tier not in reward.applicable_tiers:
            return {"error": "REWARD_NOT_APPLICABLE"}

        if loyalty.points_balance < reward.points_cost:
            return {"error": "INSUFFICIENT_POINTS"}

        if line_numbers:
            items = [li for li in self.config.line_items.values() if li.order_id == order_id and li.line_number in line_numbers and not li.is_refunded]
        else:
            items = [li for li in self.config.line_items.values() if li.order_id == order_id and not li.is_refunded]

        if not items:
            return {"error": "REWARD_NOT_APPLICABLE"}

        applied = False
        for li in items:
            if reward.type == "FREE_CONCESSION" and li.item_type == "CONCESSION":
                if reward.concession_product_id and li.concession_product_id == reward.concession_product_id:
                    discount = li.total_price
                    li.total_price = 0.0
                    li.unit_price = 0.0
                    applied = True
                elif not reward.concession_product_id:
                    discount = li.total_price
                    li.total_price = 0.0
                    li.unit_price = 0.0
                    applied = True
            elif reward.type == "FREE_TICKET" and li.item_type == "TICKET":
                if reward.ticket_type_id and li.ticket_type_id == reward.ticket_type_id:
                    li.total_price = 0.0
                    li.unit_price = 0.0
                    applied = True
                elif not reward.ticket_type_id:
                    li.total_price = 0.0
                    li.unit_price = 0.0
                    applied = True
            elif reward.type == "DISCOUNTED_TICKET" and li.item_type == "TICKET":
                if reward.discount_percentage:
                    li.total_price = li.total_price * (1 - reward.discount_percentage / 100.0)
                    li.unit_price = li.total_price
                    applied = True
                elif reward.discount_amount:
                    li.total_price = max(0.0, li.total_price - reward.discount_amount)
                    li.unit_price = li.total_price
                    applied = True
            elif reward.type == "DISCOUNTED_CONCESSION" and li.item_type == "CONCESSION":
                if reward.discount_amount:
                    li.total_price = max(0.0, li.total_price - reward.discount_amount)
                    li.unit_price = li.total_price
                    applied = True

        if not applied:
            return {"error": "REWARD_NOT_APPLICABLE"}

        loyalty.points_balance -= reward.points_cost

        self._recalc_order_totals(order)
        return self._get_order_response(order)

    @tool
    def get_showtime_ticket_availability(self, showtime_id: str) -> dict:
        """Quick availability summary for a showtime.

        Args:
            showtime_id: Showtime ID.

        Returns:
            Summary with seat counts.
        """
        showtime = self.config.showtimes.get(showtime_id)
        if not showtime:
            return {"error": "SHOWTIME_NOT_FOUND"}

        avail = self.config.seat_availability.get(showtime_id, {})
        total = 0
        available = 0
        sold = 0
        blocked = 0

        for key, status in avail.items():
            if status == "Blocked":
                blocked += 1
            elif status == "Sold":
                sold += 1
            elif status == "Available":
                available += 1
            total += 1

        return {
            "total_seats": total,
            "available_seats": available,
            "sold_seats": sold,
            "blocked_seats": blocked,
            "is_sold_out": available == 0,
            "sell_until_utc": showtime.sell_until_date_time_utc,
        }

    @tool
    def generate_barcode(self, order_id: str, type: str = "qr", height: Optional[int] = None, width: Optional[int] = None) -> dict:
        """Generates a barcode for an order confirmation.

        Args:
            order_id: Order ID.
            type: 'qr' or 'code128'.
            height: Optional height in pixels.
            width: Optional width in pixels.

        Returns:
            Barcode image URL.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "ORDER_NOT_FOUND"}

        if order.status != "Fulfilled":
            return {"error": "ORDER_NOT_FULFILLED"}

        url = f"https://cinemapro.example/barcodes/{order_id}?type={type}"
        if height:
            url += f"&height={height}"
        if width:
            url += f"&width={width}"

        return {"barcode_url": url}

    # -----------------------------------------------------------------------
    # Helper methods
    # -----------------------------------------------------------------------

    def _luhn_check(self, card_number: str) -> bool:
        """Validate card number using Luhn algorithm."""
        if not card_number.isdigit():
            return False
        digits = [int(d) for d in card_number]
        for i in range(len(digits) - 2, -1, -2):
            digits[i] *= 2
            if digits[i] > 9:
                digits[i] -= 9
        return sum(digits) % 10 == 0

    def _detect_card_type(self, card_number: str) -> str:
        """Detect card type from number prefix."""
        if card_number.startswith("4"):
            return "VISA"
        elif card_number.startswith("5"):
            return "MASTERCARD"
        elif card_number.startswith("3"):
            return "AMEX"
        elif card_number.startswith("6"):
            return "DISCOVER"
        return "VISA"

    def _check_card_expiry(self, month: Optional[int], year: Optional[int]) -> bool:
        """Check if card expiry is in the future."""
        if not month or not year:
            return False
        if month < 1 or month > 12:
            return False
        now = self._utc_now()
        parts = self._parse_iso_datetime(now)
        cur_year, cur_month = parts[0], parts[1]
        if year < cur_year:
            return False
        if year == cur_year and month < cur_month:
            return False
        return True


TOOL_CLASS = CinemaPro
