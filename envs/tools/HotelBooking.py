"""
HotelBooking Environment — A full-featured hotel booking platform connected to a Global Distribution System (GDS).

Domain: Travel
"""

import uuid
import random
import json
import math
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field, model_validator
from src.utils.decorator import tool


# =============================================================================
# Database Schema
# =============================================================================

class Destination(BaseModel):
    """A geographic destination with a 3-letter code."""
    destination_code: str = Field(..., pattern=r"^[A-Z]{3}$", description="3-letter destination code (PK)")
    destination_name: str = Field(..., description="Human-readable name")
    country_code: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country code")
    timezone: str = Field(..., description="IANA timezone identifier")


class Hotel(BaseModel):
    """A hotel property belonging to a destination."""
    hotel_code: int = Field(..., ge=0, description="Internal hotel identifier (PK)")
    name: str = Field(..., description="Full hotel name")
    destination_code: str = Field(..., description="FK to Destination")
    zone_code: int = Field(..., ge=0, description="Area/zone code within destination")
    zone_name: str = Field(..., description="Zone name")
    category_code: str = Field(..., description="Star rating code (e.g., 3EST, 4EST, 5EST)")
    category_name: str = Field(..., description="Star rating name (e.g., 3 STARS)")
    latitude: float = Field(..., description="Decimal latitude")
    longitude: float = Field(..., description="Decimal longitude")
    currency: str = Field(default="EUR", description="ISO 4217 currency for pricing")
    is_active: bool = Field(default=True, description="Whether the hotel is sellable")
    min_rate: Optional[float] = Field(default=None, description="Minimum available rate across all rooms (computed)")
    max_rate: Optional[float] = Field(default=None, description="Maximum available rate across all rooms (computed)")


class RoomType(BaseModel):
    """A type of room available at a hotel."""
    room_code: str = Field(..., description="Internal room type code (PK)")
    hotel_code: int = Field(..., ge=0, description="FK to Hotel")
    name: str = Field(..., description="Description of the room")
    max_adults: int = Field(..., ge=0, description="Maximum adult occupancy")
    max_children: int = Field(..., ge=0, description="Maximum child occupancy")
    max_total_occupancy: int = Field(..., ge=0, description="Total person limit (including adults and children)")
    is_active: bool = Field(default=True, description="Whether the room type is sellable")


class BoardType(BaseModel):
    """A board plan (meal plan) offered by hotels."""
    board_code: str = Field(..., description="Board code (RO, BB, HB, FB, AI, SC) (PK)")
    name: str = Field(..., description="Full name of board plan")
    description: str = Field(..., description="What meals/services are included")


class RatePlan(BaseModel):
    """A rate plan tying a room type, board, and pricing together."""
    rate_plan_id: str = Field(..., description="UUID (PK)")
    hotel_code: int = Field(..., ge=0, description="FK to Hotel")
    room_code: str = Field(..., description="FK to RoomType")
    board_code: str = Field(..., description="FK to BoardType")
    rate_class: str = Field(..., pattern=r"^(NOR|NRF|PAQ)$", description="Rate class: NOR, NRF, PAQ")
    rate_type: str = Field(..., pattern=r"^(BOOKABLE|RECHECK)$", description="Rate type: BOOKABLE or RECHECK")
    base_net_price: float = Field(..., ge=0, description="Base nightly net price for standard occupancy")
    currency: str = Field(..., description="ISO 4217 currency")
    allotment: int = Field(..., ge=0, description="Total room inventory allocated to this plan")
    payment_type: str = Field(..., pattern=r"^(AT_WEB|AT_HOTEL)$", description="AT_WEB or AT_HOTEL")
    is_packaging: bool = Field(default=False, description="Whether this rate is for packaging")
    advance_purchase_min_days: int = Field(default=0, ge=0, description="Minimum days before check-in to book")
    advance_purchase_max_days: int = Field(default=365, ge=0, description="Maximum days before check-in to book")
    min_stay_nights: int = Field(default=1, ge=1, description="Minimum length of stay required")
    max_stay_nights: int = Field(default=90, ge=1, description="Maximum length of stay allowed")
    closed_on_arrival: bool = Field(default=False, description="Whether arrivals are blocked on this plan")
    closed_on_departure: bool = Field(default=False, description="Whether departures are blocked on this plan")
    stop_sale: bool = Field(default=False, description="Whether sales are suspended for this plan")
    max_child_age: int = Field(default=17, ge=0, le=17, description="Maximum allowed child age for this rate plan")


class CancellationPolicy(BaseModel):
    """A tier of a cancellation penalty schedule for a rate plan."""
    cancellation_policy_id: str = Field(..., description="UUID (PK)")
    rate_plan_id: str = Field(..., description="FK to RatePlan")
    penalty_percent: float = Field(..., ge=0, le=100, description="Penalty as percentage of total booking value (0-100)")
    from_days_before_checkin: int = Field(..., ge=0, description="Days before check-in when this tier starts applying (0 = check-in day)")


class RateOffer(BaseModel):
    """A quoted rate offer returned by search_hotels or check_rate."""
    offer_id: str = Field(..., description="UUID (PK)")
    rate_plan_id: str = Field(..., description="FK to RatePlan")
    hotel_code: int = Field(..., ge=0, description="Denormalized hotel code")
    room_code: str = Field(..., description="Denormalized room type code")
    board_code: str = Field(..., description="Denormalized board code")
    check_in: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Check-in date YYYY-MM-DD")
    check_out: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Check-out date YYYY-MM-DD")
    nights: int = Field(..., ge=1, description="Length of stay in nights")
    num_rooms: int = Field(..., ge=1, description="Number of rooms requested")
    adults: int = Field(..., ge=1, description="Adults per room")
    children: int = Field(..., ge=0, description="Children per room")
    child_ages: Optional[List[int]] = Field(default=None, description="Ages of children if present")
    total_net: float = Field(..., ge=0, description="Total net price for all rooms x nights")
    total_taxes: float = Field(..., ge=0, description="Total taxes")
    total_gross: float = Field(..., ge=0, description="Total price including taxes")
    currency: str = Field(..., description="Currency code")
    rate_key: str = Field(..., description="Compound key used for booking")
    allotment_available: int = Field(..., ge=0, description="Rooms still available at this rate")
    cancellation_policies: List[dict] = Field(default=[], description="Applicable penalty tiers (denormalized)")
    expires_at: str = Field(..., description="Offer validity deadline (ISO 8601)")
    is_recheck: bool = Field(default=False, description="Whether check_rate is needed before booking")
    checked: bool = Field(default=False, description="Whether check_rate has been called on this offer")


class Guest(BaseModel):
    """A guest assigned to a room in a booking."""
    guest_id: str = Field(..., description="UUID (PK)")
    first_name: str = Field(..., description="Guest's first name")
    last_name: str = Field(..., description="Guest's last name")
    guest_type: str = Field(..., pattern=r"^(AD|CH)$", description="AD (adult) or CH (child)")
    age: Optional[int] = Field(default=None, ge=0, le=17, description="Required for children (0-17)")
    email: Optional[str] = Field(default=None, description="Email address")
    phone: Optional[str] = Field(default=None, description="Phone number")


class Booking(BaseModel):
    """A confirmed or cancelled booking."""
    booking_id: str = Field(..., description="UUID (PK)")
    booking_reference: str = Field(..., description="Unique locator (format XXX-YYYYYY)")
    status: str = Field(..., pattern=r"^(CONFIRMED|CANCELLED|PRE_CONFIRMED)$", description="Booking status")
    holder_first_name: str = Field(..., description="Booking holder first name")
    holder_last_name: str = Field(..., description="Booking holder last name")
    client_reference: Optional[str] = Field(default=None, description="External reference (max 20 chars)")
    remark: Optional[str] = Field(default=None, description="Special requests (max 2000 chars)")
    hotel_code: int = Field(..., ge=0, description="FK to Hotel")
    check_in: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Check-in date YYYY-MM-DD")
    check_out: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Check-out date YYYY-MM-DD")
    total_net: float = Field(..., ge=0, description="Total net price of booking")
    total_gross: float = Field(..., ge=0, description="Total gross price including taxes")
    currency: str = Field(..., description="Currency code")
    pending_amount: float = Field(default=0.0, ge=0, description="Amount still pending payment (if any)")
    created_at: str = Field(..., description="Creation timestamp (ISO 8601)")
    modification_policies: dict = Field(default_factory=lambda: {"cancellation": True, "modification": True}, description="Modification policy flags")
    cancellation_reference: Optional[str] = Field(default=None, description="Cancellation reference if booking is cancelled")


class BookedRoom(BaseModel):
    """A specific room within a booking."""
    booked_room_id: str = Field(..., description="UUID (PK)")
    booking_id: str = Field(..., description="FK to Booking")
    room_id: int = Field(..., ge=0, description="Room number within the booking")
    room_code: str = Field(..., description="Room type code booked")
    room_name: str = Field(..., description="Description of room")
    board_code: str = Field(..., description="Board code")
    board_name: str = Field(..., description="Board name")
    status: str = Field(..., pattern=r"^(CONFIRMED|CANCELLED)$", description="Status")
    adults: int = Field(..., ge=0, description="Number of adults in this room")
    children: int = Field(..., ge=0, description="Number of children in this room")
    supplier_reference: Optional[str] = Field(default=None, description="Hotel's confirmation number (asynchronous)")
    rate_key: str = Field(..., description="Rate key used at booking")
    rate_class: str = Field(..., pattern=r"^(NOR|NRF|PAQ)$", description="Rate class")
    net: float = Field(..., ge=0, description="Net price for this room")
    selling_rate: Optional[float] = Field(default=None, description="Selling rate if hotel mandatory model")
    payment_type: str = Field(..., pattern=r"^(AT_WEB|AT_HOTEL)$", description="AT_WEB or AT_HOTEL")
    cancellation_policies: List[dict] = Field(default=[], description="Confirmed penalty tiers for this room")
    guests: List[Guest] = Field(default=[], description="List of Guest objects assigned to this room")


class CancellationQuote(BaseModel):
    """A cancellation quote with penalty calculation."""
    quote_id: str = Field(..., description="UUID (PK)")
    booking_id: str = Field(..., description="FK to Booking")
    is_simulation: bool = Field(..., description="True if this is a simulation quote")
    cancellation_policy_applied: str = Field(..., description="Description of which tier was used")
    penalty_amount: float = Field(..., ge=0, description="Total penalty amount")
    refund_amount: float = Field(..., ge=0, description="Amount refundable after penalty")
    total_booking_value: float = Field(..., ge=0, description="Original booking total")
    expires_at: str = Field(..., description="Quote validity deadline (ISO 8601)")
    cancellation_fee_breakdown: List[dict] = Field(default=[], description="Per-room penalty details")


class HotelBookingScenario(BaseModel):
    """Top-level scenario model holding the complete hotel booking environment state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO-8601 string")
    destinations: Dict[str, Destination] = Field(default={}, description="Destinations keyed by destination_code")
    hotels: Dict[int, Hotel] = Field(default={}, description="Hotels keyed by hotel_code")
    room_types: Dict[str, RoomType] = Field(default={}, description="Room types keyed by room_code")
    board_types: Dict[str, BoardType] = Field(default={}, description="Board types keyed by board_code")
    rate_plans: Dict[str, RatePlan] = Field(default={}, description="Rate plans keyed by rate_plan_id")
    cancellation_policies: Dict[str, CancellationPolicy] = Field(default={}, description="Cancellation policies keyed by cancellation_policy_id")
    rate_offers: Dict[str, RateOffer] = Field(default={}, description="Active rate offers keyed by offer_id")
    bookings: Dict[str, Booking] = Field(default={}, description="Bookings keyed by booking_id")
    booked_rooms: Dict[str, BookedRoom] = Field(default={}, description="Booked rooms keyed by booked_room_id")
    cancellation_quotes: Dict[str, CancellationQuote] = Field(default={}, description="Cancellation quotes keyed by quote_id")
    supplier_delays: Dict[str, int] = Field(default={}, description="Simulated delay seconds for supplier confirmations per booking_id")


DATABASE_SCHEMA = [
    Destination,
    Hotel,
    RoomType,
    BoardType,
    RatePlan,
    CancellationPolicy,
    RateOffer,
    Guest,
    Booking,
    BookedRoom,
    CancellationQuote,
    HotelBookingScenario,
]


# =============================================================================
# Environment Class
# =============================================================================

class HotelBooking:
    """Hotel booking platform environment connected to a Global Distribution System."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = HotelBookingScenario(**config)

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    def _now(self) -> datetime:
        """Parse current_time as an aware datetime."""
        dt = datetime.fromisoformat(self.config.current_time)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    def _now_str(self) -> str:
        return self.config.current_time

    def _generate_id(self) -> str:
        return str(uuid.uuid4())

    def _generate_booking_reference(self) -> str:
        prefix = chr(random.randint(65, 90)) + chr(random.randint(65, 90)) + chr(random.randint(65, 90))
        suffix = str(random.randint(100000, 999999))
        return f"{prefix}-{suffix}"

    def _date_str_to_date(self, s: str):
        from datetime import date
        parts = s.split("-")
        return date(int(parts[0]), int(parts[1]), int(parts[2]))

    def _days_between(self, d1_str: str, d2_str: str) -> int:
        d1 = self._date_str_to_date(d1_str)
        d2 = self._date_str_to_date(d2_str)
        return (d1 - d2).days if d1 > d2 else (d2 - d1).days

    def _days_until(self, date_str: str) -> int:
        """Number of days from today until date_str (positive if date is in future)."""
        today = self._now().date()
        target = self._date_str_to_date(date_str)
        return (target - today).days

    def _get_occupancy_factor(self, adults: int, children: int, child_ages: Optional[List[int]]) -> float:
        """Children aged 0-2 count as 0.5, children aged 3+ count as 1.0."""
        occupancy = float(adults)
        if child_ages:
            for age in child_ages:
                if age <= 2:
                    occupancy += 0.5
                else:
                    occupancy += 1.0
        else:
            occupancy += float(children)
        return occupancy

    def _find_rate_plan(self, rate_plan_id: str) -> Optional[RatePlan]:
        return self.config.rate_plans.get(rate_plan_id)

    def _find_hotel(self, hotel_code: int) -> Optional[Hotel]:
        return self.config.hotels.get(hotel_code)

    def _find_room_type(self, room_code: str) -> Optional[RoomType]:
        return self.config.room_types.get(room_code)

    def _find_board_type(self, board_code: str) -> Optional[BoardType]:
        return self.config.board_types.get(board_code)

    def _find_offer(self, offer_id: str) -> Optional[RateOffer]:
        return self.config.rate_offers.get(offer_id)

    def _find_booking(self, ref_or_id: str) -> Optional[Booking]:
        for b in self.config.bookings.values():
            if b.booking_reference == ref_or_id or b.booking_id == ref_or_id:
                return b
        return None

    def _find_booked_rooms_by_booking(self, booking_id: str) -> List[BookedRoom]:
        return [r for r in self.config.booked_rooms.values() if r.booking_id == booking_id]

    def _get_cancellation_policies_for_rate_plan(self, rate_plan_id: str) -> List[CancellationPolicy]:
        policies = []
        for cp in self.config.cancellation_policies.values():
            if cp.rate_plan_id == rate_plan_id:
                policies.append(cp)
        policies.sort(key=lambda x: x.from_days_before_checkin, reverse=True)
        return policies

    def _calculate_penalty(self, booking: Booking, room_ids: Optional[List[int]] = None) -> dict:
        """Calculate penalty for cancellation based on current date vs policy tiers."""
        today = self._now().date()
        check_in = self._date_str_to_date(booking.check_in)
        days_before_checkin = (check_in - today).days

        rooms = self._find_booked_rooms_by_booking(booking.booking_id)
        if room_ids is not None:
            rooms = [r for r in rooms if r.room_id in room_ids]

        if not rooms:
            return {"penalty_amount": 0.0, "refund_amount": 0.0, "breakdown": [], "policy_applied": "No rooms"}

        total_booking_value = booking.total_gross
        total_penalty = 0.0
        breakdown = []

        for room in rooms:
            room_value = room.net
            rate_class = room.rate_class

            if rate_class == "NRF":
                penalty = room_value
                policy_desc = "Non-refundable rate - 100% penalty"
            else:
                # Find rate plan for this room
                rate_plan = None
                for rp in self.config.rate_plans.values():
                    if rp.hotel_code == booking.hotel_code and rp.room_code == room.room_code and rp.board_code == room.board_code and rp.rate_class == room.rate_class:
                        rate_plan = rp
                        break

                policies = []
                if rate_plan:
                    policies = self._get_cancellation_policies_for_rate_plan(rate_plan.rate_plan_id)

                if days_before_checkin <= 0:
                    # Check-in day or after: apply the MAXIMUM penalty percent from the policy schedule
                    if policies:
                        max_penalty_pct = max(p.penalty_percent for p in policies)
                        penalty = room_value * (max_penalty_pct / 100.0)
                        policy_desc = f"Check-in day or after - maximum policy penalty {max_penalty_pct}%"
                    else:
                        penalty = room_value
                        policy_desc = "Check-in day or after - maximum penalty (no policies defined)"
                elif policies:
                    # Find the applicable tier: sorted by from_days_before_checkin ascending
                    applicable_policy = None
                    for p in sorted(policies, key=lambda x: x.from_days_before_checkin, reverse=False):
                        if days_before_checkin <= p.from_days_before_checkin:
                            applicable_policy = p
                            break

                    if applicable_policy is None:
                        # Cancellation is far before any penalty window
                        lowest_policy = policies[-1] if policies else None
                        if lowest_policy and days_before_checkin > lowest_policy.from_days_before_checkin:
                            penalty = 0.0
                            policy_desc = "No penalty - outside all penalty windows"
                        else:
                            penalty = 0.0
                            policy_desc = "No applicable penalty tier"
                    else:
                        penalty = room_value * (applicable_policy.penalty_percent / 100.0)
                        policy_desc = f"{applicable_policy.penalty_percent}% penalty tier ({applicable_policy.from_days_before_checkin} days before check-in)"
                else:
                    penalty = 0.0
                    policy_desc = "No cancellation policy defined"

            total_penalty += penalty
            breakdown.append({
                "room_id": room.room_id,
                "room_value": room_value,
                "penalty": round(penalty, 2),
                "policy": policy_desc,
            })

        refund = total_booking_value - total_penalty
        if refund < 0:
            refund = 0.0

        return {
            "penalty_amount": round(total_penalty, 2),
            "refund_amount": round(refund, 2),
            "breakdown": breakdown,
            "policy_applied": breakdown[0]["policy"] if breakdown else "N/A",
        }

    def _is_offer_expired(self, offer: RateOffer) -> bool:
        """Check if the offer has expired."""
        expires = datetime.fromisoformat(offer.expires_at)
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        now = self._now()
        return now > expires

    def _compute_offer_price(self, rate_plan: RatePlan, nights: int, num_rooms: int) -> float:
        """Compute total net price: base_net_price * nights * rooms (with possible LOS discount)."""
        price = rate_plan.base_net_price * nights * num_rooms
        if nights >= 7 and random.random() < 0.20:
            discount = random.uniform(0.05, 0.15)
            price = price * (1 - discount)
        return round(price, 2)

    def _compute_taxes(self, total_net: float) -> float:
        """Compute taxes as approximately 10% of net."""
        return round(total_net * 0.10, 2)

    def _compute_gross(self, total_net: float, taxes: float) -> float:
        return round(total_net + taxes, 2)

    def _generate_rate_key(self, rate_plan_id: str, check_in: str, check_out: str, room_code: str, board_code: str) -> str:
        return f"{rate_plan_id}|{check_in}|{check_out}|{room_code}|{board_code}"

    def _clamp_tolerance(self, tolerance: float) -> float:
        if tolerance < 0.0:
            return 0.0
        if tolerance > 10.0:
            return 10.0
        return tolerance

    def _children_valid_for_rate_plan(self, child_ages: Optional[List[int]], rate_plan: RatePlan) -> bool:
        """Check if children ages are compatible with the rate plan's max_child_age."""
        if not child_ages:
            return True
        for age in child_ages:
            if age < 0 or age > 17:
                return False
            # Check against the rate plan's maximum allowed child age
            if age > rate_plan.max_child_age:
                return False
        return True

    def _get_upselling_options(self, offer: RateOffer) -> List[dict]:
        """Get alternative higher-category rooms at the same hotel."""
        hotel = self._find_hotel(offer.hotel_code)
        if not hotel:
            return []

        upselling = []
        for room in self.config.room_types.values():
            if room.hotel_code == offer.hotel_code and room.is_active and room.room_code != offer.room_code:
                for rp in self.config.rate_plans.values():
                    if rp.hotel_code == offer.hotel_code and rp.room_code == room.room_code and not rp.stop_sale:
                        if rp.allotment > 0:
                            room_price = self._compute_offer_price(rp, offer.nights, offer.num_rooms)
                            taxes = self._compute_taxes(room_price)
                            gross = self._compute_gross(room_price, taxes)
                            upselling.append({
                                "room_code": room.room_code,
                                "room_name": room.name,
                                "rate_plan_id": rp.rate_plan_id,
                                "board_code": rp.board_code,
                                "total_gross": gross,
                                "total_net": room_price,
                                "currency": rp.currency,
                                "price_difference": round(gross - offer.total_gross, 2),
                            })
                            break
        return upselling

    # -------------------------------------------------------------------------
    # Tools
    # -------------------------------------------------------------------------

    @tool
    def search_hotels(
        self,
        destination_code: Optional[str] = None,
        check_in: Optional[str] = None,
        check_out: Optional[str] = None,
        occupancies: Optional[List[dict]] = None,
        hotel_codes: Optional[List[int]] = None,
        min_category: Optional[int] = None,
        max_category: Optional[int] = None,
        board_codes: Optional[List[str]] = None,
        room_codes: Optional[List[str]] = None,
        min_rate: Optional[float] = None,
        max_rate: Optional[float] = None,
        currency: str = "EUR",
        max_results: int = 20,
    ) -> dict:
        """Searches for hotels and available rate offers based on destination, dates, and occupancy.

        Args:
            destination_code: 3-letter destination code.
            check_in: Check-in date YYYY-MM-DD (must be in future within 365 days).
            check_out: Check-out date YYYY-MM-DD (must be after check_in; at most 30 days later).
            occupancies: List of dicts: [{rooms: int, adults: int, children: int, child_ages: [int]?}].
            hotel_codes: Filter by specific hotel codes (max 100).
            min_category: Minimum star category (1-5).
            max_category: Maximum star category (1-5).
            board_codes: Filter by board codes.
            room_codes: Filter by room type codes.
            min_rate: Minimum total price filter.
            max_rate: Maximum total price filter.
            currency: Currency for pricing.
            max_results: Maximum number of offers to return (max 50).

        Returns:
            Dictionary with offers list and metadata.
        """
        # Validate destination
        if destination_code:
            if destination_code not in self.config.destinations:
                return {"error": f"Destination '{destination_code}' not found", "offers": []}

        # Validate dates
        if not check_in or not check_out:
            return {"error": "check_in and check_out are required", "offers": []}

        try:
            check_in_date = self._date_str_to_date(check_in)
            check_out_date = self._date_str_to_date(check_out)
        except:
            return {"error": "Invalid date format", "offers": []}

        today = self._now().date()

        if check_in_date <= today:
            return {"error": "Check-in must be in the future", "offers": []}

        days_until_checkin = (check_in_date - today).days
        if days_until_checkin > 365:
            return {"error": "Check-in must be within 365 days from today", "offers": []}

        if check_out_date <= check_in_date:
            return {"error": "Check-out must be after check-in", "offers": []}

        nights = (check_out_date - check_in_date).days
        if nights > 30:
            return {"error": "Maximum stay is 30 nights", "offers": []}

        # Validate occupancies
        if occupancies:
            for occ in occupancies:
                rooms = occ.get("rooms", 1)
                adults = occ.get("adults", 1)
                children = occ.get("children", 0)
                child_ages = occ.get("child_ages")

                if rooms > 4:
                    return {"error": "Maximum 4 rooms per search", "offers": []}
                if adults > 4:
                    return {"error": "Maximum 4 adults per room", "offers": []}
                if children > 3:
                    return {"error": "Maximum 3 children per room", "offers": []}
                if adults + children > 6:
                    return {"error": "Maximum 6 total persons per room", "offers": []}
                if child_ages:
                    for age in child_ages:
                        if age < 0 or age > 17:
                            return {"error": "Child ages must be between 0 and 17", "offers": []}
                        if age >= 18:
                            return {"error": "A child guest cannot be 18 or older", "offers": []}

        # Default occupancy
        if not occupancies:
            occupancies = [{"rooms": 1, "adults": 1, "children": 0}]

        occ = occupancies[0]
        num_rooms = occ.get("rooms", 1)
        adults = occ.get("adults", 1)
        children = occ.get("children", 0)
        child_ages = occ.get("child_ages")

        # Find matching hotels
        hotels = []
        for h in self.config.hotels.values():
            if not h.is_active:
                continue
            if destination_code and h.destination_code != destination_code:
                continue
            if hotel_codes and h.hotel_code not in hotel_codes:
                continue
            if min_category is not None:
                try:
                    stars = int(''.join(c for c in h.category_code if c.isdigit()))
                    if stars < min_category:
                        continue
                except:
                    pass
            if max_category is not None:
                try:
                    stars = int(''.join(c for c in h.category_code if c.isdigit()))
                    if stars > max_category:
                        continue
                except:
                    pass
            hotels.append(h)

        if len(hotels) > 50:
            hotels = hotels[:50]

        # Build offers
        offers = []
        max_offers = min(max_results, 50)

        for hotel in hotels:
            hotel_rooms = [rt for rt in self.config.room_types.values() if rt.hotel_code == hotel.hotel_code and rt.is_active]
            if room_codes:
                hotel_rooms = [rt for rt in hotel_rooms if rt.room_code in room_codes]

            for room in hotel_rooms:
                occ_factor = self._get_occupancy_factor(adults, children, child_ages)
                if occ_factor > room.max_total_occupancy:
                    continue
                if adults > room.max_adults:
                    continue
                if children > room.max_children:
                    continue

                for rp in self.config.rate_plans.values():
                    if rp.hotel_code != hotel.hotel_code or rp.room_code != room.room_code:
                        continue
                    if rp.stop_sale:
                        continue
                    if rp.allotment < num_rooms:
                        continue

                    if board_codes and rp.board_code not in board_codes:
                        continue

                    bt = self._find_board_type(rp.board_code)
                    if bt is None:
                        continue

                    if days_until_checkin < rp.advance_purchase_min_days:
                        continue
                    if days_until_checkin > rp.advance_purchase_max_days:
                        continue
                    if nights < rp.min_stay_nights:
                        continue
                    if nights > rp.max_stay_nights:
                        continue

                    total_net = self._compute_offer_price(rp, nights, num_rooms)

                    # Simulate ±5% price fluctuation with 20% probability
                    if random.random() < 0.20:
                        fluctuation = random.uniform(-0.05, 0.05)
                        total_net = round(total_net * (1 + fluctuation), 2)

                    taxes = self._compute_taxes(total_net)
                    total_gross = self._compute_gross(total_net, taxes)

                    if min_rate is not None and total_gross < min_rate:
                        continue
                    if max_rate is not None and total_gross > max_rate:
                        continue
                    if rp.currency != currency:
                        continue

                    policies = self._get_cancellation_policies_for_rate_plan(rp.rate_plan_id)
                    policies_data = [{
                        "cancellation_policy_id": p.cancellation_policy_id,
                        "penalty_percent": p.penalty_percent,
                        "from_days_before_checkin": p.from_days_before_checkin,
                    } for p in policies]

                    offer_id = self._generate_id()
                    rate_key = self._generate_rate_key(rp.rate_plan_id, check_in, check_out, room.room_code, rp.board_code)
                    expires = self._now() + timedelta(minutes=30)
                    expires_str = expires.isoformat()

                    offer = RateOffer(
                        offer_id=offer_id,
                        rate_plan_id=rp.rate_plan_id,
                        hotel_code=hotel.hotel_code,
                        room_code=room.room_code,
                        board_code=rp.board_code,
                        check_in=check_in,
                        check_out=check_out,
                        nights=nights,
                        num_rooms=num_rooms,
                        adults=adults,
                        children=children,
                        child_ages=child_ages,
                        total_net=total_net,
                        total_taxes=taxes,
                        total_gross=total_gross,
                        currency=rp.currency,
                        rate_key=rate_key,
                        allotment_available=rp.allotment,
                        cancellation_policies=policies_data,
                        expires_at=expires_str,
                        is_recheck=(rp.rate_type == "RECHECK"),
                        checked=False,
                    )

                    self.config.rate_offers[offer_id] = offer
                    offers.append(offer)

                    if len(offers) >= max_offers:
                        break
                if len(offers) >= max_offers:
                    break
            if len(offers) >= max_offers:
                break

        offers.sort(key=lambda o: o.total_gross)

        return {
            "offers": [o.model_dump() for o in offers],
            "count": len(offers),
            "destination_code": destination_code,
            "check_in": check_in,
            "check_out": check_out,
        }

    @tool
    def check_rate(self, offer_id: str = None) -> dict:
        """Refreshes a rate offer by re-validating allotment and re-calculating price.

        Args:
            offer_id: UUID of the RateOffer to re-check.

        Returns:
            Updated RateOffer with confirmed cancellation policies and upselling options.
        """
        if not offer_id:
            return {"error": "offer_id is required"}

        offer = self._find_offer(offer_id)
        if not offer:
            return {"error": "RateOffer not found"}

        if self._is_offer_expired(offer):
            return {"error": "RateOffer has expired"}

        rate_plan = self._find_rate_plan(offer.rate_plan_id)
        if not rate_plan:
            return {"error": "RatePlan not found"}

        if rate_plan.stop_sale:
            return {"error": "Rate plan is on stop sale"}

        if rate_plan.allotment < offer.num_rooms:
            return {"error": "Insufficient allotment"}

        # Re-calculate price
        total_net = self._compute_offer_price(rate_plan, offer.nights, offer.num_rooms)

        if offer.is_recheck and random.random() < 0.25:
            fluctuation = random.uniform(-0.08, 0.08)
            total_net = round(total_net * (1 + fluctuation), 2)
        elif not offer.is_recheck and random.random() < 0.15:
            fluctuation = random.uniform(-0.03, 0.03)
            total_net = round(total_net * (1 + fluctuation), 2)

        taxes = self._compute_taxes(total_net)
        total_gross = self._compute_gross(total_net, taxes)

        # Update offer
        offer.total_net = total_net
        offer.total_taxes = taxes
        offer.total_gross = total_gross
        offer.allotment_available = rate_plan.allotment

        policies = self._get_cancellation_policies_for_rate_plan(rate_plan.rate_plan_id)
        offer.cancellation_policies = [{
            "cancellation_policy_id": p.cancellation_policy_id,
            "penalty_percent": p.penalty_percent,
            "from_days_before_checkin": p.from_days_before_checkin,
        } for p in policies]

        expires = self._now() + timedelta(minutes=15)
        offer.expires_at = expires.isoformat()

        # Mark as checked
        offer.checked = True

        upselling = self._get_upselling_options(offer)

        return {
            "offer": offer.model_dump(),
            "upselling_options": upselling,
        }

    @tool
    def create_booking(
        self,
        offer_id: str = None,
        holder: dict = None,
        rooms: List[dict] = None,
        client_reference: Optional[str] = None,
        remark: Optional[str] = None,
        tolerance: float = 2.0,
    ) -> dict:
        """Creates a confirmed booking using a valid, non-expired rate offer.

        Args:
            offer_id: UUID of the RateOffer to book.
            holder: Booking holder {first_name: str, last_name: str}.
            rooms: List of room groups [{room_id: int, guests: [{first_name, last_name, type, age?}]}].
            client_reference: External reference (max 20 chars, alphanumeric).
            remark: Special requests (max 2000 chars).
            tolerance: Acceptable price increase percentage (0.0-10.0).

        Returns:
            Booking object with booking_reference and status CONFIRMED.
        """
        if not offer_id:
            return {"error": "offer_id is required"}
        if not holder:
            return {"error": "holder information is required"}
        if not rooms:
            return {"error": "rooms information is required"}

        tolerance = self._clamp_tolerance(tolerance)

        if client_reference:
            if len(client_reference) > 20:
                return {"error": "client_reference must be at most 20 characters"}
            if not client_reference.isalnum():
                return {"error": "client_reference must be alphanumeric"}

        if remark and len(remark) > 2000:
            return {"error": "remark must be at most 2000 characters"}

        offer = self._find_offer(offer_id)
        if not offer:
            return {"error": "RateOffer not found"}

        if self._is_offer_expired(offer):
            return {"error": "RateOffer has expired"}

        # RECHECK rates require prior check_rate
        if offer.is_recheck and not offer.checked:
            return {"error": "RECHECK_REQUIRED: check_rate must be called before booking a RECHECK rate"}

        rate_plan = self._find_rate_plan(offer.rate_plan_id)
        if not rate_plan:
            return {"error": "RatePlan not found"}

        if rate_plan.stop_sale:
            return {"error": "Rate plan is on stop sale"}

        hotel = self._find_hotel(offer.hotel_code)
        if not hotel or not hotel.is_active:
            return {"error": "PRODUCT_UNAVAILABLE: Hotel is not active"}

        room_type = self._find_room_type(offer.room_code)
        if not room_type or not room_type.is_active:
            return {"error": "PRODUCT_UNAVAILABLE: Room type is not active"}

        board_type = self._find_board_type(offer.board_code)
        if not board_type:
            return {"error": "PRODUCT_UNAVAILABLE: Board type not found"}

        if rate_plan.allotment < offer.num_rooms:
            return {"error": "Insufficient allotment"}

        days_until = self._days_until(offer.check_in)
        if days_until < rate_plan.advance_purchase_min_days:
            return {"error": f"Booking too early. Minimum advance purchase is {rate_plan.advance_purchase_min_days} days"}
        if days_until > rate_plan.advance_purchase_max_days:
            return {"error": f"Booking too far in advance. Maximum advance purchase is {rate_plan.advance_purchase_max_days} days"}

        if offer.nights < rate_plan.min_stay_nights:
            return {"error": f"Minimum stay is {rate_plan.min_stay_nights} nights"}
        if offer.nights > rate_plan.max_stay_nights:
            return {"error": f"Maximum stay is {rate_plan.max_stay_nights} nights"}

        # Re-check price with tolerance
        current_net = self._compute_offer_price(rate_plan, offer.nights, offer.num_rooms)
        current_taxes = self._compute_taxes(current_net)
        current_gross = self._compute_gross(current_net, current_taxes)

        price_increase_pct = 0.0
        if offer.total_gross > 0:
            price_increase_pct = ((current_gross - offer.total_gross) / offer.total_gross) * 100.0

        if price_increase_pct > tolerance:
            return {
                "error": f"PRICE_CHANGED: Price increased by {price_increase_pct:.2f}% (tolerance: {tolerance}%)",
                "original_gross": offer.total_gross,
                "current_gross": current_gross,
            }

        num_rooms_from_rooms = len(rooms)
        if num_rooms_from_rooms != offer.num_rooms:
            return {"error": f"Number of rooms ({num_rooms_from_rooms}) doesn't match offer ({offer.num_rooms})"}

        child_ages_all = []
        for room_group in rooms:
            g_room_id = room_group.get("room_id")
            guests_list = room_group.get("guests", [])

            adults_count = sum(1 for g in guests_list if g.get("type") == "AD")
            children_count = sum(1 for g in guests_list if g.get("type") == "CH")

            if adults_count > room_type.max_adults:
                return {"error": f"Room {g_room_id}: Too many adults ({adults_count}, max {room_type.max_adults})"}
            if children_count > room_type.max_children:
                return {"error": f"Room {g_room_id}: Too many children ({children_count}, max {room_type.max_children})"}

            child_ages_list = []
            for g in guests_list:
                if g.get("type") == "CH":
                    age = g.get("age")
                    if age is None:
                        return {"error": f"Room {g_room_id}: Child age is required"}
                    if age < 0 or age > 17:
                        return {"error": f"Room {g_room_id}: Child must be aged 0-17"}
                    child_ages_list.append(age)
                    child_ages_all.append(age)

            occ_factor = self._get_occupancy_factor(adults_count, children_count, child_ages_list if child_ages_list else None)
            if occ_factor > room_type.max_total_occupancy:
                return {"error": f"Room {g_room_id}: Total occupancy {occ_factor} exceeds max {room_type.max_total_occupancy}"}

        # Validate children ages against rate plan
        if child_ages_all and not self._children_valid_for_rate_plan(child_ages_all, rate_plan):
            return {"error": f"CHILD_AGE_MISMATCH: Some children ages exceed the rate plan's maximum allowed age of {rate_plan.max_child_age}"}

        # Create booking
        booking_id = self._generate_id()
        booking_reference = self._generate_booking_reference()

        total_net_final = current_net
        total_taxes_final = current_taxes
        total_gross_final = current_gross

        is_nrf = rate_plan.rate_class == "NRF"
        mod_policies = {
            "cancellation": not is_nrf,
            "modification": not is_nrf,
        }

        now_str = self._now_str()

        booking = Booking(
            booking_id=booking_id,
            booking_reference=booking_reference,
            status="CONFIRMED",
            holder_first_name=holder.get("first_name", ""),
            holder_last_name=holder.get("last_name", ""),
            client_reference=client_reference,
            remark=remark,
            hotel_code=offer.hotel_code,
            check_in=offer.check_in,
            check_out=offer.check_out,
            total_net=total_net_final,
            total_gross=total_gross_final,
            currency=offer.currency,
            pending_amount=total_gross_final if rate_plan.payment_type == "AT_HOTEL" else 0.0,
            created_at=now_str,
            modification_policies=mod_policies,
        )

        self.config.bookings[booking_id] = booking

        policies_data = [{
            "cancellation_policy_id": p.cancellation_policy_id,
            "penalty_percent": p.penalty_percent,
            "from_days_before_checkin": p.from_days_before_checkin,
        } for p in self._get_cancellation_policies_for_rate_plan(rate_plan.rate_plan_id)]

        room_net_price = round(total_net_final / offer.num_rooms, 2)

        for room_group in rooms:
            g_room_id = room_group.get("room_id")
            guests_list = room_group.get("guests", [])

            booked_room_id = self._generate_id()
            guests_models = []
            for g_info in guests_list:
                guest = Guest(
                    guest_id=self._generate_id(),
                    first_name=g_info.get("first_name", ""),
                    last_name=g_info.get("last_name", ""),
                    guest_type=g_info.get("type", "AD"),
                    age=g_info.get("age"),
                )
                guests_models.append(guest)

            booked_room = BookedRoom(
                booked_room_id=booked_room_id,
                booking_id=booking_id,
                room_id=g_room_id,
                room_code=offer.room_code,
                room_name=room_type.name,
                board_code=offer.board_code,
                board_name=board_type.name if board_type else "",
                status="CONFIRMED",
                adults=sum(1 for g in guests_list if g.get("type") == "AD"),
                children=sum(1 for g in guests_list if g.get("type") == "CH"),
                rate_key=offer.rate_key,
                rate_class=rate_plan.rate_class,
                net=room_net_price,
                payment_type=rate_plan.payment_type,
                cancellation_policies=policies_data,
                guests=guests_models,
            )
            self.config.booked_rooms[booked_room_id] = booked_room

        rate_plan.allotment -= offer.num_rooms
        self.config.supplier_delays[booking_id] = random.randint(1, 60)

        return {
            "booking": booking.model_dump(),
            "booked_rooms": [
                br.model_dump() for br in self._find_booked_rooms_by_booking(booking_id)
            ],
        }

    @tool
    def get_booking(self, booking_reference: str = None) -> dict:
        """Retrieves full booking details including all BookedRooms, guests, rate information, etc.

        Args:
            booking_reference: Booking reference string (format XXX-YYYYYY) or booking UUID.

        Returns:
            Full booking details with booked rooms.
        """
        if not booking_reference:
            return {"error": "booking_reference is required"}

        booking = self._find_booking(booking_reference)
        if not booking:
            return {"error": "Booking not found"}

        rooms = self._find_booked_rooms_by_booking(booking.booking_id)

        return {
            "booking": booking.model_dump(),
            "booked_rooms": [r.model_dump() for r in rooms],
        }

    @tool
    def list_bookings(
        self,
        status: Optional[str] = None,
        destination_code: Optional[str] = None,
        hotel_code: Optional[int] = None,
        check_in_from: Optional[str] = None,
        check_in_to: Optional[str] = None,
        created_from: Optional[str] = None,
        created_to: Optional[str] = None,
        from_index: int = 1,
        to_index: int = 20,
    ) -> dict:
        """Returns a paginated list of bookings matching the specified filters.

        Args:
            status: Filter by status: CONFIRMED, CANCELLED, or ALL.
            destination_code: Filter by destination code.
            hotel_code: Filter by hotel code.
            check_in_from: Earliest check-in date (YYYY-MM-DD).
            check_in_to: Latest check-in date (YYYY-MM-DD).
            created_from: Earliest creation date (YYYY-MM-DD).
            created_to: Latest creation date (YYYY-MM-DD).
            from_index: Pagination start index.
            to_index: Pagination end index.

        Returns:
            List of bookings matching the filters.
        """
        bookings = list(self.config.bookings.values())

        if status and status != "ALL":
            bookings = [b for b in bookings if b.status == status]

        if destination_code:
            hotel_codes_in_dest = set()
            for h in self.config.hotels.values():
                if h.destination_code == destination_code:
                    hotel_codes_in_dest.add(h.hotel_code)
            bookings = [b for b in bookings if b.hotel_code in hotel_codes_in_dest]

        if hotel_code is not None:
            bookings = [b for b in bookings if b.hotel_code == hotel_code]

        if check_in_from:
            bookings = [b for b in bookings if b.check_in >= check_in_from]
        if check_in_to:
            bookings = [b for b in bookings if b.check_in <= check_in_to]
        if created_from:
            bookings = [b for b in bookings if b.created_at[:10] >= created_from]
        if created_to:
            bookings = [b for b in bookings if b.created_at[:10] <= created_to]

        bookings.sort(key=lambda b: b.created_at, reverse=True)

        total = len(bookings)
        start = max(0, from_index - 1)
        end = min(total, to_index)
        page = bookings[start:end]

        return {
            "bookings": [b.model_dump() for b in page],
            "total": total,
            "from": from_index,
            "to": to_index,
        }

    @tool
    def modify_booking(
        self,
        booking_reference: str = None,
        mode: str = None,
        changes: dict = None,
    ) -> dict:
        """Modifies a confirmed booking. In SIMULATION mode, previews cost changes without applying.

        Args:
            booking_reference: Booking reference or UUID.
            mode: SIMULATION or UPDATE.
            changes: Changes to apply.

        Returns:
            Simulation preview or updated booking details.
        """
        if not booking_reference or not mode or not changes:
            return {"error": "booking_reference, mode, and changes are required"}

        if mode not in ("SIMULATION", "UPDATE"):
            return {"error": "mode must be SIMULATION or UPDATE"}

        booking = self._find_booking(booking_reference)
        if not booking:
            return {"error": "Booking not found"}

        if booking.status != "CONFIRMED":
            return {"error": "Only CONFIRMED bookings can be modified"}

        if not booking.modification_policies.get("modification", True):
            return {"error": "Modifications are not allowed for this booking (NRF rate)"}

        days_until = self._days_until(booking.check_in)
        if days_until < 1:
            return {"error": "Modifications must be made at least 24 hours before check-in"}

        original_rooms = self._find_booked_rooms_by_booking(booking.booking_id)
        if not original_rooms:
            return {"error": "No rooms found in booking"}

        first_room = original_rooms[0]
        rate_plan = None
        for rp in self.config.rate_plans.values():
            if rp.hotel_code == booking.hotel_code and rp.room_code == first_room.room_code:
                rate_plan = rp
                break

        if not rate_plan:
            return {"error": "Rate plan not found"}

        if rate_plan.rate_class == "NRF":
            return {"error": "NRF rate bookings cannot be modified"}

        new_holder = changes.get("holder")
        new_remark = changes.get("remark")
        new_client_reference = changes.get("client_reference")
        new_check_in = changes.get("check_in")
        new_check_out = changes.get("check_out")
        new_board_code = changes.get("board_code")
        rooms_to_add = changes.get("rooms_to_add")
        rooms_to_remove = changes.get("rooms_to_remove")
        updated_guests = changes.get("updated_guests")

        if new_client_reference:
            if len(new_client_reference) > 20:
                return {"error": "client_reference must be at most 20 characters"}
            if not new_client_reference.isalnum():
                return {"error": "client_reference must be alphanumeric"}

        if new_remark and len(new_remark) > 2000:
            return {"error": "remark must be at most 2000 characters"}

        current_nights = self._days_between(booking.check_in, booking.check_out)
        check_in_final = new_check_in or booking.check_in
        check_out_final = new_check_out or booking.check_out

        if new_check_in or new_check_out:
            new_nights = self._days_between(check_in_final, check_out_final)
            if new_nights < rate_plan.min_stay_nights:
                return {"error": f"Minimum stay is {rate_plan.min_stay_nights} nights"}
            if new_nights > rate_plan.max_stay_nights:
                return {"error": f"Maximum stay is {rate_plan.max_stay_nights} nights"}

            board_code_final = new_board_code or first_room.board_code

            rp_for_new = None
            for rp in self.config.rate_plans.values():
                if rp.hotel_code == booking.hotel_code and rp.room_code == first_room.room_code and rp.board_code == board_code_final:
                    if not rp.stop_sale and rp.allotment >= len(original_rooms):
                        rp_for_new = rp
                        break

            if not rp_for_new:
                return {"error": "Rate plan not available for the requested changes"}

            new_total_net = self._compute_offer_price(rp_for_new, new_nights, len(original_rooms))
            new_taxes = self._compute_taxes(new_total_net)
            new_total_gross = self._compute_gross(new_total_net, new_taxes)

            if mode == "SIMULATION":
                return {
                    "mode": "SIMULATION",
                    "current_total_gross": booking.total_gross,
                    "new_total_gross": new_total_gross,
                    "difference": round(new_total_gross - booking.total_gross, 2),
                    "changes": changes,
                }

            booking.check_in = check_in_final
            booking.check_out = check_out_final
            booking.total_net = new_total_net
            booking.total_gross = new_total_gross

        if new_board_code and not new_check_in and not new_check_out:
            rp_for_board = None
            for rp in self.config.rate_plans.values():
                if rp.hotel_code == booking.hotel_code and rp.room_code == first_room.room_code and rp.board_code == new_board_code:
                    if not rp.stop_sale and rp.allotment >= len(original_rooms):
                        rp_for_board = rp
                        break
            if not rp_for_board:
                return {"error": "Rate plan not available for the requested board change"}

            new_total_net = self._compute_offer_price(rp_for_board, current_nights, len(original_rooms))
            new_taxes = self._compute_taxes(new_total_net)
            new_total_gross = self._compute_gross(new_total_net, new_taxes)

            if mode == "SIMULATION":
                return {
                    "mode": "SIMULATION",
                    "current_total_gross": booking.total_gross,
                    "new_total_gross": new_total_gross,
                    "difference": round(new_total_gross - booking.total_gross, 2),
                    "changes": changes,
                }

            booking.total_net = new_total_net
            booking.total_gross = new_total_gross

        if new_holder:
            booking.holder_first_name = new_holder.get("first_name", booking.holder_first_name)
            booking.holder_last_name = new_holder.get("last_name", booking.holder_last_name)

        if new_remark is not None:
            booking.remark = new_remark
        if new_client_reference is not None:
            booking.client_reference = new_client_reference

        if rooms_to_remove:
            rooms_to_keep = [r for r in original_rooms if r.room_id not in rooms_to_remove]
            if not rooms_to_keep:
                return {"error": "Cannot remove all rooms; use cancel_booking instead"}

            for r in rooms_to_keep:
                if r.adults == 0 and r.children == 0:
                    return {"error": f"Cannot remove room {r.room_id}: remaining rooms must have occupants"}

            if mode == "UPDATE":
                for r in original_rooms:
                    if r.room_id in rooms_to_remove:
                        r.status = "CANCELLED"
                removed_count = len(rooms_to_remove)
                if rate_plan:
                    rate_plan.allotment += removed_count

        if rooms_to_add:
            for add_room in rooms_to_add:
                room_type_obj = self._find_room_type(first_room.room_code)
                if not room_type_obj or not room_type_obj.is_active:
                    return {"error": "Room type not available"}

                if rate_plan.allotment < 1:
                    return {"error": "Insufficient allotment for additional room"}

                if mode == "UPDATE":
                    new_room_id = add_room.get("room_id", max(r.room_id for r in original_rooms) + 1 if original_rooms else 1)
                    guests_data = add_room.get("guests", [])
                    guests_models = []
                    for g in guests_data:
                        guest = Guest(
                            guest_id=self._generate_id(),
                            first_name=g.get("first_name", ""),
                            last_name=g.get("last_name", ""),
                            guest_type=g.get("type", "AD"),
                            age=g.get("age"),
                        )
                        guests_models.append(guest)

                    board_name = ""
                    bt = self._find_board_type(new_board_code or first_room.board_code)
                    if bt:
                        board_name = bt.name

                    per_room_net = round(booking.total_net / (len(original_rooms) + len(rooms_to_add)) * len(rooms_to_add), 2)

                    new_booked_room = BookedRoom(
                        booked_room_id=self._generate_id(),
                        booking_id=booking.booking_id,
                        room_id=new_room_id,
                        room_code=first_room.room_code,
                        room_name=first_room.room_name,
                        board_code=new_board_code or first_room.board_code,
                        board_name=board_name,
                        status="CONFIRMED",
                        adults=sum(1 for g in guests_data if g.get("type") == "AD"),
                        children=sum(1 for g in guests_data if g.get("type") == "CH"),
                        rate_key=first_room.rate_key,
                        rate_class=rate_plan.rate_class,
                        net=per_room_net,
                        payment_type=rate_plan.payment_type,
                        cancellation_policies=first_room.cancellation_policies,
                        guests=guests_models,
                    )
                    self.config.booked_rooms[new_booked_room.booked_room_id] = new_booked_room
                    rate_plan.allotment -= 1

        if mode == "SIMULATION":
            return {
                "mode": "SIMULATION",
                "current_total_gross": booking.total_gross,
                "new_total_gross": booking.total_gross,
                "difference": 0.0,
                "changes": changes,
            }

        rooms = self._find_booked_rooms_by_booking(booking.booking_id)
        return {
            "booking": booking.model_dump(),
            "booked_rooms": [r.model_dump() for r in rooms],
        }

    @tool
    def cancel_booking(
        self,
        booking_reference: str = None,
        flag: str = None,
        room_ids: Optional[List[int]] = None,
    ) -> dict:
        """Cancels a booking or performs a partial cancellation of specific rooms.

        Args:
            booking_reference: Booking reference or UUID.
            flag: SIMULATION or CANCELLATION.
            room_ids: List of room_ids for partial cancellation (optional).

        Returns:
            CancellationQuote with penalty details or confirmation of cancellation.
        """
        if not booking_reference or not flag:
            return {"error": "booking_reference and flag are required"}

        if flag not in ("SIMULATION", "CANCELLATION"):
            return {"error": "flag must be SIMULATION or CANCELLATION"}

        booking = self._find_booking(booking_reference)
        if not booking:
            return {"error": "Booking not found"}

        if booking.status == "CANCELLED":
            return {"error": "Booking is already cancelled"}

        if not booking.modification_policies.get("cancellation", True):
            return {"error": "Cancellation is not allowed for this booking (NRF rate)"}

        days_until = self._days_until(booking.check_in)
        if days_until < 1:
            return {"error": "Cancellation must be made at least 24 hours before check-in"}

        penalty_info = self._calculate_penalty(booking, room_ids)

        rooms = self._find_booked_rooms_by_booking(booking.booking_id)
        if room_ids:
            affected_rooms = [r for r in rooms if r.room_id in room_ids]
        else:
            affected_rooms = rooms

        if not affected_rooms:
            return {"error": "No rooms to cancel"}

        if room_ids:
            remaining = [r for r in rooms if r.room_id not in room_ids]
            if remaining:
                for r in remaining:
                    if r.adults == 0 and r.children == 0:
                        return {"error": f"Remaining room {r.room_id} has no occupants after partial cancellation"}

        quote_id = self._generate_id()
        expires = self._now() + timedelta(minutes=15)
        expires_str = expires.isoformat()

        quote = CancellationQuote(
            quote_id=quote_id,
            booking_id=booking.booking_id,
            is_simulation=(flag == "SIMULATION"),
            cancellation_policy_applied=penalty_info["policy_applied"],
            penalty_amount=penalty_info["penalty_amount"],
            refund_amount=penalty_info["refund_amount"],
            total_booking_value=booking.total_gross,
            expires_at=expires_str,
            cancellation_fee_breakdown=penalty_info["breakdown"],
        )

        self.config.cancellation_quotes[quote_id] = quote

        if flag == "SIMULATION":
            return {
                "quote": quote.model_dump(),
                "is_simulation": True,
            }

        # CANCELLATION mode
        if room_ids:
            for room in affected_rooms:
                room.status = "CANCELLED"
                for rp in self.config.rate_plans.values():
                    if rp.hotel_code == booking.hotel_code and rp.room_code == room.room_code:
                        rp.allotment += 1
                        break

            all_cancelled = all(r.status == "CANCELLED" for r in self._find_booked_rooms_by_booking(booking.booking_id))
            if all_cancelled:
                booking.status = "CANCELLED"
                booking.cancellation_reference = f"CNL-{self._generate_id()[:8].upper()}"
        else:
            booking.status = "CANCELLED"
            booking.cancellation_reference = f"CNL-{self._generate_id()[:8].upper()}"
            for room in affected_rooms:
                room.status = "CANCELLED"
                for rp in self.config.rate_plans.values():
                    if rp.hotel_code == booking.hotel_code and rp.room_code == room.room_code:
                        rp.allotment += 1
                        break

        return {
            "quote": quote.model_dump(),
            "booking": booking.model_dump(),
            "is_simulation": False,
        }

    @tool
    def get_supplier_confirmation(self, booking_reference: str = None) -> dict:
        """Retrieves supplier/hotel confirmation codes for booked rooms.

        Args:
            booking_reference: Booking reference or UUID.

        Returns:
            Current status of each room's supplier_reference.
        """
        if not booking_reference:
            return {"error": "booking_reference is required"}

        booking = self._find_booking(booking_reference)
        if not booking:
            return {"error": "Booking not found"}

        rooms = self._find_booked_rooms_by_booking(booking.booking_id)

        delay_seconds = self.config.supplier_delays.get(booking.booking_id, 0)

        created = datetime.fromisoformat(booking.created_at)
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        now = self._now()
        elapsed = (now - created).total_seconds()

        results = []
        all_confirmed = True
        for room in rooms:
            if room.supplier_reference is None:
                if elapsed >= delay_seconds:
                    ref = f"SUP-{booking.booking_id[:8].upper()}-{room.room_id:03d}"
                    room.supplier_reference = ref
                    results.append({
                        "room_id": room.room_id,
                        "supplier_reference": ref,
                        "status": "CONFIRMED",
                    })
                else:
                    all_confirmed = False
                    results.append({
                        "room_id": room.room_id,
                        "supplier_reference": None,
                        "status": "PENDING",
                        "estimated_seconds_remaining": max(0, delay_seconds - int(elapsed)),
                    })
            else:
                results.append({
                    "room_id": room.room_id,
                    "supplier_reference": room.supplier_reference,
                    "status": "CONFIRMED",
                })

        return {
            "booking_reference": booking.booking_reference,
            "all_confirmed": all_confirmed,
            "rooms": results,
        }


TOOL_CLASS = HotelBooking
