from pydantic import BaseModel, Field
from typing import Dict, List, Optional
from src.utils.decorator import tool

# =============================================================================
# Database Schema
# =============================================================================

class Movie(BaseModel):
    """A movie in the cinema system."""
    id: str = Field(..., description="Unique movie identifier")
    name: str = Field(default="", description="Full movie title")
    sortable_name: str = Field(default="", description="Sortable title (leading articles moved)")
    synopsis: str = Field(default="", description="Plot summary")
    genre: str = Field(default="", description="Primary genre classification (ACTION, COMEDY, etc.)")
    mpaa_rating: str = Field(default="NR", description="MPAA rating (G, PG, PG-13, R, NC-17, NR)")
    rating_descriptors: str = Field(default="", description="Content descriptors")
    runtime_minutes: int = Field(default=0, ge=0, description="Feature film duration in minutes")
    release_date_utc: str = Field(default="", description="Public release date (ISO 8601)")
    distributor_code: str = Field(default="", description="Distributor identifier")
    imdb_id: str = Field(default="", pattern=r"^tt\d+$", description="IMDb identifier")
    poster_url: str = Field(default="", description="Movie poster image URL")
    trailer_url: str = Field(default="", description="Movie trailer URL")
    has_scheduled_showtimes: bool = Field(default=False, description="Whether showtimes are currently scheduled")
    is_now_playing: bool = Field(default=False, description="Available in theatres now")
    is_coming_soon: bool = Field(default=False, description="Pre-release")
    active: bool = Field(default=True, description="Whether movie is active in the system")


class Theatre(BaseModel):
    """A theatre location."""
    id: str = Field(..., description="Unique theatre identifier")
    name: str = Field(default="", description="Theatre brand name")
    long_name: str = Field(default="", description="Full theatre name with location details")
    slug: str = Field(default="", description="URL slug for the theatre")
    address_line_1: str = Field(default="", description="Street address")
    address_line_2: str = Field(default="", description="Suite/floor")
    city: str = Field(default="", description="City name")
    state: str = Field(default="", description="State/province code")
    postal_code: str = Field(default="", description="ZIP/Postal code")
    country: str = Field(default="US", description="ISO 3166-1 alpha-2 country code")
    latitude: float = Field(default=0.0, description="Geographic latitude")
    longitude: float = Field(default=0.0, description="Geographic longitude")
    timezone: str = Field(default="America/New_York", description="IANA timezone (e.g., America/New_York)")
    utc_offset: str = Field(default="-05:00", pattern=r"^[+-]\d{2}:\d{2}$", description="UTC offset")
    phone_number: str = Field(default="", description="Guest services phone in E.164 format")
    is_closed: bool = Field(default=False, description="Whether theatre is permanently closed")
    market_id: str = Field(default="", description="Geographic market identifier")
    brand: str = Field(default="", description="Theatre sub-brand (e.g., AMC Dine-In)")
    amenities: List[str] = Field(default=[], description="Feature flags: IMAX, DOLBY_CINEMA, REAL_D_3D, D_BOX, RESERVED_SEATING")


class Screen(BaseModel):
    """A screen/auditorium within a theatre."""
    id: str = Field(..., description="Unique screen identifier")
    theatre_id: str = Field(..., description="Foreign key to Theatre")
    screen_number: int = Field(default=0, ge=0, description="Local screen number")
    name: str = Field(default="", description="Screen name (e.g., Auditorium 1)")
    premium_format: str = Field(default="STANDARD", description="Premium format capability")
    is_allocated_seating: bool = Field(default=True, description="Whether seats can be pre-selected")
    seat_layout_id: str = Field(default="", description="Current active seat layout ID")
    accessibility_features: List[str] = Field(default=[], description="Accessibility features (wheelchair access, companion seating)")


class Seat(BaseModel):
    """A single seat within a seat layout."""
    row: int = Field(..., ge=0, description="Row index (0-based)")
    column: int = Field(..., ge=0, description="Column index (0-based)")
    seat_name: str = Field(default="", description="Display name (e.g., A1)")
    type: str = Field(default="CanReserve", description="Type: CanReserve, NotASeat, Blocked, Wheelchair, Companion, GeneralAdmission, NA, LoveSeatLeft, LoveSeatRight")
    seat_tier: str = Field(default="Standard", description="Sightline pricing tier: Value, Standard, Premier")
    wheelchair_linked_seat_id: Optional[str] = Field(default=None, description="If Companion, links to Wheelchair seat ID")
    sofa_group_id: Optional[str] = Field(default=None, description="If LoveSeat, groups paired seats together")


class SeatLayout(BaseModel):
    """A seat layout/grid for a screen."""
    id: str = Field(..., description="Unique layout identifier")
    screen_id: str = Field(..., description="Foreign key to Screen")
    version_number: int = Field(default=1, ge=1, description="Incremented when seats are reconfigured")
    rows: int = Field(default=0, ge=0, description="Number of rows in grid")
    columns: int = Field(default=0, ge=0, description="Number of columns in grid")
    seats: List[Seat] = Field(default=[], description="All Seat objects in the layout")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Layout creation timestamp (ISO 8601)")


class Showtime(BaseModel):
    """A scheduled screening of a movie."""
    id: str = Field(..., description="Unique showtime identifier")
    movie_id: str = Field(..., description="Foreign key to Movie")
    screen_id: str = Field(..., description="Foreign key to Screen")
    theatre_id: str = Field(..., description="Foreign key to Theatre (denormalized)")
    performance_number: int = Field(default=0, ge=0, description="Back-end performance number")
    show_date_time_utc: str = Field(default="", description="Screening start in UTC")
    show_date_time_local: str = Field(default="", description="Screening start in theatre local time")
    sell_until_date_time_utc: str = Field(default="", description="Deadline for online ticket sales")
    trailer_duration_minutes: int = Field(default=15, ge=0, description="Pre-show trailer/ad content duration")
    cleanup_duration_minutes: int = Field(default=10, ge=0, description="Post-show cleanup buffer")
    feature_start_date_time_utc: str = Field(default="", description="Computed: show_date_time_utc + trailer_duration")
    feature_end_date_time_utc: str = Field(default="", description="Computed: feature_start + movie.runtime_minutes")
    is_allocated_seating: bool = Field(default=True, description="Whether this showtime supports seat selection")
    seat_layout_id: str = Field(default="", description="Layout used for this showtime")
    status: str = Field(default="SCHEDULED", description="SCHEDULED, ON_SALE, SOLD_OUT, CANCELLED")
    attributes: List[str] = Field(default=[], description="Premium format flags inherited from screen")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Record creation timestamp")


class TicketType(BaseModel):
    """A type of ticket (Adult, Child, Senior, etc.)."""
    id: str = Field(..., description="Unique ticket type identifier")
    code: str = Field(default="", description="Short code (e.g., ADULT, CHILD, SENIOR)")
    name: str = Field(default="", description="Display name")
    description: str = Field(default="", description="Eligibility description")
    min_age: Optional[int] = Field(default=None, ge=0, description="Minimum age (null = no minimum)")
    max_age: Optional[int] = Field(default=None, ge=0, description="Maximum age (null = no maximum)")
    active: bool = Field(default=True, description="Whether ticket type is available")


class TicketPrice(BaseModel):
    """Pricing for a specific ticket type + sightline zone for a showtime."""
    id: str = Field(..., description="Unique price identifier")
    showtime_id: str = Field(..., description="Foreign key to Showtime")
    ticket_type_id: str = Field(..., description="Foreign key to TicketType")
    area_category_code: str = Field(default="STANDARD", description="Sightline zone (VALUE, STANDARD, PREMIER)")
    price_including_tax: float = Field(default=0.0, ge=0, description="Ticket price including tax")
    price_excluding_tax: float = Field(default=0.0, ge=0, description="Ticket price before tax")
    tax_amount: float = Field(default=0.0, ge=0, description="Tax component (computed)")
    booking_fee_including_tax: float = Field(default=0.0, ge=0, description="Online booking/convenience fee")
    is_default: bool = Field(default=False, description="Whether this is the default price for the showtime")
    restrictions: List[str] = Field(default=[], description="Restriction types: Member, MemberReward, Voucher, Discount")
    reward_id: Optional[str] = Field(default=None, description="If MemberReward restriction, which reward enables this price")
    active: bool = Field(default=True, description="Whether this price is current")


class ConcessionModifierGroup(BaseModel):
    """A modifier group for concession products."""
    id: str = Field(..., description="Unique modifier group identifier")
    name: str = Field(default="", description="Group display name")
    is_required: bool = Field(default=False, description="Whether a selection is mandatory")
    max_selections: int = Field(default=1, ge=1, description="Maximum number of choices")
    options: List[str] = Field(default=[], description="Available modifier option IDs")


class ModifierOption(BaseModel):
    """An option within a concession modifier group."""
    id: str = Field(..., description="Unique option identifier")
    modifier_group_id: str = Field(..., description="Foreign key to ConcessionModifierGroup")
    name: str = Field(default="", description="Option display name")
    price_adjustment: float = Field(default=0.0, description="Additional price if selected")
    sort_order: int = Field(default=0, ge=0, description="Display order")


class ConcessionProduct(BaseModel):
    """A concession product available at a theatre."""
    id: str = Field(..., description="Unique product identifier")
    theatre_id: str = Field(..., description="Foreign key to Theatre")
    name: str = Field(default="", description="Product display name")
    description: str = Field(default="", description="Product description")
    category: str = Field(default="", description="Category (POPCORN, DRINKS, etc.)")
    group: str = Field(default="", description="Sub-group (e.g., LARGE_DRINKS)")
    price: float = Field(default=0.0, ge=0, description="Price including tax")
    estimated_price_with_fees: float = Field(default=0.0, ge=0, description="Price with estimated fees")
    tax: float = Field(default=0.0, ge=0, description="Tax component")
    sku: str = Field(default="", description="Stock keeping unit")
    prep_time_minutes: int = Field(default=0, ge=0, description="Estimated preparation time")
    is_combo: bool = Field(default=False, description="Whether this is a combo/bundle")
    combo_component_ids: List[str] = Field(default=[], description="IDs of constituent products if combo")
    modifier_group_ids: List[str] = Field(default=[], description="IDs of optional/required modifier groups")
    upsell_group_id: Optional[str] = Field(default=None, description="Upsell suggestion group ID")
    image_small_url: str = Field(default="", description="Small product image URL")
    image_large_url: str = Field(default="", description="Large product image URL")
    disabled_thru_date: Optional[str] = Field(default=None, description="Temporary disablement expiry")
    active: bool = Field(default=True, description="Whether product is available")


class Order(BaseModel):
    """A customer order."""
    id: str = Field(..., description="Unique order identifier")
    status: str = Field(default="Pending", description="Order lifecycle status (Pending, InProgress, Submitted, Fulfilled, etc.)")
    theatre_id: str = Field(..., description="Foreign key to Theatre")
    customer_email: str = Field(default="", description="Contact email")
    customer_phone: str = Field(default="", description="Contact phone in E.164 format")
    subtotal: float = Field(default=0.0, ge=0, description="Sum of all item prices before tax/fees")
    tax: float = Field(default=0.0, ge=0, description="Total tax amount")
    booking_fees: float = Field(default=0.0, ge=0, description="Total convenience/booking fees")
    savings: float = Field(default=0.0, ge=0, description="Discounts and waived fees")
    total: float = Field(default=0.0, ge=0, description="Grand total (subtotal + tax + fees - savings)")
    paid: float = Field(default=0.0, ge=0, description="Amount covered by payment tenders")
    expires_at: str = Field(default="", description="Timestamp when order auto-cancels (ISO 8601)")
    created_date_utc: str = Field(default="2024-01-01T00:00:00Z", description="Order creation timestamp")
    submitted_date_utc: Optional[str] = Field(default=None, description="Order submission/fulfillment timestamp")
    confirmation_url: Optional[str] = Field(default=None, description="URL for order confirmation page")
    loyalty_card_number: Optional[str] = Field(default=None, description="Associated loyalty card")
    amc_account_id: Optional[str] = Field(default=None, description="Associated account ID")


class OrderLineItem(BaseModel):
    """A single line item within an order."""
    id: str = Field(..., description="Unique line item identifier")
    order_id: str = Field(..., description="Foreign key to Order")
    line_number: int = Field(..., ge=1, description="Display line number")
    item_type: str = Field(..., description="TICKET or CONCESSION")
    quantity: int = Field(default=1, ge=1, description="Quantity")
    unit_price: float = Field(default=0.0, ge=0, description="Price per unit")
    total_price: float = Field(default=0.0, ge=0, description="quantity * unit_price")
    ticket_type_id: Optional[str] = Field(default=None, description="If TICKET, foreign key to TicketType")
    showtime_id: Optional[str] = Field(default=None, description="If TICKET, foreign key to Showtime")
    seat_row: Optional[int] = Field(default=None, ge=0, description="If TICKET, selected seat row")
    seat_column: Optional[int] = Field(default=None, ge=0, description="If TICKET, selected seat column")
    seat_name: Optional[str] = Field(default=None, description="If TICKET, selected seat name")
    seat_tier: Optional[str] = Field(default=None, description="If TICKET, seat Sightline tier")
    premium_surcharge: float = Field(default=0.0, ge=0, description="If TICKET, premium format surcharge")
    concession_product_id: Optional[str] = Field(default=None, description="If CONCESSION, product ID")
    modifier_choices: List[str] = Field(default=[], description="Selected modifier option IDs")
    delivery_method: str = Field(default="EXPRESS_PICKUP", description="EXPRESS_PICKUP or DELIVERY_TO_SEAT")
    delivery_time_id: Optional[str] = Field(default=None, description="If DELIVERY_TO_SEAT, selected slot ID")
    is_refunded: bool = Field(default=False, description="Whether line has been refunded")
    refunded_amount: float = Field(default=0.0, ge=0, description="Amount refunded if refunded")
    picked_up: bool = Field(default=False, description="Whether concession has been picked up (for EXPRESS_PICKUP)")


class Payment(BaseModel):
    """A payment tender applied to an order."""
    id: str = Field(..., description="Unique payment identifier")
    order_id: str = Field(..., description="Foreign key to Order")
    line_number: int = Field(..., ge=1, description="Payment sequence number")
    type: str = Field(..., description="CREDIT_CARD, LOYALTY_POINTS, GIFT_CARD, STORED_VALUE")
    amount: float = Field(..., ge=0, description="Amount tendered")
    card_type: Optional[str] = Field(default=None, description="If CREDIT_CARD, card brand (VISA, MASTERCARD, etc.)")
    last_four: Optional[str] = Field(default=None, pattern=r"^\d{4}$", description="Last 4 digits")
    token: Optional[str] = Field(default=None, description="Payment token")
    gift_card_number: Optional[str] = Field(default=None, description="If GIFT_CARD, card number")
    loyalty_points_used: Optional[int] = Field(default=None, ge=0, description="If LOYALTY_POINTS, points redeemed")
    status: str = Field(default="AUTHORIZED", description="AUTHORIZED, CAPTURED, REFUNDED, FAILED")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Payment creation timestamp")


class ConcessionDeliveryTime(BaseModel):
    """A delivery-to-seat time slot for a showtime."""
    id: str = Field(..., description="Unique slot identifier")
    showtime_id: str = Field(..., description="Foreign key to Showtime")
    delivery_date_time_utc: str = Field(default="", description="When items will be delivered")
    delivery_date_time_local: str = Field(default="", description="Local delivery time")
    available_slots: int = Field(default=0, ge=0, description="Remaining capacity for this time")
    is_default: bool = Field(default=False, description="Whether this is the default suggested time")


class LoyaltyAccount(BaseModel):
    """A loyalty rewards account."""
    id: str = Field(..., description="Unique account identifier")
    card_number: str = Field(..., description="Loyalty card number (unique)")
    tier: str = Field(default="INSIDER", description="INSIDER, PREMIER, A_LIST")
    first_name: str = Field(default="", description="Account holder first name")
    last_name: str = Field(default="", description="Account holder last name")
    email: str = Field(default="", description="Account email")
    phone: str = Field(default="", description="Mobile phone number in E.164")
    points_balance: int = Field(default=0, ge=0, description="Current available points")
    points_earned_lifetime: int = Field(default=0, ge=0, description="Total points earned all time")
    status: str = Field(default="Active", description="Active, Inactive, Closed")
    is_earn_enabled: bool = Field(default=True, description="Whether account can earn points")
    is_redeem_enabled: bool = Field(default=True, description="Whether account can redeem points")
    favorite_theatre_id: Optional[str] = Field(default=None, description="Preferred theatre ID")
    birth_date: Optional[str] = Field(default=None, description="Birth date for birthday rewards")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Account creation date")
    expires_at: Optional[str] = Field(default=None, description="Points expiry date")


class PointTransaction(BaseModel):
    """A record of points earned or spent on a loyalty account."""
    id: str = Field(..., description="Unique transaction identifier")
    loyalty_account_id: str = Field(..., description="Foreign key to LoyaltyAccount")
    amount: int = Field(..., description="Positive for earned, negative for spent")
    balance_after: int = Field(..., ge=0, description="Account balance after this transaction")
    transaction_type: str = Field(..., description="EARNED, SPENT, EXPIRED, ADJUSTMENT")
    earned_date_utc: str = Field(default="", description="When points were earned (for EARNED type)")
    showtime_id: Optional[str] = Field(default=None, description="Showtime that earned these points (for ticket purchases)")
    expiry_date: str = Field(default="", description="When these points expire (earned_date + 12 months)")
    reference_id: Optional[str] = Field(default=None, description="Reference to order/reward that caused this transaction")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Transaction creation timestamp")


class Reward(BaseModel):
    """A loyalty reward that can be redeemed."""
    id: str = Field(..., description="Unique reward identifier")
    name: str = Field(default="", description="Reward display name")
    description: str = Field(default="", description="Description")
    type: str = Field(..., description="FREE_TICKET, DISCOUNTED_TICKET, FREE_CONCESSION, DISCOUNTED_CONCESSION, POINTS_MULTIPLIER")
    points_cost: int = Field(default=0, ge=0, description="Points needed to redeem")
    ticket_type_id: Optional[str] = Field(default=None, description="If ticket reward, applicable ticket type")
    concession_product_id: Optional[str] = Field(default=None, description="If concession reward, applicable product")
    discount_percentage: Optional[float] = Field(default=None, ge=0, le=100, description="If discount, percentage off")
    discount_amount: Optional[float] = Field(default=None, ge=0, description="If fixed discount, amount off")
    applicable_tiers: List[str] = Field(default=[], description="Which loyalty tiers can use this")
    active: bool = Field(default=True, description="Whether reward is currently available")


class CinemaProScenario(BaseModel):
    """Top-level scenario model holding the complete cinema environment state."""
    current_time: str = Field(default="2024-06-15T14:00:00Z", description="Current simulation time (ISO 8601)")
    movies: Dict[str, Movie] = Field(default={}, description="Movies keyed by movie ID")
    theatres: Dict[str, Theatre] = Field(default={}, description="Theatres keyed by theatre ID")
    screens: Dict[str, Screen] = Field(default={}, description="Screens keyed by screen ID")
    seat_layouts: Dict[str, SeatLayout] = Field(default={}, description="Seat layouts keyed by layout ID")
    showtimes: Dict[str, Showtime] = Field(default={}, description="Showtimes keyed by showtime ID")
    ticket_types: Dict[str, TicketType] = Field(default={}, description="Ticket types keyed by ticket type ID")
    ticket_prices: Dict[str, TicketPrice] = Field(default={}, description="Ticket prices keyed by price ID")
    concession_products: Dict[str, ConcessionProduct] = Field(default={}, description="Concession products keyed by product ID")
    modifier_groups: Dict[str, ConcessionModifierGroup] = Field(default={}, description="Modifier groups keyed by group ID")
    modifier_options: Dict[str, ModifierOption] = Field(default={}, description="Modifier options keyed by option ID")
    orders: Dict[str, Order] = Field(default={}, description="Orders keyed by order ID")
    order_line_items: Dict[str, OrderLineItem] = Field(default={}, description="Order line items keyed by line item ID")
    payments: Dict[str, Payment] = Field(default={}, description="Payments keyed by payment ID")
    loyalty_accounts: Dict[str, LoyaltyAccount] = Field(default={}, description="Loyalty accounts keyed by account ID")
    rewards: Dict[str, Reward] = Field(default={}, description="Rewards keyed by reward ID")
    concession_delivery_times: Dict[str, ConcessionDeliveryTime] = Field(default={}, description="Delivery times keyed by slot ID")
    point_transactions: Dict[str, PointTransaction] = Field(default={}, description="Point transactions keyed by transaction ID")
    next_entity_id: int = Field(default=1, ge=1, description="Counter for generating unique IDs")


DATABASE_SCHEMA = [
    Movie, Theatre, Screen, Seat, SeatLayout, Showtime,
    TicketType, TicketPrice, ConcessionModifierGroup, ModifierOption,
    ConcessionProduct, Order, OrderLineItem, Payment,
    ConcessionDeliveryTime, LoyaltyAccount, PointTransaction, Reward,
    CinemaProScenario
]


# =============================================================================
# Environment Class
# =============================================================================

class CinemaPro:
    """Movie theatre ticket booking and concessions platform."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CinemaProScenario(**config)
        self._process_expired_orders()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _gen_id(self) -> str:
        """Generate a unique identifier string."""
        n = self.config.next_entity_id
        self.config.next_entity_id = n + 1
        return str(n)

    def _parse_iso(self, ts: str) -> tuple:
        """Parse an ISO-8601 timestamp into a comparable tuple (year, month, day, hour, min, sec)."""
        if not ts:
            return (9999, 1, 1, 0, 0, 0)
        dt_part = ts
        if 'T' in dt_part:
            date_part, time_part = dt_part.split('T', 1)
            # Strip timezone suffix
            time_part = time_part.replace('Z', '')
            if '+' in time_part:
                time_part = time_part.split('+')[0]
            elif '-' in time_part[2:]:  # offset like -05:00, but not negative hours in time itself
                # Find the last '-' that indicates timezone offset
                # Time format is HH:MM:SS[.fffff], so look for '-' after position 5 (HH:MM)
                idx = time_part.find('-', 5)
                if idx != -1:
                    time_part = time_part[:idx]
        else:
            date_part = dt_part
            time_part = "00:00:00"
        parts = date_part.split('-')
        year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
        tparts = time_part.split(':')
        hour = int(tparts[0]) if len(tparts) > 0 else 0
        minute = int(tparts[1]) if len(tparts) > 1 else 0
        sec = int(float(tparts[2])) if len(tparts) > 2 else 0
        return (year, month, day, hour, minute, sec)

    def _ts_compare(self, a: str, b: str) -> int:
        """Compare two ISO timestamps. Returns -1 if a < b, 0 if equal, 1 if a > b."""
        if not a and not b:
            return 0
        if not a:
            return -1
        if not b:
            return 1
        ta = self._parse_iso(a)
        tb = self._parse_iso(b)
        if ta < tb:
            return -1
        if ta > tb:
            return 1
        return 0

    def _ts_add_minutes(self, ts: str, minutes: int) -> str:
        """Add minutes to an ISO timestamp. Returns ISO string."""
        from datetime import datetime, timedelta, timezone
        dt_str = ts.replace('Z', '+00:00')
        try:
            dt = datetime.fromisoformat(dt_str)
        except ValueError:
            if '+' not in dt_str and dt_str.count('-') <= 2:
                dt_str += '+00:00'
            dt = datetime.fromisoformat(dt_str)
        dt = dt + timedelta(minutes=minutes)
        return dt.strftime('%Y-%m-%dT%H:%M:%SZ')

    def _get_day_of_week(self, ts: str) -> str:
        """Return day of week name (e.g., 'Tuesday') for a given ISO timestamp."""
        from datetime import datetime, timezone
        dt_str = ts.replace('Z', '+00:00')
        try:
            dt = datetime.fromisoformat(dt_str)
        except ValueError:
            if '+' not in dt_str and dt_str.count('-') <= 2:
                dt_str += '+00:00'
            dt = datetime.fromisoformat(dt_str)
        return dt.strftime('%A')

    def _get_local_hour(self, showtime_id: str) -> int:
        """Get the local hour of a showtime."""
        st = self.config.showtimes.get(showtime_id)
        if not st:
            return 0
        local_ts = st.show_date_time_local
        return self._parse_iso(local_ts)[3]

    def _process_expired_orders(self):
        """Cancel any orders that have passed their expiry time and release held seats."""
        for oid, order in list(self.config.orders.items()):
            if order.status in ("Pending", "InProgress") and order.expires_at:
                if self._ts_compare(self.config.current_time, order.expires_at) >= 0:
                    order.status = "Cancelled"

    def _find_layout_seat(self, layout_id: str, row: int, column: int) -> Optional[Seat]:
        """Find a seat in a layout by row/column."""
        layout = self.config.seat_layouts.get(layout_id)
        if not layout:
            return None
        for s in layout.seats:
            if s.row == row and s.column == column:
                return s
        return None

    def _is_seat_available(self, showtime_id: str, row: int, column: int,
                           exclude_order_id: Optional[str] = None) -> bool:
        """Check if a seat is available (not already in a non-cancelled, non-expired order)."""
        # Process expired orders first to release their seats
        self._process_expired_orders()

        for li in self.config.order_line_items.values():
            if li.item_type != "TICKET":
                continue
            if li.showtime_id != showtime_id:
                continue
            if li.seat_row == row and li.seat_column == column:
                order = self.config.orders.get(li.order_id)
                if order and order.status not in ("Cancelled", "Refunded"):
                    if exclude_order_id and li.order_id == exclude_order_id:
                        continue
                    return False
        return True

    def _get_order_line_items(self, order_id: str) -> List[OrderLineItem]:
        """Get all line items for an order, sorted by line_number."""
        items = [li for li in self.config.order_line_items.values() if li.order_id == order_id]
        items.sort(key=lambda x: x.line_number)
        return items

    def _recalculate_order_totals(self, order_id: str):
        """Recalculate subtotal, tax, booking_fees, savings, total for an order."""
        order = self.config.orders.get(order_id)
        if not order:
            return

        items = self._get_order_line_items(order_id)
        subtotal = 0.0
        total_tax = 0.0
        total_booking_fees = 0.0
        total_savings = 0.0

        # Determine booking fee rules based on loyalty
        loyalty_tier = None
        if order.loyalty_card_number:
            for acc in self.config.loyalty_accounts.values():
                if acc.card_number == order.loyalty_card_number and acc.status == "Active":
                    loyalty_tier = acc.tier
                    break

        for li in items:
            if li.is_refunded:
                continue
            subtotal += li.total_price

            if li.item_type == "TICKET" and li.showtime_id and li.ticket_type_id and li.seat_tier:
                for tp in self.config.ticket_prices.values():
                    if (tp.showtime_id == li.showtime_id and
                            tp.ticket_type_id == li.ticket_type_id and
                            tp.area_category_code.upper() == li.seat_tier.upper() and
                            tp.active):
                        bf = tp.booking_fee_including_tax
                        if loyalty_tier == "PREMIER" or loyalty_tier == "A_LIST":
                            # Waived entirely
                            total_savings += bf
                        elif loyalty_tier == "INSIDER":
                            total_booking_fees += bf * 0.5
                            total_savings += bf * 0.5
                        else:
                            total_booking_fees += bf
                        break

        order.subtotal = round(subtotal, 2)
        order.booking_fees = round(total_booking_fees, 2)
        order.savings = round(total_savings, 2)
        order.total = round(subtotal + total_booking_fees - total_savings, 2)

        # Sum payments
        total_paid = 0.0
        for p in self.config.payments.values():
            if p.order_id == order_id and p.status in ("AUTHORIZED", "CAPTURED"):
                total_paid += p.amount
        order.paid = round(total_paid, 2)

    def _get_loyalty_account_by_card(self, card_number: str) -> Optional[LoyaltyAccount]:
        """Find a loyalty account by card number."""
        for acc in self.config.loyalty_accounts.values():
            if acc.card_number == card_number and acc.status == "Active":
                return acc
        return None

    def _get_available_points(self, account_id: str) -> int:
        """Calculate available (non-expired, non-committed) points for a loyalty account.
        Points are consumed FIFO: oldest earned points are spent first.
        Points earned from ticket purchases are not available until 24h after the showtime.
        Points expire 12 months after earned on a FIFO basis."""
        account = self.config.loyalty_accounts.get(account_id)
        if not account:
            return 0

        # Get all transactions for this account, sorted by creation time
        txs = [tx for tx in self.config.point_transactions.values()
               if tx.loyalty_account_id == account_id]
        txs.sort(key=lambda x: self._parse_iso(x.created_at))

        current_time = self.config.current_time

        # Track earned point chunks with their remaining amounts
        earned_chunks = []
        spent_total = 0

        for tx in txs:
            if tx.transaction_type == "EARNED":
                # Check if these points are from a ticket purchase (24h hold after showtime)
                hold_until = None
                if tx.showtime_id:
                    showtime = self.config.showtimes.get(tx.showtime_id)
                    if showtime:
                        end_time = showtime.feature_end_date_time_utc or showtime.show_date_time_utc
                        hold_until = self._ts_add_minutes(end_time, 24 * 60)

                # Check if still in the 24h hold period
                if hold_until and self._ts_compare(current_time, hold_until) < 0:
                    # These points are not yet available for redemption
                    earned_chunks.append({
                        "amount": tx.amount,
                        "remaining": 0,
                        "expiry_date": tx.expiry_date,
                    })
                    continue

                # Check if expired (12 months)
                if tx.expiry_date and self._ts_compare(current_time, tx.expiry_date) >= 0:
                    # Expired - don't add to available pool
                    continue

                earned_chunks.append({
                    "amount": tx.amount,
                    "remaining": tx.amount,
                    "expiry_date": tx.expiry_date,
                })

            elif tx.transaction_type == "SPENT":
                spent_total += abs(tx.amount)

        # Apply FIFO: deduct spent from oldest chunks first
        to_spend = spent_total
        for chunk in earned_chunks:
            if to_spend <= 0:
                break
            if chunk["remaining"] <= 0:
                continue
            deduct = min(chunk["remaining"], to_spend)
            chunk["remaining"] -= deduct
            to_spend -= deduct

        # Sum remaining available points
        available = sum(c["remaining"] for c in earned_chunks)
        return available

    def _deduct_points(self, account_id: str, points: int, reference_id: str):
        """Deduct points from a loyalty account. Records a SPENT transaction."""
        account = self.config.loyalty_accounts.get(account_id)
        if not account:
            return

        new_balance = max(account.points_balance - points, 0)
        tx = PointTransaction(
            id=self._gen_id(),
            loyalty_account_id=account_id,
            amount=-points,
            balance_after=new_balance,
            transaction_type="SPENT",
            earned_date_utc=self.config.current_time,
            expiry_date="",
            reference_id=reference_id,
            created_at=self.config.current_time,
        )
        self.config.point_transactions[tx.id] = tx
        account.points_balance = new_balance

    def _earn_points(self, account_id: str, points: int, showtime_id: Optional[str],
                     reference_id: str):
        """Earn points for a loyalty account. Records an EARNED transaction."""
        account = self.config.loyalty_accounts.get(account_id)
        if not account:
            return

        new_balance = account.points_balance + points
        earned_date = self.config.current_time
        # 12 months expiry (approximate as 365 days)
        expiry_date = self._ts_add_minutes(earned_date, 365 * 24 * 60)

        tx = PointTransaction(
            id=self._gen_id(),
            loyalty_account_id=account_id,
            amount=points,
            balance_after=new_balance,
            transaction_type="EARNED",
            earned_date_utc=earned_date,
            showtime_id=showtime_id,
            expiry_date=expiry_date,
            reference_id=reference_id,
            created_at=self.config.current_time,
        )
        self.config.point_transactions[tx.id] = tx
        account.points_balance = new_balance
        account.points_earned_lifetime += points

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def search_movies(self, name: Optional[str] = None, view: str = "now_playing",
                      genre: Optional[str] = None, mpaa_rating: Optional[str] = None,
                      include_attributes: Optional[List[str]] = None,
                      exclude_attributes: Optional[List[str]] = None,
                      start_date: Optional[str] = None, end_date: Optional[str] = None,
                      page: int = 1, per_page: int = 20) -> dict:
        """Searches movies by criteria.

        Args:
            name: Movie title to search.
            view: View filter: now_playing, coming_soon, advance, all.
            genre: Genre filter.
            mpaa_rating: MPAA rating filter.
            include_attributes: Include movies with these attributes.
            exclude_attributes: Exclude movies with these attributes.
            start_date: Start date for release date range (ISO date).
            end_date: End date for release date range (ISO date).
            page: Page number (1-indexed).
            per_page: Results per page (max 100).

        Returns:
            Dict with movies list and pagination info.
        """
        results = []
        for m in self.config.movies.values():
            if not m.active:
                continue

            if view == "now_playing" and not m.is_now_playing:
                continue
            if view == "coming_soon" and not m.is_coming_soon:
                continue
            if view == "advance" and not (m.is_now_playing or m.is_coming_soon):
                continue

            if name and name.lower() not in m.name.lower() and name.lower() not in m.sortable_name.lower():
                continue
            if genre and genre.upper() != m.genre.upper():
                continue
            if mpaa_rating and mpaa_rating.upper() != m.mpaa_rating.upper():
                continue
            if start_date and m.release_date_utc[:10] < start_date:
                continue
            if end_date and m.release_date_utc[:10] > end_date:
                continue

            results.append(m)

        total = len(results)
        start_idx = (page - 1) * per_page
        end_idx = start_idx + per_page
        page_results = results[start_idx:end_idx]

        return {
            "movies": [m.model_dump() for m in page_results],
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": (total + per_page - 1) // per_page if per_page > 0 else 0,
        }

    @tool
    def search_theatres(self, latitude: Optional[float] = None, longitude: Optional[float] = None,
                        radius: int = 50, state: Optional[str] = None, city: Optional[str] = None,
                        name: Optional[str] = None, include_attributes: Optional[List[str]] = None,
                        page: int = 1, per_page: int = 20) -> dict:
        """Searches theatres by location or criteria.

        Args:
            latitude: Latitude of search center.
            longitude: Longitude of search center.
            radius: Search radius in miles (max 100).
            state: State/province filter.
            city: City filter.
            name: Theatre name search.
            include_attributes: Include theatres with these amenities.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Dict with theatres list and pagination info.
        """
        results = []
        for t in self.config.theatres.values():
            if t.is_closed:
                continue
            if state and t.state.upper() != state.upper():
                continue
            if city and city.lower() not in t.city.lower():
                continue
            if name and name.lower() not in t.name.lower():
                continue
            if include_attributes:
                attrs_set = set(a.upper() for a in t.amenities)
                if not all(a.upper() in attrs_set for a in include_attributes):
                    continue
            results.append(t)

        total = len(results)
        start_idx = (page - 1) * per_page
        end_idx = start_idx + per_page
        page_results = results[start_idx:end_idx]

        return {
            "theatres": [t.model_dump() for t in page_results],
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": (total + per_page - 1) // per_page if per_page > 0 else 0,
        }

    @tool
    def get_movie_details(self, movie_id: str) -> dict:
        """Retrieves full movie metadata.

        Args:
            movie_id: Movie identifier.

        Returns:
            Dict with movie details.
        """
        movie = self.config.movies.get(movie_id)
        if not movie:
            return {"error": "Movie not found"}
        return movie.model_dump()

    @tool
    def get_showtimes(self, movie_id: Optional[str] = None, theatre_id: Optional[str] = None,
                      latitude: Optional[float] = None, longitude: Optional[float] = None,
                      date: Optional[str] = None, radius: int = 50,
                      include_attributes: Optional[List[str]] = None,
                      exclude_attributes: Optional[List[str]] = None) -> dict:
        """Retrieves showtimes for a movie+theatre or movie+location combination.

        Args:
            movie_id: Movie identifier.
            theatre_id: Theatre identifier.
            latitude: Latitude for location-based search.
            longitude: Longitude for location-based search.
            date: Date for showtimes (ISO date).
            radius: Search radius in miles.
            include_attributes: Include showtimes with these attributes.
            exclude_attributes: Exclude showtimes with these attributes.

        Returns:
            Dict with showtimes list.
        """
        results = []
        for st in self.config.showtimes.values():
            if st.status == "CANCELLED":
                continue
            if movie_id and st.movie_id != movie_id:
                continue
            if theatre_id and st.theatre_id != theatre_id:
                continue
            if date and st.show_date_time_utc[:10] != date:
                continue

            if latitude is not None and longitude is not None:
                theatre = self.config.theatres.get(st.theatre_id)
                if theatre:
                    lat_diff = abs(theatre.latitude - latitude)
                    lng_diff = abs(theatre.longitude - longitude)
                    dist = (lat_diff ** 2 + lng_diff ** 2) ** 0.5 * 69
                    if dist > radius:
                        continue

            if include_attributes:
                st_attrs = set(a.upper() for a in st.attributes)
                if not all(a.upper() in st_attrs for a in include_attributes):
                    continue
            if exclude_attributes:
                st_attrs = set(a.upper() for a in st.attributes)
                if any(a.upper() in st_attrs for a in exclude_attributes):
                    continue

            results.append(st)

        return {"showtimes": [st.model_dump() for st in results]}

    @tool
    def get_seat_layout(self, showtime_id: str, loyalty_card_number: Optional[str] = None) -> dict:
        """Retrieves the full seat layout grid for a showtime.

        Args:
            showtime_id: Showtime identifier.
            loyalty_card_number: Loyalty card number (enables Premier tier visibility).

        Returns:
            Dict with seat layout and availability info.
        """
        showtime = self.config.showtimes.get(showtime_id)
        if not showtime:
            return {"error": "Showtime not found"}

        layout = self.config.seat_layouts.get(showtime.seat_layout_id)
        if not layout:
            return {"error": "Seat layout not found"}

        show_premier = False
        if loyalty_card_number:
            account = self._get_loyalty_account_by_card(loyalty_card_number)
            if account:
                show_premier = True

        seats_data = []
        for seat in layout.seats:
            s = seat.model_dump()
            s["available"] = self._is_seat_available(showtime_id, seat.row, seat.column)
            if seat.seat_tier == "Premier" and not show_premier:
                s["visible"] = False
            else:
                s["visible"] = True
            seats_data.append(s)

        return {
            "layout_id": layout.id,
            "screen_id": layout.screen_id,
            "rows": layout.rows,
            "columns": layout.columns,
            "seats": seats_data,
            "showtime_id": showtime_id,
        }

    @tool
    def get_ticket_prices(self, showtime_id: str, loyalty_card_number: Optional[str] = None) -> dict:
        """Retrieves available ticket prices for a showtime.

        Args:
            showtime_id: Showtime identifier.
            loyalty_card_number: Loyalty card number (reveals member-restricted prices).

        Returns:
            Dict with ticket prices organized by type and area category.
        """
        showtime = self.config.showtimes.get(showtime_id)
        if not showtime:
            return {"error": "Showtime not found"}

        is_member = False
        if loyalty_card_number:
            account = self._get_loyalty_account_by_card(loyalty_card_number)
            if account:
                is_member = True

        prices = []
        for tp in self.config.ticket_prices.values():
            if tp.showtime_id != showtime_id or not tp.active:
                continue
            if "Member" in tp.restrictions and not is_member:
                continue
            if "MemberReward" in tp.restrictions and not is_member:
                continue
            prices.append(tp.model_dump())

        is_tuesday = self._get_day_of_week(showtime.show_date_time_local) == "Tuesday"

        return {
            "showtime_id": showtime_id,
            "prices": prices,
            "is_tuesday": is_tuesday,
            "tuesday_flat_rate": 5.00 if is_tuesday else None,
        }

    @tool
    def create_order(self, theatre_id: str, customer_email: str = "",
                     customer_phone: str = "", loyalty_card_number: Optional[str] = None) -> dict:
        """Creates a new empty order for a theatre.

        Args:
            theatre_id: Theatre identifier.
            customer_email: Customer contact email.
            customer_phone: Customer contact phone in E.164 format.
            loyalty_card_number: Associated loyalty card number.

        Returns:
            Dict with the created Order.
        """
        self._process_expired_orders()

        theatre = self.config.theatres.get(theatre_id)
        if not theatre:
            return {"error": "Theatre not found"}

        oid = self._gen_id()
        expires_at = self._ts_add_minutes(self.config.current_time, 10)

        order = Order(
            id=oid,
            status="Pending",
            theatre_id=theatre_id,
            customer_email=customer_email,
            customer_phone=customer_phone,
            expires_at=expires_at,
            created_date_utc=self.config.current_time,
            loyalty_card_number=loyalty_card_number,
        )
        self.config.orders[oid] = order
        return order.model_dump()

    @tool
    def add_tickets_to_order(self, order_id: str, tickets: List[dict]) -> dict:
        """Adds ticket line items to an order.

        Args:
            order_id: Order identifier.
            tickets: List of ticket dicts with showtime_id, seat_row, seat_column,
                     ticket_type_id, apply_reward_id (optional).

        Returns:
            Dict with the updated Order.
        """
        self._process_expired_orders()

        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "Order not found"}
        if order.status not in ("Pending", "InProgress"):
            return {"error": "Order is not in an editable state"}
        if order.expires_at and self._ts_compare(self.config.current_time, order.expires_at) > 0:
            return {"error": "Order has expired"}

        existing_items = self._get_order_line_items(order_id)

        # Validate theatre consistency
        for li in existing_items:
            if li.item_type == "TICKET" and li.showtime_id:
                st = self.config.showtimes.get(li.showtime_id)
                if st and st.theatre_id != order.theatre_id:
                    return {"error": "All items must be for the same theatre"}

        # Check total ticket limit (max 15 across all showtimes)
        existing_tickets = [li for li in existing_items if li.item_type == "TICKET" and not li.is_refunded]
        existing_ticket_count = sum(li.quantity for li in existing_tickets)
        if existing_ticket_count + len(tickets) > 15:
            return {"error": "A single order cannot contain more than 15 tickets total"}

        # Group by showtime for per-showtime limit
        tickets_by_showtime = {}
        for t in tickets:
            st_id = t.get("showtime_id")
            tickets_by_showtime[st_id] = tickets_by_showtime.get(st_id, 0) + 1
        for st_id, count in tickets_by_showtime.items():
            existing_for_st = sum(li.quantity for li in existing_tickets if li.showtime_id == st_id)
            if existing_for_st + count > 10:
                return {"error": f"Maximum 10 tickets per showtime (showtime {st_id})"}

        new_line_number = max([li.line_number for li in existing_items], default=0) + 1
        created_items = []

        for ticket_data in tickets:
            showtime_id = ticket_data["showtime_id"]
            seat_row = ticket_data["seat_row"]
            seat_column = ticket_data["seat_column"]
            ticket_type_id = ticket_data["ticket_type_id"]
            apply_reward_id = ticket_data.get("apply_reward_id")

            showtime = self.config.showtimes.get(showtime_id)
            if not showtime:
                return {"error": f"Showtime {showtime_id} not found"}
            if showtime.status == "CANCELLED":
                return {"error": f"Showtime {showtime_id} is cancelled"}

            # Check sell_until
            if showtime.sell_until_date_time_utc:
                if self._ts_compare(self.config.current_time, showtime.sell_until_date_time_utc) > 0:
                    return {"error": f"Cannot add tickets: past sell_until for showtime {showtime_id}"}

            # Theatre consistency
            if showtime.theatre_id != order.theatre_id:
                return {"error": "All items in an order must be for the same theatre"}

            # Validate seat
            seat = self._find_layout_seat(showtime.seat_layout_id, seat_row, seat_column)
            if not seat:
                return {"error": f"Seat ({seat_row}, {seat_column}) not found in layout"}

            if seat.type not in ("CanReserve", "Wheelchair", "Companion", "LoveSeatLeft", "LoveSeatRight"):
                return {"error": f"Seat ({seat_row}, {seat_column}) is not reservable (type: {seat.type})"}

            if not self._is_seat_available(showtime_id, seat_row, seat_column, order_id):
                return {"error": f"Seat ({seat_row}, {seat_column}) is already reserved"}

            # Value tier requires loyalty
            if seat.seat_tier == "Value" and not order.loyalty_card_number:
                return {"error": "Value-tier seats require a loyalty account"}

            # MPAA: children under 6 not allowed at R-rated movies after 6pm local
            movie = self.config.movies.get(showtime.movie_id) if showtime.movie_id else None
            if movie and movie.mpaa_rating == "R":
                local_hour = self._get_local_hour(showtime_id)
                if local_hour >= 18:
                    ticket_type = self.config.ticket_types.get(ticket_type_id)
                    if ticket_type and ticket_type.max_age is not None and ticket_type.max_age < 6:
                        return {"error": "Children under 6 are not allowed at R-rated movies after 6pm"}

            # Companion seat validation: linked wheelchair must also be selected
            if seat.type == "Companion" and seat.wheelchair_linked_seat_id:
                linked_found = False
                # Check in current batch
                for t in tickets:
                    if t.get("showtime_id") == showtime_id:
                        es = self._find_layout_seat(showtime.seat_layout_id, t["seat_row"], t["seat_column"])
                        if es and es.seat_name == seat.wheelchair_linked_seat_id:
                            linked_found = True
                            break
                # Check in existing line items
                if not linked_found:
                    for li in existing_items:
                        if li.item_type == "TICKET" and li.showtime_id == showtime_id:
                            if li.seat_name == seat.wheelchair_linked_seat_id:
                                linked_found = True
                                break
                if not linked_found:
                    return {"error": f"Companion seat requires linked wheelchair seat ({seat.wheelchair_linked_seat_id}) in the same order"}

            # LoveSeat integrity: both sides must be selected together
            if seat.type in ("LoveSeatLeft", "LoveSeatRight") and seat.sofa_group_id:
                paired = None
                for s in (self.config.seat_layouts.get(showtime.seat_layout_id).seats or []):
                    if s.sofa_group_id == seat.sofa_group_id and (s.row != seat.row or s.column != seat.column):
                        paired = s
                        break
                if paired:
                    paired_found = False
                    for t in tickets:
                        if t.get("showtime_id") == showtime_id and t["seat_row"] == paired.row and t["seat_column"] == paired.column:
                            paired_found = True
                            break
                    if not paired_found:
                        for li in existing_items:
                            if li.item_type == "TICKET" and li.showtime_id == showtime_id and li.seat_row == paired.row and li.seat_column == paired.column:
                                paired_found = True
                                break
                    if not paired_found:
                        return {"error": f"LoveSeat requires its paired seat to be selected together"}

            # Determine price
            is_tuesday = self._get_day_of_week(showtime.show_date_time_local) == "Tuesday"
            unit_price = 0.0
            premium_surcharge = 0.0

            if is_tuesday:
                unit_price = 5.00
            else:
                found_price = None
                for tp in self.config.ticket_prices.values():
                    if (tp.showtime_id == showtime_id and
                            tp.ticket_type_id == ticket_type_id and
                            tp.area_category_code.upper() == seat.seat_tier.upper() and
                            tp.active):
                        if "Member" in tp.restrictions and not order.loyalty_card_number:
                            continue
                        if "MemberReward" in tp.restrictions:
                            if not order.loyalty_card_number:
                                continue
                            if apply_reward_id:
                                reward = self.config.rewards.get(apply_reward_id)
                                if not reward or reward.id != tp.reward_id:
                                    continue
                        found_price = tp
                        break

                if not found_price:
                    return {"error": f"No price found for ticket type {ticket_type_id} in area {seat.seat_tier}"}

                unit_price = found_price.price_including_tax

            # Premium format surcharge (only if not Tuesday flat rate)
            if not is_tuesday:
                premium_formats = {"IMAX", "DOLBY_CINEMA", "REAL_D_3D", "D_BOX"}
                for attr in showtime.attributes:
                    if attr.upper() in premium_formats:
                        premium_surcharge += unit_price * 0.20

            total_price = unit_price + premium_surcharge

            li_id = self._gen_id()
            line_item = OrderLineItem(
                id=li_id,
                order_id=order_id,
                line_number=new_line_number,
                item_type="TICKET",
                quantity=1,
                unit_price=round(total_price, 2),
                total_price=round(total_price, 2),
                ticket_type_id=ticket_type_id,
                showtime_id=showtime_id,
                seat_row=seat_row,
                seat_column=seat_column,
                seat_name=seat.seat_name,
                seat_tier=seat.seat_tier,
                premium_surcharge=round(premium_surcharge, 2),
            )
            self.config.order_line_items[li_id] = line_item
            created_items.append(line_item)
            new_line_number += 1

        order.status = "InProgress"
        self._recalculate_order_totals(order_id)

        # Apply any rewards specified
        for ticket_data, li in zip(tickets, created_items):
            rid = ticket_data.get("apply_reward_id")
            if rid:
                result = self.apply_loyalty_reward_to_order(
                    order_id=order_id, reward_id=rid, line_numbers=[li.line_number]
                )
                if isinstance(result, dict) and "error" in result:
                    return result

        return self.config.orders[order_id].model_dump()

    @tool
    def add_concessions_to_order(self, order_id: str, concessions: List[dict]) -> dict:
        """Adds concession line items to an order.

        Args:
            order_id: Order identifier.
            concessions: List of concession dicts with product_id, quantity,
                         modifier_choices (optional), delivery_method, delivery_time_id (optional).

        Returns:
            Dict with the updated Order.
        """
        self._process_expired_orders()

        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "Order not found"}
        if order.status not in ("Pending", "InProgress"):
            return {"error": "Order is not in an editable state"}
        if order.expires_at and self._ts_compare(self.config.current_time, order.expires_at) > 0:
            return {"error": "Order has expired"}

        existing_items = self._get_order_line_items(order_id)
        new_line_number = max([li.line_number for li in existing_items], default=0) + 1

        for concession_data in concessions:
            product_id = concession_data["product_id"]
            quantity = concession_data.get("quantity", 1)
            modifier_choices = concession_data.get("modifier_choices", [])
            delivery_method = concession_data.get("delivery_method", "EXPRESS_PICKUP")
            delivery_time_id = concession_data.get("delivery_time_id")

            product = self.config.concession_products.get(product_id)
            if not product:
                return {"error": f"Concession product {product_id} not found"}
            if not product.active:
                return {"error": f"Concession product {product_id} is not active"}
            if product.disabled_thru_date:
                if self._ts_compare(self.config.current_time, product.disabled_thru_date) < 0:
                    return {"error": f"Concession product {product_id} is temporarily disabled"}

            if product.theatre_id != order.theatre_id:
                return {"error": "All items in an order must be for the same theatre"}

            # Quantity limit: max 50 per product
            existing_qty = sum(
                li.quantity for li in existing_items
                if li.item_type == "CONCESSION" and li.concession_product_id == product_id and not li.is_refunded
            )
            if existing_qty + quantity > 50:
                return {"error": f"Cannot order more than 50 of product {product_id} in one order"}

            # Validate modifier groups — required groups must have exactly max_selections choices
            for mg_id in product.modifier_group_ids:
                mg = self.config.modifier_groups.get(mg_id)
                if not mg:
                    continue
                if mg.is_required:
                    selected = [c for c in modifier_choices if c in mg.options]
                    if len(selected) != mg.max_selections:
                        return {"error": f"Modifier group '{mg.name}' requires exactly {mg.max_selections} selection(s), got {len(selected)}"}

            # Validate delivery method
            if delivery_method == "DELIVERY_TO_SEAT":
                if not delivery_time_id:
                    return {"error": "Delivery-to-seat requires a delivery time slot"}
                dt_slot = self.config.concession_delivery_times.get(delivery_time_id)
                if not dt_slot:
                    return {"error": f"Delivery time slot {delivery_time_id} not found"}
                if dt_slot.available_slots <= 0:
                    return {"error": "Delivery time slot has no available capacity"}

            # Calculate unit price
            unit_price = product.price
            for mc in modifier_choices:
                opt = self.config.modifier_options.get(mc)
                if opt:
                    unit_price += opt.price_adjustment

            total_price = unit_price * quantity

            li_id = self._gen_id()
            line_item = OrderLineItem(
                id=li_id,
                order_id=order_id,
                line_number=new_line_number,
                item_type="CONCESSION",
                quantity=quantity,
                unit_price=round(unit_price, 2),
                total_price=round(total_price, 2),
                concession_product_id=product_id,
                modifier_choices=modifier_choices,
                delivery_method=delivery_method,
                delivery_time_id=delivery_time_id,
            )
            self.config.order_line_items[li_id] = line_item
            new_line_number += 1

        order.status = "InProgress"
        self._recalculate_order_totals(order_id)
        return self.config.orders[order_id].model_dump()

    @tool
    def remove_line_item_from_order(self, order_id: str, line_number: int) -> dict:
        """Removes a line item from an in-progress order.

        Args:
            order_id: Order identifier.
            line_number: Line number of the item to remove.

        Returns:
            Dict with the updated Order.
        """
        self._process_expired_orders()

        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "Order not found"}
        if order.status not in ("Pending", "InProgress"):
            return {"error": "Order is not in an editable state"}

        li_to_remove = None
        for li in self.config.order_line_items.values():
            if li.order_id == order_id and li.line_number == line_number:
                li_to_remove = li
                break

        if not li_to_remove:
            return {"error": f"Line item {line_number} not found in order"}

        del self.config.order_line_items[li_to_remove.id]

        # Renumber
        remaining = self._get_order_line_items(order_id)
        for idx, li in enumerate(remaining):
            li.line_number = idx + 1

        self._recalculate_order_totals(order_id)
        return self.config.orders[order_id].model_dump()

    @tool
    def get_order(self, order_id: str) -> dict:
        """Retrieves full order details including all line items and payments.

        Args:
            order_id: Order identifier.

        Returns:
            Dict with order details.
        """
        self._process_expired_orders()

        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "Order not found"}

        items = self._get_order_line_items(order_id)
        payments = [p for p in self.config.payments.values() if p.order_id == order_id]
        payments.sort(key=lambda x: x.line_number)

        result = order.model_dump()
        result["line_items"] = [li.model_dump() for li in items]
        result["payments"] = [p.model_dump() for p in payments]
        return result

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
            date_from: Start date for order creation range (ISO date).
            date_to: End date for order creation range (ISO date).
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Dict with orders list and pagination info.
        """
        self._process_expired_orders()

        results = []
        for order in self.config.orders.values():
            if status and order.status != status:
                continue
            if customer_email and customer_email.lower() not in order.customer_email.lower():
                continue
            if theatre_id and order.theatre_id != theatre_id:
                continue
            if showtime_id:
                items = self._get_order_line_items(order.id)
                if not any(li.showtime_id == showtime_id for li in items):
                    continue
            if date_from and order.created_date_utc[:10] < date_from:
                continue
            if date_to and order.created_date_utc[:10] > date_to:
                continue
            results.append(order)

        total = len(results)
        start_idx = (page - 1) * per_page
        end_idx = start_idx + per_page
        page_results = results[start_idx:end_idx]

        return {
            "orders": [o.model_dump() for o in page_results],
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": (total + per_page - 1) // per_page if per_page > 0 else 0,
        }

    @tool
    def add_payment_to_order(self, order_id: str, payment: dict) -> dict:
        """Adds a payment tender to an order.

        Args:
            order_id: Order identifier.
            payment: Payment details dict with type and type-specific fields.

        Returns:
            Dict with the updated Order.
        """
        self._process_expired_orders()

        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "Order not found"}
        if order.status not in ("Pending", "InProgress"):
            return {"error": "Order is not in an editable state"}

        ptype = payment.get("type")
        amount = payment.get("amount", 0)

        if ptype == "CREDIT_CARD":
            card_number = payment.get("card_number", "")
            if card_number:
                digits = [int(d) for d in card_number if d.isdigit()]
                if len(digits) > 0:
                    total = 0
                    for i, d in enumerate(reversed(digits)):
                        if i % 2 == 0:
                            total += d
                        else:
                            doubled = d * 2
                            total += doubled if doubled < 10 else doubled - 9
                    if total % 10 != 0:
                        return {"error": "Invalid credit card number (Luhn check failed)"}

            expiry = payment.get("expiry", "")
            if expiry and ('/' not in expiry or len(expiry) < 5):
                return {"error": "Invalid expiry format (use MM/YY)"}

            cvv = payment.get("cvv", "")
            if cvv and (len(cvv) < 3 or len(cvv) > 4):
                return {"error": "Invalid CVV"}

        elif ptype == "LOYALTY_POINTS":
            if not order.loyalty_card_number:
                return {"error": "No loyalty card associated with this order"}
            account = self._get_loyalty_account_by_card(order.loyalty_card_number)
            if not account:
                return {"error": "Loyalty account not found"}
            if not account.is_redeem_enabled:
                return {"error": "Loyalty account is not enabled for redemption"}

            # Check available points (after reward deductions)
            available_points = self._get_available_points(account.id)
            # Assume amount is in dollars, convert to points at 1:1
            points_needed = int(round(amount))
            if points_needed <= 0:
                return {"error": "Payment amount must be positive"}
            if available_points < points_needed:
                return {"error": f"Insufficient points. Available: {available_points}, needed: {points_needed}"}

            payment["loyalty_points_used"] = points_needed

            # Deduct points immediately upon payment
            self._deduct_points(
                account_id=account.id,
                points=points_needed,
                reference_id=order_id,
            )

        elif ptype == "GIFT_CARD":
            if not payment.get("gift_card_number"):
                return {"error": "Gift card number is required"}

        # Create the payment record
        existing_payments = [p for p in self.config.payments.values() if p.order_id == order_id]
        line_number = max([p.line_number for p in existing_payments], default=0) + 1

        pid = self._gen_id()
        pay = Payment(
            id=pid,
            order_id=order_id,
            line_number=line_number,
            type=ptype,
            amount=amount,
            card_type=payment.get("card_type"),
            last_four=payment.get("last_four"),
            token=payment.get("token"),
            gift_card_number=payment.get("gift_card_number"),
            loyalty_points_used=payment.get("loyalty_points_used"),
            status="AUTHORIZED",
            created_at=self.config.current_time,
        )
        self.config.payments[pid] = pay
        self._recalculate_order_totals(order_id)
        return self.config.orders[order_id].model_dump()

    @tool
    def submit_order(self, order_id: str, send_confirmation_email: bool = True) -> dict:
        """Submits/finalizes the order, charging payments and transitioning status.

        Args:
            order_id: Order identifier.
            send_confirmation_email: Whether to send confirmation email.

        Returns:
            Dict with submitted Order including confirmation URL.
        """
        self._process_expired_orders()

        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "Order not found"}
        if order.status not in ("Pending", "InProgress"):
            return {"error": "Order is not submittable"}

        # Verify total matches payments
        total_paid = sum(
            p.amount for p in self.config.payments.values()
            if p.order_id == order_id and p.status in ("AUTHORIZED", "CAPTURED")
        )
        if abs(total_paid - order.total) > 0.01:
            return {"error": f"Payment total ({total_paid}) does not match order total ({order.total})"}

        order.status = "Submitted"
        order.submitted_date_utc = self.config.current_time
        order.confirmation_url = f"https://cinema.example.com/orders/{order_id}/confirm"

        # Mark payments as captured
        for p in self.config.payments.values():
            if p.order_id == order_id and p.status == "AUTHORIZED":
                p.status = "CAPTURED"

        # Earn loyalty points for ticket purchases (if loyalty card attached)
        if order.loyalty_card_number:
            account = self._get_loyalty_account_by_card(order.loyalty_card_number)
            if account and account.is_earn_enabled:
                items = self._get_order_line_items(order_id)
                for li in items:
                    if li.item_type == "TICKET" and not li.is_refunded:
                        points = int(li.total_price)
                        if points > 0:
                            self._earn_points(
                                account_id=account.id,
                                points=points,
                                showtime_id=li.showtime_id,
                                reference_id=order_id,
                            )

        return self.config.orders[order_id].model_dump()

    @tool
    def refresh_order_expiry(self, order_id: str) -> dict:
        """Extends the expiry of an in-progress order.

        Args:
            order_id: Order identifier.

        Returns:
            Dict with updated Order.
        """
        self._process_expired_orders()

        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "Order not found"}
        if order.status not in ("Pending", "InProgress"):
            return {"error": "Order is not active"}

        order.expires_at = self._ts_add_minutes(self.config.current_time, 10)
        return order.model_dump()

    @tool
    def cancel_order(self, order_id: str) -> dict:
        """Cancels an in-progress order, releasing held seats.

        Args:
            order_id: Order identifier.

        Returns:
            Dict with updated Order.
        """
        self._process_expired_orders()

        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "Order not found"}
        if order.status not in ("Pending", "InProgress"):
            return {"error": "Order cannot be cancelled in its current state"}

        order.status = "Cancelled"
        return order.model_dump()

    @tool
    def refund_order(self, order_id: str, line_numbers: Optional[List[int]] = None,
                     reason: str = "", self_service: bool = True) -> dict:
        """Refunds all or part of a submitted/fulfilled order.

        Args:
            order_id: Order identifier.
            line_numbers: List of line numbers to refund (omit for full refund).
            reason: Refund reason.
            self_service: Whether this is a self-service refund.

        Returns:
            Dict with refund summary.
        """
        self._process_expired_orders()

        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "Order not found"}
        if order.status not in ("Submitted", "Fulfilled"):
            return {"error": "Order must be Submitted or Fulfilled to refund"}

        items = self._get_order_line_items(order_id)

        if line_numbers:
            items_to_refund = [li for li in items if li.line_number in line_numbers and not li.is_refunded]
        else:
            items_to_refund = [li for li in items if not li.is_refunded]

        if not items_to_refund:
            return {"error": "No eligible items to refund"}

        total_refund = 0.0
        refunded_items = []

        for li in items_to_refund:
            # Check refund eligibility
            if li.item_type == "TICKET":
                showtime = self.config.showtimes.get(li.showtime_id)
                if showtime:
                    feature_start = showtime.feature_start_date_time_utc or showtime.show_date_time_utc
                    if self._ts_compare(self.config.current_time, feature_start) >= 0:
                        return {"error": f"Cannot refund ticket line {li.line_number}: past showtime start"}

            elif li.item_type == "CONCESSION":
                # Concessions can only be refunded if not yet picked up or delivered
                if li.delivery_method == "EXPRESS_PICKUP":
                    if li.picked_up:
                        return {"error": f"Cannot refund concession line {li.line_number}: already picked up"}
                elif li.delivery_method == "DELIVERY_TO_SEAT":
                    if li.delivery_time_id:
                        dt_slot = self.config.concession_delivery_times.get(li.delivery_time_id)
                        if dt_slot and self._ts_compare(self.config.current_time, dt_slot.delivery_date_time_utc) >= 0:
                            return {"error": f"Cannot refund concession line {li.line_number}: delivery time has passed"}
                    # Also consider delivered if order is Fulfilled
                    if order.status == "Fulfilled":
                        return {"error": f"Cannot refund concession line {li.line_number}: already delivered/fulfilled"}

            # Process refund
            refund_amount = li.total_price
            li.is_refunded = True
            li.refunded_amount = refund_amount
            total_refund += refund_amount
            refunded_items.append({
                "line_number": li.line_number,
                "item_type": li.item_type,
                "refund_amount": refund_amount,
            })

        self._recalculate_order_totals(order_id)

        if total_refund > 0:
            pid = self._gen_id()
            refund_payment = Payment(
                id=pid,
                order_id=order_id,
                line_number=len([p for p in self.config.payments.values() if p.order_id == order_id]) + 1,
                type="REFUND",
                amount=total_refund,
                status="REFUNDED",
                created_at=self.config.current_time,
            )
            self.config.payments[pid] = refund_payment

        return {
            "order_id": order_id,
            "total_refunded": round(total_refund, 2),
            "items_refunded": refunded_items,
            "reason": reason,
        }

    @tool
    def check_refund_eligibility(self, order_id: str) -> dict:
        """Checks whether order items can be refunded.

        Args:
            order_id: Order identifier.

        Returns:
            Dict with per-line-item eligibility.
        """
        self._process_expired_orders()

        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "Order not found"}

        items = self._get_order_line_items(order_id)
        eligibility = []

        for li in items:
            if li.is_refunded:
                eligibility.append({
                    "line_number": li.line_number,
                    "eligible": False,
                    "reason": "Already refunded",
                })
                continue

            if li.item_type == "TICKET":
                showtime = self.config.showtimes.get(li.showtime_id)
                if showtime:
                    feature_start = showtime.feature_start_date_time_utc or showtime.show_date_time_utc
                    if self._ts_compare(self.config.current_time, feature_start) >= 0:
                        eligibility.append({
                            "line_number": li.line_number,
                            "eligible": False,
                            "reason": "Past showtime start",
                        })
                        continue
                eligibility.append({"line_number": li.line_number, "eligible": True, "reason": ""})

            elif li.item_type == "CONCESSION":
                if li.delivery_method == "EXPRESS_PICKUP" and li.picked_up:
                    eligibility.append({
                        "line_number": li.line_number,
                        "eligible": False,
                        "reason": "Already picked up",
                    })
                    continue
                elif li.delivery_method == "DELIVERY_TO_SEAT":
                    if li.delivery_time_id:
                        dt_slot = self.config.concession_delivery_times.get(li.delivery_time_id)
                        if dt_slot and self._ts_compare(self.config.current_time, dt_slot.delivery_date_time_utc) >= 0:
                            eligibility.append({
                                "line_number": li.line_number,
                                "eligible": False,
                                "reason": "Delivery time has passed",
                            })
                            continue
                eligibility.append({"line_number": li.line_number, "eligible": True, "reason": ""})

        return {"order_id": order_id, "order_status": order.status, "items": eligibility}

    @tool
    def get_concessions_for_theatre(self, theatre_id: str, category: Optional[str] = None,
                                    group: Optional[str] = None) -> dict:
        """Lists available concession products for a theatre.

        Args:
            theatre_id: Theatre identifier.
            category: Category filter (POPCORN, DRINKS, etc.).
            group: Sub-group filter (e.g., LARGE_DRINKS).

        Returns:
            Dict with list of concession products.
        """
        products = []
        for p in self.config.concession_products.values():
            if p.theatre_id != theatre_id or not p.active:
                continue
            if p.disabled_thru_date and self._ts_compare(self.config.current_time, p.disabled_thru_date) < 0:
                continue
            if category and p.category.upper() != category.upper():
                continue
            if group and p.group.upper() != group.upper():
                continue
            products.append(p.model_dump())
        return {"products": products}

    @tool
    def get_concession_delivery_times(self, showtime_id: str) -> dict:
        """Retrieves available delivery-to-seat time slots for a showtime.

        Args:
            showtime_id: Showtime identifier.

        Returns:
            Dict with list of delivery time slots.
        """
        slots = []
        for dt in self.config.concession_delivery_times.values():
            if dt.showtime_id == showtime_id:
                slots.append(dt.model_dump())
        return {"delivery_times": slots}

    @tool
    def get_loyalty_account(self, card_number: Optional[str] = None, email: Optional[str] = None) -> dict:
        """Looks up a loyalty account by card number or email.

        Args:
            card_number: Loyalty card number (mutually exclusive with email).
            email: Account email (mutually exclusive with card_number).

        Returns:
            Dict with loyalty account details.
        """
        account = None
        if card_number:
            account = self._get_loyalty_account_by_card(card_number)
        elif email:
            for acc in self.config.loyalty_accounts.values():
                if acc.email.lower() == email.lower() and acc.status == "Active":
                    account = acc
                    break
        else:
            return {"error": "Provide either card_number or email"}

        if not account:
            return {"error": "Loyalty account not found"}

        result = account.model_dump()
        result["available_points"] = self._get_available_points(account.id)
        return result

    @tool
    def get_loyalty_rewards(self, loyalty_card_number: str, showtime_id: Optional[str] = None) -> dict:
        """Lists available rewards for a loyalty account.

        Args:
            loyalty_card_number: Loyalty card number.
            showtime_id: If provided, filters rewards applicable to this showtime.

        Returns:
            Dict with list of available rewards.
        """
        account = self._get_loyalty_account_by_card(loyalty_card_number)
        if not account:
            return {"error": "Loyalty account not found"}

        available_points = self._get_available_points(account.id)
        rewards = []

        for r in self.config.rewards.values():
            if not r.active:
                continue
            if account.tier not in r.applicable_tiers:
                continue
            if r.points_cost > available_points:
                continue

            if showtime_id and r.type in ("FREE_TICKET", "DISCOUNTED_TICKET"):
                found = False
                for tp in self.config.ticket_prices.values():
                    if tp.showtime_id == showtime_id and tp.reward_id == r.id and tp.active:
                        found = True
                        break
                if not found:
                    continue

            rewards.append(r.model_dump())

        return {"rewards": rewards, "available_points": available_points}

    @tool
    def apply_loyalty_reward_to_order(self, order_id: str, reward_id: str,
                                       line_numbers: Optional[List[int]] = None) -> dict:
        """Applies a loyalty reward to specific line items in an order.

        Args:
            order_id: Order identifier.
            reward_id: Reward identifier.
            line_numbers: Line numbers to apply the reward to
                          (optional, applies to all eligible if omitted).

        Returns:
            Dict with updated Order.
        """
        self._process_expired_orders()

        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "Order not found"}
        if order.status not in ("Pending", "InProgress"):
            return {"error": "Order is not editable"}
        if not order.loyalty_card_number:
            return {"error": "No loyalty card associated with this order"}

        account = self._get_loyalty_account_by_card(order.loyalty_card_number)
        if not account:
            return {"error": "Loyalty account not found"}

        reward = self.config.rewards.get(reward_id)
        if not reward or not reward.active:
            return {"error": "Reward not found or inactive"}
        if account.tier not in reward.applicable_tiers:
            return {"error": f"Reward not available for tier {account.tier}"}

        # Check available points before deducting
        available_points = self._get_available_points(account.id)
        if reward.points_cost > available_points:
            return {"error": f"Insufficient points. Have {available_points}, need {reward.points_cost}"}

        items = self._get_order_line_items(order_id)

        if line_numbers:
            target_items = [li for li in items if li.line_number in line_numbers and not li.is_refunded]
        else:
            if reward.type in ("FREE_TICKET", "DISCOUNTED_TICKET"):
                target_items = [li for li in items if li.item_type == "TICKET" and not li.is_refunded]
            elif reward.type in ("FREE_CONCESSION", "DISCOUNTED_CONCESSION"):
                target_items = [li for li in items if li.item_type == "CONCESSION" and not li.is_refunded]
            else:
                target_items = []

        if not target_items:
            return {"error": "No eligible line items found"}

        # Apply the reward to items
        for li in target_items:
            if reward.type == "FREE_TICKET":
                li.unit_price = 0.0
                li.total_price = 0.0
            elif reward.type == "DISCOUNTED_TICKET":
                if reward.discount_percentage:
                    discount = li.unit_price * (reward.discount_percentage / 100.0)
                    li.unit_price = round(li.unit_price - discount, 2)
                    li.total_price = round(li.unit_price * li.quantity, 2)
                elif reward.discount_amount:
                    li.unit_price = max(0, round(li.unit_price - reward.discount_amount, 2))
                    li.total_price = round(li.unit_price * li.quantity, 2)
            elif reward.type == "FREE_CONCESSION":
                li.unit_price = 0.0
                li.total_price = 0.0
            elif reward.type == "DISCOUNTED_CONCESSION":
                if reward.discount_percentage:
                    discount = li.unit_price * (reward.discount_percentage / 100.0)
                    li.unit_price = round(li.unit_price - discount, 2)
                    li.total_price = round(li.unit_price * li.quantity, 2)
                elif reward.discount_amount:
                    li.unit_price = max(0, round(li.unit_price - reward.discount_amount, 2))
                    li.total_price = round(li.unit_price * li.quantity, 2)

        # Deduct points for the reward
        self._deduct_points(
            account_id=account.id,
            points=reward.points_cost,
            reference_id=order_id,
        )

        self._recalculate_order_totals(order_id)
        return self.config.orders[order_id].model_dump()

    @tool
    def get_showtime_ticket_availability(self, showtime_id: str) -> dict:
        """Quick availability summary for a showtime.

        Args:
            showtime_id: Showtime identifier.

        Returns:
            Dict with availability info.
        """
        showtime = self.config.showtimes.get(showtime_id)
        if not showtime:
            return {"error": "Showtime not found"}

        layout = self.config.seat_layouts.get(showtime.seat_layout_id)
        if not layout:
            return {"error": "Seat layout not found"}

        total_seats = 0
        available = 0
        sold = 0
        blocked = 0

        for seat in layout.seats:
            if seat.type in ("NotASeat", "NA"):
                continue
            total_seats += 1
            if seat.type == "Blocked":
                blocked += 1
                continue
            if self._is_seat_available(showtime_id, seat.row, seat.column):
                available += 1
            else:
                sold += 1

        return {
            "showtime_id": showtime_id,
            "total_seats": total_seats,
            "available": available,
            "sold": sold,
            "blocked": blocked,
            "sold_out": (available == 0 and total_seats > 0),
            "sell_until": showtime.sell_until_date_time_utc,
        }

    @tool
    def generate_barcode(self, order_id: str, type: str = "qr",
                         height: Optional[int] = None, width: Optional[int] = None) -> dict:
        """Generates a QR or Code128 barcode for an order confirmation.

        Args:
            order_id: Order identifier (must be submitted/fulfilled).
            type: Barcode type: qr or code128.
            height: Barcode height in pixels.
            width: Barcode width in pixels.

        Returns:
            Dict with barcode image URL.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": "Order not found"}
        if order.status not in ("Submitted", "Fulfilled"):
            return {"error": "Order must be submitted or fulfilled"}

        params = f"type={type}"
        if height is not None:
            params += f"&height={height}"
        if width is not None:
            params += f"&width={width}"

        url = f"https://barcode.cinema.example.com/order/{order_id}/barcode?{params}"

        return {"barcode_url": url, "order_id": order_id, "type": type}


TOOL_CLASS = CinemaPro
