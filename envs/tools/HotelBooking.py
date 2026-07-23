"""
HotelBooking — A hotel booking platform connected to a Global Distribution System (GDS).

Supports: searching hotels and rates, checking rates, creating bookings with multiple
rooms and guests, retrieving/modifying/cancelling bookings, and supplier confirmation.
"""

from __future__ import annotations

import copy
import datetime
import hashlib
import re
import string
from typing import Any, Dict, List, Optional, Tuple, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# UUID generation (deterministic from state)
# ---------------------------------------------------------------------------

def _make_uuid(seed: str, namespace: str = "hotelbooking") -> str:
    """Deterministic UUID v4-like string from a seed value."""
    raw = hashlib.sha256(f"{namespace}:{seed}".encode()).hexdigest()
    return f"{raw[:8]}-{raw[8:12]}-4{raw[12:15]}-{raw[16:20]}-{raw[20:32]}"


def _make_booking_ref(counter: int) -> str:
    """Generate a booking reference in format XXX-YYYYYY."""
    prefix_chars = string.ascii_uppercase
    p1 = prefix_chars[counter % 26]
    p2 = prefix_chars[(counter // 26) % 26]
    p3 = prefix_chars[(counter // 676) % 26]
    num = (counter * 997 + 12345) % 1000000
    return f"{p1}{p2}{p3}-{num:06d}"


def _compute_nights(check_in: str, check_out: str) -> int:
    """Compute number of nights between check-in and check-out."""
    ci = datetime.date.fromisoformat(check_in)
    co = datetime.date.fromisoformat(check_out)
    return (co - ci).days


def _days_between_today(now: str, target_date: str) -> int:
    """Number of days between current date string and target date string."""
    today = datetime.date.fromisoformat(now[:10])
    target = datetime.date.fromisoformat(target_date)
    return (target - today).days


def _room_type_key(hotel_code: int, room_code: str) -> str:
    """Create a compound key for room types."""
    return f"{hotel_code}:{room_code}"


def _is_expired(expires_at: str, current_time: str) -> bool:
    """Check if an ISO-8601 timestamp has expired."""
    return expires_at <= current_time


def _add_minutes(iso_time: str, minutes: int) -> str:
    """Add minutes to an ISO-8601 datetime string."""
    dt = datetime.datetime.fromisoformat(iso_time)
    dt += datetime.timedelta(minutes=minutes)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _day_of_week(date_str: str) -> int:
    """Return day of week as int: Monday=0 ... Sunday=6."""
    return datetime.date.fromisoformat(date_str).weekday()


def _effective_occupancy(children: int, child_ages: Optional[List[int]]) -> float:
    """Compute effective occupancy: children 0-2 count as 0.5, 3+ count as 1."""
    if children == 0 or not child_ages:
        return float(children)
    total = 0.0
    for age in child_ages[:children]:
        if age <= 2:
            total += 0.5
        else:
            total += 1.0
    return total


def _is_in_season(seasonal_calendar: List[Dict[str, Any]], check_in: str, check_out: str) -> Optional[int]:
    """Check if any part of the stay falls in a seasonal peak period.
    Returns the min_stay requirement if so, else None.
    """
    ci = datetime.date.fromisoformat(check_in)
    co = datetime.date.fromisoformat(check_out)
    for period in seasonal_calendar:
        ps = datetime.date.fromisoformat(period["period_start"])
        pe = datetime.date.fromisoformat(period["period_end"])
        if ci < pe and co > ps:
            return period["min_stay"]
    return None


# ---------------------------------------------------------------------------
# DATABASE SCHEMA — Pydantic v2 models
# ---------------------------------------------------------------------------

class Destination(BaseModel):
    destination_code: str = Field(..., pattern=r'^[A-Z]{3}$', description="3-letter destination code")
    destination_name: str = Field(..., description="Human-readable name")
    country_code: str = Field(..., pattern=r'^[A-Z]{2}$', description="ISO 3166-1 alpha-2")
    timezone: str = Field(default="Europe/Madrid", description="IANA timezone identifier")


class Hotel(BaseModel):
    hotel_code: int = Field(..., ge=0, description="Internal hotel identifier")
    name: str = Field(..., description="Full hotel name")
    destination_code: str = Field(..., description="FK to Destination")
    zone_code: int = Field(default=0, description="Area/zone code")
    zone_name: str = Field(default="", description="Zone name")
    category_code: str = Field(default="4EST", description="Star rating code")
    category_name: str = Field(default="4 STARS", description="Category name")
    latitude: float = Field(default=0.0, description="Decimal latitude")
    longitude: float = Field(default=0.0, description="Decimal longitude")
    currency: str = Field(default="EUR", description="ISO 4217 currency")
    is_active: bool = Field(default=True, description="Whether sellable")
    min_rate: Optional[float] = Field(default=None, description="Minimum available rate")
    max_rate: Optional[float] = Field(default=None, description="Maximum available rate")


class RoomType(BaseModel):
    room_code: str = Field(..., description="Room type code (e.g., DBT.ST)")
    hotel_code: int = Field(..., ge=0, description="FK to Hotel")
    name: str = Field(..., description="Description of the room")
    max_adults: int = Field(default=2, ge=0, description="Max adults")
    max_children: int = Field(default=1, ge=0, description="Max children")
    max_total_occupancy: int = Field(default=3, ge=0, description="Total person limit")
    is_active: bool = Field(default=True, description="Whether sellable")


class BoardType(BaseModel):
    board_code: str = Field(..., description="Meal plan code (RO, BB, HB, FB, AI, SC)")
    name: str = Field(..., description="Full name")
    description: str = Field(default="", description="What's included")


class CancellationPolicy(BaseModel):
    cancellation_policy_id: str = Field(..., description="UUID")
    rate_plan_id: str = Field(..., description="FK to RatePlan")
    penalty_percent: float = Field(..., ge=0, le=100, description="Penalty percentage")
    from_days_before_checkin: int = Field(..., description="Days before check-in this tier applies")


class RatePlan(BaseModel):
    rate_plan_id: str = Field(..., description="UUID")
    hotel_code: int = Field(..., ge=0, description="FK to Hotel")
    room_code: str = Field(..., description="FK to RoomType")
    board_code: str = Field(..., description="FK to BoardType")
    rate_class: str = Field(default="NOR", pattern=r'^(NOR|NRF|PAQ)$', description="NOR/NRF/PAQ")
    rate_type: str = Field(default="BOOKABLE", pattern=r'^(BOOKABLE|RECHECK)$', description="BOOKABLE/RECHECK")
    base_net_price: float = Field(..., ge=0, description="Base nightly net price")
    currency: str = Field(default="EUR", description="ISO 4217")
    allotment: int = Field(default=0, ge=0, description="Room inventory")
    payment_type: str = Field(default="AT_WEB", pattern=r'^(AT_WEB|AT_HOTEL)$', description="Payment method")
    is_packaging: bool = Field(default=False, description="Package/promotional rate")
    advance_purchase_min_days: int = Field(default=0, ge=0, description="Min days before check-in to book")
    advance_purchase_max_days: int = Field(default=365, ge=0, description="Max days before check-in")
    min_stay_nights: int = Field(default=1, ge=1, description="Minimum stay")
    max_stay_nights: int = Field(default=90, ge=1, description="Maximum stay")
    closed_on_arrival: bool = Field(default=False, description="Block arrivals")
    closed_on_departure: bool = Field(default=False, description="Block departures")
    stop_sale: bool = Field(default=False, description="Sales suspended")


class Guest(BaseModel):
    guest_id: str = Field(..., description="UUID")
    first_name: str = Field(..., description="First name")
    last_name: str = Field(..., description="Last name")
    guest_type: str = Field(..., pattern=r'^(AD|CH)$', description="AD or CH")
    age: Optional[int] = Field(default=None, ge=0, le=120, description="Age (required for CH)")
    email: Optional[str] = Field(default=None, description="Email")
    phone: Optional[str] = Field(default=None, description="Phone")


class RateOffer(BaseModel):
    offer_id: str = Field(..., description="UUID")
    rate_plan_id: str = Field(..., description="FK to RatePlan")
    hotel_code: int = Field(..., ge=0, description="Hotel code")
    room_code: str = Field(..., description="Room type code")
    board_code: str = Field(..., description="Board type code")
    check_in: str = Field(..., description="YYYY-MM-DD")
    check_out: str = Field(..., description="YYYY-MM-DD")
    nights: int = Field(..., ge=1, description="Length of stay")
    num_rooms: int = Field(..., ge=1, description="Number of rooms")
    adults: int = Field(..., ge=1, description="Adults per room")
    children: int = Field(default=0, ge=0, description="Children per room")
    child_ages: Optional[List[int]] = Field(default=None, description="Child ages")
    total_net: float = Field(..., ge=0, description="Total net price")
    total_taxes: float = Field(default=0.0, ge=0, description="Total taxes")
    total_gross: float = Field(..., ge=0, description="Total gross price")
    currency: str = Field(default="EUR", description="Currency")
    rate_key: str = Field(..., description="Compound key for booking")
    allotment_available: int = Field(..., ge=0, description="Rooms still available")
    cancellation_policies: List[Dict[str, Any]] = Field(default=[], description="Penalty tiers")
    expires_at: str = Field(..., description="ISO 8601 expiry")
    is_recheck: bool = Field(default=False, description="True if RECHECK rate")


class BookedRoom(BaseModel):
    booked_room_id: str = Field(..., description="UUID")
    booking_id: str = Field(..., description="FK to Booking")
    room_id: int = Field(..., ge=1, description="Sequential room number")
    room_code: str = Field(..., description="Room type code")
    room_name: str = Field(default="", description="Room description")
    board_code: str = Field(..., description="Board code")
    board_name: str = Field(default="", description="Board name")
    status: str = Field(default="CONFIRMED", pattern=r'^(CONFIRMED|CANCELLED)$', description="Room status")
    adults: int = Field(..., ge=1, description="Adults in room")
    children: int = Field(default=0, ge=0, description="Children in room")
    supplier_reference: Optional[str] = Field(default=None, description="Hotel confirmation")
    rate_key: str = Field(..., description="Rate key used")
    rate_class: str = Field(default="NOR", description="Rate class")
    net: float = Field(..., ge=0, description="Net price for room")
    selling_rate: Optional[float] = Field(default=None, description="Selling rate")
    payment_type: str = Field(default="AT_WEB", description="Payment method")
    cancellation_policies: List[Dict[str, Any]] = Field(default=[], description="Penalty tiers")
    guests: List[Guest] = Field(default=[], description="Guests in this room")


class Booking(BaseModel):
    booking_id: str = Field(..., description="UUID")
    booking_reference: str = Field(..., description="XXX-YYYYYY format")
    status: str = Field(default="CONFIRMED", pattern=r'^(CONFIRMED|CANCELLED|PRE_CONFIRMED)$', description="Booking status")
    holder_first_name: str = Field(..., description="Holder first name")
    holder_last_name: str = Field(..., description="Holder last name")
    client_reference: Optional[str] = Field(default=None, description="External reference")
    remark: Optional[str] = Field(default=None, description="Remark")
    hotel_code: int = Field(..., ge=0, description="Hotel code")
    check_in: str = Field(..., description="YYYY-MM-DD")
    check_out: str = Field(..., description="YYYY-MM-DD")
    total_net: float = Field(..., ge=0, description="Total net")
    total_gross: float = Field(..., ge=0, description="Total gross")
    currency: str = Field(default="EUR", description="Currency")
    pending_amount: float = Field(default=0.0, ge=0, description="Amount pending")
    created_at: str = Field(..., description="ISO 8601 creation time")
    modification_policies: Dict[str, bool] = Field(default={"cancellation": True, "modification": True}, description="Policies")
    cancellation_reference: Optional[str] = Field(default=None, description="Cancellation ref")
    rooms: List[BookedRoom] = Field(default=[], description="Booked rooms")


class CancellationQuote(BaseModel):
    quote_id: str = Field(..., description="UUID")
    booking_id: str = Field(..., description="FK to Booking")
    is_simulation: bool = Field(default=True, description="True if simulation")
    cancellation_policy_applied: str = Field(default="", description="Description")
    penalty_amount: float = Field(..., ge=0, description="Total penalty")
    refund_amount: float = Field(..., ge=0, description="Refund amount")
    total_booking_value: float = Field(..., ge=0, description="Original total")
    expires_at: str = Field(..., description="ISO 8601 expiry")
    cancellation_fee_breakdown: List[Dict[str, Any]] = Field(default=[], description="Per-room details")


# ---------------------------------------------------------------------------
# Main scenario model — holds ALL state
# ---------------------------------------------------------------------------

class HotelBookingScenario(BaseModel):
    """Top-level scenario model holding the complete hotel booking state."""
    current_time: str = Field(
        default="2024-06-15T10:00:00Z",
        description="ISO 8601 current time"
    )

    # --- Reference data ---
    destinations: Dict[str, Destination] = Field(default={}, description="Destinations by code")
    hotels: Dict[int, Hotel] = Field(default={}, description="Hotels by code")
    room_types: Dict[str, RoomType] = Field(default={}, description="Room types by key 'hotel:room'")
    board_types: Dict[str, BoardType] = Field(default={}, description="Board types by code")
    rate_plans: Dict[str, RatePlan] = Field(default={}, description="Rate plans by ID")
    cancellation_policies: List[CancellationPolicy] = Field(default=[], description="Cancellation policy tiers")
    seasonal_calendar: List[Dict[str, Any]] = Field(default=[], description="Peak season periods")

    # --- Runtime state ---
    offers: Dict[str, RateOffer] = Field(default={}, description="Active rate offers by offer_id")
    bookings: Dict[str, Booking] = Field(default={}, description="Bookings by booking_id")
    bookings_by_ref: Dict[str, str] = Field(default={}, description="Reference -> booking_id mapping")

    # --- Counters for deterministic ID generation ---
    offer_counter: int = Field(default=0, ge=0, description="Counter for offer ID generation")
    booking_counter: int = Field(default=0, ge=0, description="Counter for booking ID generation")
    cancellation_counter: int = Field(default=0, ge=0, description="Counter for cancellation quote ID")
    guest_counter: int = Field(default=0, ge=0, description="Counter for guest ID generation")
    room_counter: int = Field(default=0, ge=0, description="Counter for booked room ID generation")

    # --- Supplier confirmation simulation ---
    booking_creation_times: Dict[str, str] = Field(default={}, description="Booking ID -> creation time map")
    supplier_delays: Dict[str, int] = Field(default={}, description="Booking ID -> simulated delay seconds")


# ---------------------------------------------------------------------------
# Helper: pre-populate reference data
# ---------------------------------------------------------------------------

def _build_default_config() -> Dict[str, Any]:
    """Build the default configuration dict with all reference data."""
    config: Dict[str, Any] = {}

    # Destinations
    config["destinations"] = {
        "PMI": {"destination_code": "PMI", "destination_name": "Majorca", "country_code": "ES", "timezone": "Europe/Madrid"},
        "LON": {"destination_code": "LON", "destination_name": "London", "country_code": "GB", "timezone": "Europe/London"},
        "NYC": {"destination_code": "NYC", "destination_name": "New York City", "country_code": "US", "timezone": "America/New_York"},
        "PAR": {"destination_code": "PAR", "destination_name": "Paris", "country_code": "FR", "timezone": "Europe/Paris"},
        "ROM": {"destination_code": "ROM", "destination_name": "Rome", "country_code": "IT", "timezone": "Europe/Rome"},
        "BCN": {"destination_code": "BCN", "destination_name": "Barcelona", "country_code": "ES", "timezone": "Europe/Madrid"},
        "DXB": {"destination_code": "DXB", "destination_name": "Dubai", "country_code": "AE", "timezone": "Asia/Dubai"},
        "HKG": {"destination_code": "HKG", "destination_name": "Hong Kong", "country_code": "HK", "timezone": "Asia/Hong_Kong"},
        "SYD": {"destination_code": "SYD", "destination_name": "Sydney", "country_code": "AU", "timezone": "Australia/Sydney"},
        "TOK": {"destination_code": "TOK", "destination_name": "Tokyo", "country_code": "JP", "timezone": "Asia/Tokyo"},
    }

    # Hotels
    config["hotels"] = {
        297: {"hotel_code": 297, "name": "Occidental Playa de Palma", "destination_code": "PMI", "zone_code": 1, "zone_name": "Playa de Palma", "category_code": "4EST", "category_name": "4 STARS", "latitude": 39.516336, "longitude": 2.749349, "currency": "EUR", "is_active": True},
        265: {"hotel_code": 265, "name": "HM Jaime III", "destination_code": "PMI", "zone_code": 2, "zone_name": "Palma", "category_code": "4EST", "category_name": "4 STARS", "latitude": 39.57301, "longitude": 2.642626, "currency": "EUR", "is_active": True},
        264: {"hotel_code": 264, "name": "Hesperia Mallorca Villamil", "destination_code": "PMI", "zone_code": 3, "zone_name": "Peguera", "category_code": "5EST", "category_name": "5 STARS", "latitude": 39.537535, "longitude": 2.453104, "currency": "EUR", "is_active": True},
        77:  {"hotel_code": 77, "name": "Barcelo Illetas Albatros", "destination_code": "PMI", "zone_code": 4, "zone_name": "Illetes", "category_code": "4EST", "category_name": "4 STARS", "latitude": 39.542286, "longitude": 2.595543, "currency": "EUR", "is_active": True},
        101: {"hotel_code": 101, "name": "The Grand Hotel", "destination_code": "LON", "zone_code": 1, "zone_name": "Westminster", "category_code": "5EST", "category_name": "5 STARS", "latitude": 51.5074, "longitude": -0.1278, "currency": "GBP", "is_active": True},
        102: {"hotel_code": 102, "name": "Budget Stay London", "destination_code": "LON", "zone_code": 2, "zone_name": "Kensington", "category_code": "3EST", "category_name": "3 STARS", "latitude": 51.5014, "longitude": -0.1904, "currency": "GBP", "is_active": True},
        201: {"hotel_code": 201, "name": "Hotel du Centre", "destination_code": "PAR", "zone_code": 1, "zone_name": "Le Marais", "category_code": "4EST", "category_name": "4 STARS", "latitude": 48.8566, "longitude": 2.3522, "currency": "EUR", "is_active": True},
        202: {"hotel_code": 202, "name": "Parisian Boutique", "destination_code": "PAR", "zone_code": 2, "zone_name": "Montmartre", "category_code": "4EST", "category_name": "4 STARS", "latitude": 48.8867, "longitude": 2.3431, "currency": "EUR", "is_active": True},
        301: {"hotel_code": 301, "name": "Colosseum View", "destination_code": "ROM", "zone_code": 1, "zone_name": "Centro Storico", "category_code": "4EST", "category_name": "4 STARS", "latitude": 41.8902, "longitude": 12.4922, "currency": "EUR", "is_active": True},
        302: {"hotel_code": 302, "name": "Trastevere Inn", "destination_code": "ROM", "zone_code": 2, "zone_name": "Trastevere", "category_code": "3EST", "category_name": "3 STARS", "latitude": 41.8851, "longitude": 12.4696, "currency": "EUR", "is_active": True},
        401: {"hotel_code": 401, "name": "Barcelona Beach", "destination_code": "BCN", "zone_code": 1, "zone_name": "Barceloneta", "category_code": "4EST", "category_name": "4 STARS", "latitude": 41.3874, "longitude": 2.1686, "currency": "EUR", "is_active": True},
        402: {"hotel_code": 402, "name": "Gothic Quarter Hostel", "destination_code": "BCN", "zone_code": 2, "zone_name": "Gothic Quarter", "category_code": "2EST", "category_name": "2 STARS", "latitude": 41.3833, "longitude": 2.1765, "currency": "EUR", "is_active": True},
    }

    # Room Types
    config["room_types"] = {}
    room_types_data = [
        # (code, hotel_code, name, max_adults, max_children, max_total)
        ("DBT.ST", 297, "Double or Twin STANDARD", 2, 1, 3),
        ("DBT.SU", 297, "Double or Twin SUPERIOR", 2, 2, 3),
        ("DBT.SU-VM", 297, "Double or Twin SUPERIOR FRONT SEA VIEW", 2, 1, 3),
        ("DBT.SS", 297, "Double or Twin SIDE SEA VIEW", 2, 1, 3),
        ("JSU.C2", 297, "JUNIOR SUITE CAPACITY 2", 2, 1, 3),
        ("JSU.WV", 297, "JUNIOR SUITE WITH VIEWS", 2, 2, 4),
        ("SUI.WV", 297, "SUITE WITH VIEWS", 2, 2, 4),
        ("DBL.SU", 297, "DOUBLE SUPERIOR", 2, 1, 3),
        ("DBL.PI-1", 297, "DOUBLE PREMIUM WITH VIEW", 2, 2, 4),
        ("APT.C2", 297, "APARTMENT CAPACITY 2", 2, 2, 4),
        # Hotel 265
        ("DBT.ST", 265, "Double or Twin STANDARD", 2, 1, 3),
        # Hotel 264
        ("DBL.SU", 264, "DOUBLE SUPERIOR", 2, 1, 3),
        # Hotel 77
        ("DBT.SU", 77, "Double or Twin SUPERIOR", 2, 2, 3),
    ]
    for rc, hc, nm, ma, mc, mt in room_types_data:
        key = _room_type_key(hc, rc)
        config["room_types"][key] = {
            "room_code": rc,
            "hotel_code": hc,
            "name": nm,
            "max_adults": ma,
            "max_children": mc,
            "max_total_occupancy": mt,
            "is_active": True,
        }

    # Board Types
    config["board_types"] = {
        "RO": {"board_code": "RO", "name": "Room Only", "description": "No meals included"},
        "BB": {"board_code": "BB", "name": "Bed & Breakfast", "description": "Breakfast included daily"},
        "HB": {"board_code": "HB", "name": "Half Board", "description": "Breakfast and dinner included"},
        "FB": {"board_code": "FB", "name": "Full Board", "description": "Breakfast, lunch, and dinner included"},
        "AI": {"board_code": "AI", "name": "All Inclusive", "description": "All meals and selected drinks included"},
        "SC": {"board_code": "SC", "name": "Self Catering", "description": "No meals, kitchenette in room"},
    }

    # Rate Plans — build IDs deterministically
    rate_plans_data = [
        # (hotel_code, room_code, board_code, class, type, base_price, allotment, min_stay, payment, rate_type, packaging)
        (297, "DBT.ST", "HB", "NRF", "BOOKABLE", 137.62, 96, 1, "AT_WEB", "BOOKABLE", False),
        (297, "DBT.ST", "BB", "NOR", "BOOKABLE", 146.19, 96, 1, "AT_WEB", "BOOKABLE", False),
        (297, "DBT.ST", "HB", "NOR", "BOOKABLE", 152.91, 96, 1, "AT_WEB", "BOOKABLE", False),
        (297, "DBT.ST", "AI", "NRF", "BOOKABLE", 184.50, 96, 2, "AT_WEB", "BOOKABLE", False),
        (297, "DBT.ST", "AI", "NOR", "BOOKABLE", 205.00, 96, 2, "AT_WEB", "BOOKABLE", False),
        (297, "DBT.SU", "HB", "NRF", "BOOKABLE", 155.76, 20, 2, "AT_WEB", "BOOKABLE", False),
        (297, "DBT.SU", "BB", "NOR", "BOOKABLE", 166.35, 20, 1, "AT_WEB", "BOOKABLE", False),
        (297, "JSU.C2", "HB", "NRF", "BOOKABLE", 166.35, 20, 2, "AT_WEB", "BOOKABLE", False),
        (297, "JSU.C2", "BB", "NOR", "BOOKABLE", 178.12, 20, 1, "AT_WEB", "BOOKABLE", False),
        (297, "APT.C2", "HB", "NRF", "BOOKABLE", 155.76, 28, 3, "AT_WEB", "BOOKABLE", False),
        (265, "DBT.ST", "BB", "NOR", "BOOKABLE", 165.82, 27, 1, "AT_WEB", "BOOKABLE", False),
        (264, "DBL.SU", "BB", "NOR", "BOOKABLE", 200.03, 34, 1, "AT_WEB", "BOOKABLE", False),
        (264, "DBL.SU", "HB", "NOR", "BOOKABLE", 263.19, 35, 1, "AT_WEB", "BOOKABLE", False),
        (77, "DBT.SU", "BB", "NOR", "BOOKABLE", 176.43, 59, 1, "AT_WEB", "BOOKABLE", False),
        (77, "DBT.SU", "HB", "NOR", "BOOKABLE", 212.56, 59, 1, "AT_WEB", "BOOKABLE", False),
        # RECHECK rate plans
        (297, "DBT.SS", "BB", "NOR", "RECHECK", 140.00, 10, 1, "AT_WEB", "RECHECK", False),
        (297, "DBT.SS", "HB", "NOR", "RECHECK", 155.00, 10, 1, "AT_WEB", "RECHECK", False),
    ]

    config["rate_plans"] = {}
    for rp_data in rate_plans_data:
        hc, rc, bc, rcls, rtyp, price, allot, mstay, pay, ratetyp, pkging = rp_data
        rp_id = _make_uuid(f"rp:{hc}:{rc}:{bc}:{rcls}:{price}")
        config["rate_plans"][rp_id] = {
            "rate_plan_id": rp_id,
            "hotel_code": hc,
            "room_code": rc,
            "board_code": bc,
            "rate_class": rcls,
            "rate_type": ratetyp,
            "base_net_price": price,
            "currency": "EUR" if hc not in (101, 102) else "GBP",
            "allotment": allot,
            "payment_type": pay,
            "is_packaging": pkging,
            "advance_purchase_min_days": 0,
            "advance_purchase_max_days": 365,
            "min_stay_nights": mstay,
            "max_stay_nights": 30,
            "closed_on_arrival": False,
            "closed_on_departure": False,
            "stop_sale": False,
        }

    # Cancellation Policies
    cancellation_data = [
        # (hotel_code, room_code, board_code, rate_class, from_days, penalty_pct)
        (297, "DBT.ST", "HB", "NRF", 14, 50),
        (297, "DBT.ST", "HB", "NRF", 0, 100),
        (297, "DBT.ST", "BB", "NOR", 7, 50),
        (297, "DBT.ST", "BB", "NOR", 1, 100),
        (297, "DBT.ST", "HB", "NOR", 14, 50),
        (297, "DBT.ST", "HB", "NOR", 1, 100),
        (297, "DBT.ST", "AI", "NRF", 0, 100),
        (297, "DBT.ST", "AI", "NOR", 14, 50),
        (297, "DBT.ST", "AI", "NOR", 1, 100),
        (297, "DBT.SU", "HB", "NRF", 0, 100),
        (297, "DBT.SU", "BB", "NOR", 7, 50),
        (297, "DBT.SU", "BB", "NOR", 1, 100),
        (297, "JSU.C2", "HB", "NRF", 0, 100),
        (297, "JSU.C2", "BB", "NOR", 7, 50),
        (297, "JSU.C2", "BB", "NOR", 1, 100),
        (297, "APT.C2", "HB", "NRF", 0, 100),
        (265, "DBT.ST", "BB", "NOR", 2, 50),
        (265, "DBT.ST", "BB", "NOR", 1, 100),
        (264, "DBL.SU", "BB", "NOR", 7, 50),
        (264, "DBL.SU", "BB", "NOR", 1, 100),
        (264, "DBL.SU", "HB", "NOR", 7, 50),
        (264, "DBL.SU", "HB", "NOR", 1, 100),
        (77, "DBT.SU", "BB", "NOR", 1, 100),
        (77, "DBT.SU", "HB", "NOR", 7, 50),
        (77, "DBT.SU", "HB", "NOR", 1, 100),
        (297, "DBT.SS", "BB", "NOR", 7, 50),
        (297, "DBT.SS", "BB", "NOR", 1, 100),
        (297, "DBT.SS", "HB", "NOR", 7, 50),
        (297, "DBT.SS", "HB", "NOR", 1, 100),
    ]

    config["cancellation_policies"] = []
    for cd in cancellation_data:
        hc, rc, bc, rcls, fdb, pp = cd
        for rp_id, rp in config["rate_plans"].items():
            if (rp["hotel_code"] == hc and rp["room_code"] == rc
                    and rp["board_code"] == bc and rp["rate_class"] == rcls):
                cp_id = _make_uuid(f"cp:{hc}:{rc}:{bc}:{rcls}:{fdb}:{pp}")
                config["cancellation_policies"].append({
                    "cancellation_policy_id": cp_id,
                    "rate_plan_id": rp_id,
                    "penalty_percent": pp,
                    "from_days_before_checkin": fdb,
                })

    # Seasonal Calendar
    config["seasonal_calendar"] = [
        {"period_start": "2025-06-01", "period_end": "2025-08-31", "min_stay": 3, "description": "Summer Peak"},
        {"period_start": "2025-12-20", "period_end": "2026-01-05", "min_stay": 3, "description": "Christmas/New Year"},
        {"period_start": "2025-03-28", "period_end": "2025-04-06", "min_stay": 2, "description": "Easter"},
        {"period_start": "2025-10-31", "period_end": "2025-11-02", "min_stay": 2, "description": "Halloween weekend"},
        {"period_start": "2026-02-13", "period_end": "2026-02-16", "min_stay": 2, "description": "Valentine's/Presidents' weekend"},
    ]

    # Set current_time to a reasonable default
    config["current_time"] = "2024-06-15T10:00:00Z"

    return config


# ---------------------------------------------------------------------------
# HotelBooking Environment Class
# ---------------------------------------------------------------------------

class HotelBooking:
    """A hotel booking platform connected to a GDS.

    Supports searching for hotels and rates, checking rates, creating bookings
    with multiple rooms and guests, managing bookings, modifying dates/board/rooms,
    cancelling with penalty calculation, and retrieving supplier confirmations.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # Build defaults, then overlay any provided config
        defaults = _build_default_config()
        merged = {}
        merged.update(defaults)
        for k, v in config.items():
            if isinstance(v, dict) and k in merged and isinstance(merged[k], dict):
                merged[k].update(v)
            else:
                merged[k] = v
        self.config = HotelBookingScenario(**merged)

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _next_offer_id(self) -> str:
        self.config.offer_counter += 1
        return _make_uuid(f"offer:{self.config.offer_counter}")

    def _next_booking_id(self) -> str:
        self.config.booking_counter += 1
        return _make_uuid(f"booking:{self.config.booking_counter}")

    def _next_cancellation_id(self) -> str:
        self.config.cancellation_counter += 1
        return _make_uuid(f"cancel:{self.config.cancellation_counter}")

    def _next_guest_id(self) -> str:
        self.config.guest_counter += 1
        return _make_uuid(f"guest:{self.config.guest_counter}")

    def _next_booked_room_id(self) -> str:
        self.config.room_counter += 1
        return _make_uuid(f"room:{self.config.room_counter}")

    def _get_hotel_category_int(self, category_code: str) -> int:
        """Extract numeric star rating from category code like '4EST'."""
        match = re.match(r'^(\d+)', category_code)
        if match:
            return int(match.group(1))
        return 0

    def _get_rate_plan_for_offer(self, offer: RateOffer) -> Optional[RatePlan]:
        """Get the RatePlan object for a given offer."""
        return self.config.rate_plans.get(offer.rate_plan_id)

    def _get_cancellation_policies_for_rate_plan(self, rate_plan_id: str) -> List[CancellationPolicy]:
        """Get cancellation policies for a rate plan, sorted by from_days descending."""
        policies = [
            cp for cp in self.config.cancellation_policies
            if cp.rate_plan_id == rate_plan_id
        ]
        policies.sort(key=lambda x: x.from_days_before_checkin, reverse=True)
        return policies

    def _compute_los_discount(self, nights: int, rate_class: str) -> float:
        """Compute length-of-stay discount factor. Returns a multiplier (e.g., 0.9 for 10% off)."""
        if rate_class == "PAQ":
            return 1.0
        if nights >= 14:
            return 0.85
        if nights >= 7:
            return 0.90
        return 1.0

    def _compute_rate_key(self, rate_plan_id: str, check_in: str, check_out: str,
                          num_rooms: int, adults: int, children: int) -> str:
        """Generate a deterministic rate key."""
        raw = f"{rate_plan_id}|{check_in}|{check_out}|{num_rooms}|{adults}|{children}"
        return hashlib.sha256(raw.encode()).hexdigest()[:32]

    def _check_minimum_stay(self, hotel: Hotel, check_in: str, check_out: str,
                            rate_plan: RatePlan) -> Optional[str]:
        """Check minimum stay rules. Returns an error string or None if valid."""
        nights = _compute_nights(check_in, check_out)

        if nights < rate_plan.min_stay_nights:
            return f"Minimum stay for this rate plan is {rate_plan.min_stay_nights} nights"

        cat_int = self._get_hotel_category_int(hotel.category_code)
        dow = _day_of_week(check_in)
        if cat_int >= 4 and dow in (3, 4, 5):
            if nights < 2:
                return "Minimum 2 nights required for weekend check-in at 4+ star hotels"

        season_min = _is_in_season(self.config.seasonal_calendar, check_in, check_out)
        if season_min is not None and nights < season_min:
            return f"Minimum {season_min} nights required during peak season"

        return None

    def _get_effective_occupancy(self, adults: int, children: int,
                                 child_ages: Optional[List[int]]) -> float:
        """Calculate effective occupancy counting children 0-2 as 0.5."""
        occ = float(adults)
        if children > 0 and child_ages:
            for i in range(min(children, len(child_ages))):
                if child_ages[i] <= 2:
                    occ += 0.5
                else:
                    occ += 1.0
        else:
            occ += float(children)
        return occ

    def _get_applicable_cancellation_penalty(
        self, cancellation_policies: List[Dict[str, Any]],
        days_before_checkin: int, is_nrf: bool
    ) -> Tuple[float, str]:
        """Determine applicable penalty percent and description."""
        if is_nrf:
            return 100.0, "Non-refundable rate - 100% penalty"

        if days_before_checkin <= 0:
            max_pct = max((p.get("penalty_percent", 0) for p in cancellation_policies), default=100.0)
            return float(max_pct), f"Same-day cancellation - {max_pct}% penalty"

        sorted_policies = sorted(cancellation_policies,
                                 key=lambda p: p.get("from_days_before_checkin", 0),
                                 reverse=True)
        for policy in sorted_policies:
            if days_before_checkin <= policy.get("from_days_before_checkin", 0):
                pct = policy.get("penalty_percent", 0)
                return float(pct), f"{pct}% penalty - {policy.get('from_days_before_checkin', 0)} days before check-in"

        return 0.0, "Free cancellation"

    # -----------------------------------------------------------------------
    # Tools
    # -----------------------------------------------------------------------

    @tool
    def search_hotels(
        self,
        destination_code: str,
        check_in: str,
        check_out: str,
        occupancies: list,
        hotel_codes: Optional[list] = None,
        min_category: Optional[int] = None,
        max_category: Optional[int] = None,
        board_codes: Optional[list] = None,
        room_codes: Optional[list] = None,
        min_rate: Optional[float] = None,
        max_rate: Optional[float] = None,
        currency: str = "EUR",
        max_results: int = 20,
    ) -> dict:
        """Search for hotel rate offers matching the given criteria.

        Args:
            destination_code: 3-letter destination code (e.g., 'PMI', 'LON').
            check_in: Check-in date in YYYY-MM-DD format.
            check_out: Check-out date in YYYY-MM-DD format.
            occupancies: List of occupancy dicts, each with keys: rooms (int 1-4),
                         adults (int 1-4), children (int 0-3), child_ages (list[int], optional).
            hotel_codes: Optional list of hotel codes to filter by (max 100).
            min_category: Optional minimum star rating (1-5).
            max_category: Optional maximum star rating (1-5).
            board_codes: Optional list of board type codes.
            room_codes: Optional list of room type codes.
            min_rate: Optional minimum total price filter.
            max_rate: Optional maximum total price filter.
            currency: Currency for pricing display (default 'EUR').
            max_results: Maximum results to return (default 20, max 50).

        Returns:
            List of RateOffer objects or error dict.
        """
        if destination_code not in self.config.destinations:
            return {"error": "INVALID_DESTINATION", "message": f"Destination '{destination_code}' not found"}

        today_str = self.config.current_time[:10]
        try:
            ci_date = datetime.date.fromisoformat(check_in)
        except (ValueError, TypeError):
            return {"error": "INVALID_DATES", "message": "Invalid date format"}

        today = datetime.date.fromisoformat(today_str)
        if ci_date <= today:
            return {"error": "INVALID_DATES", "message": "Check-in must be in the future"}
        days_ahead = (ci_date - today).days
        if days_ahead > 365:
            return {"error": "INVALID_DATES", "message": "Check-in must be within 365 days"}

        try:
            co_date = datetime.date.fromisoformat(check_out)
        except (ValueError, TypeError):
            return {"error": "INVALID_DATES", "message": "Invalid date format"}
        if co_date <= ci_date:
            return {"error": "INVALID_DATES", "message": "Check-out must be after check-in"}
        nights = (co_date - ci_date).days
        if nights > 30:
            return {"error": "INVALID_DATES", "message": "Stay cannot exceed 30 nights"}

        if not occupancies or not isinstance(occupancies, list):
            return {"error": "INVALID_OCCUPANCY", "message": "Occupancies must be a non-empty list"}

        for occ in occupancies:
            if not isinstance(occ, dict):
                return {"error": "INVALID_OCCUPANCY", "message": "Each occupancy must be a dict"}
            rooms = occ.get("rooms", 0)
            adults = occ.get("adults", 0)
            children = occ.get("children", 0)
            if not (1 <= rooms <= 4):
                return {"error": "INVALID_OCCUPANCY", "message": "Rooms per group must be 1-4"}
            if not (1 <= adults <= 4):
                return {"error": "INVALID_OCCUPANCY", "message": "Adults per room must be 1-4"}
            if not (0 <= children <= 3):
                return {"error": "INVALID_OCCUPANCY", "message": "Children per room must be 0-3"}
            if adults + children > 6:
                return {"error": "INVALID_OCCUPANCY", "message": "Max 6 total persons per room"}
            child_ages = occ.get("child_ages")
            if children > 0 and child_ages:
                if len(child_ages) != children:
                    return {"error": "INVALID_OCCUPANCY", "message": "Number of child ages must match children count"}
                for age in child_ages:
                    if not (0 <= age <= 17):
                        return {"error": "INVALID_OCCUPANCY", "message": "Child ages must be 0-17"}

        max_results = max(1, min(max_results, 50))

        dest_hotels = [
            h for h in self.config.hotels.values()
            if h.destination_code == destination_code and h.is_active
        ]

        if hotel_codes:
            hotel_codes_set = set(hotel_codes)
            dest_hotels = [h for h in dest_hotels if h.hotel_code in hotel_codes_set]

        if min_category is not None:
            dest_hotels = [h for h in dest_hotels if self._get_hotel_category_int(h.category_code) >= min_category]
        if max_category is not None:
            dest_hotels = [h for h in dest_hotels if self._get_hotel_category_int(h.category_code) <= max_category]

        if not dest_hotels:
            return {"error": "NO_AVAILABILITY", "message": "No hotels match the criteria", "offers": []}

        offers: List[RateOffer] = []
        current_time_iso = self.config.current_time
        expiry_time = _add_minutes(current_time_iso, 30)

        rng_seed = int(hashlib.sha256(
            f"search:{destination_code}:{check_in}:{check_out}:{self.config.offer_counter}".encode()
        ).hexdigest()[:12], 16)
        rng = __import__("random").Random(rng_seed)

        for hotel in dest_hotels:
            for rp in self.config.rate_plans.values():
                if rp.stop_sale:
                    continue
                if rp.hotel_code != hotel.hotel_code:
                    continue

                room_type_key = _room_type_key(hotel.hotel_code, rp.room_code)
                room_type = self.config.room_types.get(room_type_key)
                if not room_type or not room_type.is_active:
                    continue

                if board_codes and rp.board_code not in board_codes:
                    continue
                if room_codes and rp.room_code not in room_codes:
                    continue

                if rp.allotment <= 0:
                    continue

                min_stay_error = self._check_minimum_stay(hotel, check_in, check_out, rp)
                if min_stay_error:
                    continue

                for occ in occupancies:
                    rooms_needed = occ.get("rooms", 1)
                    adults_per = occ.get("adults", 1)
                    children_per = occ.get("children", 0)
                    child_ages_list = occ.get("child_ages")

                    if adults_per > room_type.max_adults:
                        continue
                    if children_per > room_type.max_children:
                        continue
                    eff_occ = self._get_effective_occupancy(adults_per, children_per, child_ages_list)
                    if eff_occ > room_type.max_total_occupancy:
                        continue

                    if rp.allotment < rooms_needed:
                        continue

                    los_discount = self._compute_los_discount(nights, rp.rate_class)
                    base_total = rp.base_net_price * nights * rooms_needed
                    if rng.random() < 0.20:
                        fluctuation = 1.0 + (rng.random() * 10.0 - 5.0) / 100.0
                    else:
                        fluctuation = 1.0
                    total_net = round(base_total * los_discount * fluctuation, 2)
                    total_taxes = round(total_net * 0.10, 2)
                    total_gross = round(total_net + total_taxes, 2)

                    if min_rate is not None and total_gross < min_rate:
                        continue
                    if max_rate is not None and total_gross > max_rate:
                        continue

                    cp_list = self._get_cancellation_policies_for_rate_plan(rp.rate_plan_id)
                    cp_dicts = [
                        {"penalty_percent": cp.penalty_percent, "from_days_before_checkin": cp.from_days_before_checkin}
                        for cp in cp_list
                    ]

                    rate_key = self._compute_rate_key(rp.rate_plan_id, check_in, check_out,
                                                      rooms_needed, adults_per, children_per)

                    offer = RateOffer(
                        offer_id=self._next_offer_id(),
                        rate_plan_id=rp.rate_plan_id,
                        hotel_code=hotel.hotel_code,
                        room_code=rp.room_code,
                        board_code=rp.board_code,
                        check_in=check_in,
                        check_out=check_out,
                        nights=nights,
                        num_rooms=rooms_needed,
                        adults=adults_per,
                        children=children_per,
                        child_ages=child_ages_list,
                        total_net=total_net,
                        total_taxes=total_taxes,
                        total_gross=total_gross,
                        currency=hotel.currency if hotel.currency != "EUR" else currency,
                        rate_key=rate_key,
                        allotment_available=rp.allotment,
                        cancellation_policies=cp_dicts,
                        expires_at=expiry_time,
                        is_recheck=(rp.rate_type == "RECHECK"),
                    )
                    offers.append(offer)
                    self.config.offers[offer.offer_id] = offer

        offers.sort(key=lambda o: o.total_gross)
        offers = offers[:max_results]

        if not offers:
            return {"error": "NO_AVAILABILITY", "message": "No matching offers found", "offers": []}

        return {"offers": [o.model_dump() for o in offers]}

    @tool
    def check_rate(self, offer_id: str) -> dict:
        """Re-check the price and availability of a specific RateOffer.

        Args:
            offer_id: UUID of the RateOffer to re-check.

        Returns:
            Updated RateOffer with optional upselling options, or error dict.
        """
        if offer_id not in self.config.offers:
            return {"error": "OFFER_EXPIRED", "message": "Offer not found or has expired"}

        offer = self.config.offers[offer_id]

        if _is_expired(offer.expires_at, self.config.current_time):
            return {"error": "OFFER_EXPIRED", "message": "Offer has expired"}

        rp = self._get_rate_plan_for_offer(offer)
        if not rp or rp.allotment < offer.num_rooms:
            return {"error": "ALLOTMENT_EXHAUSTED", "message": "No longer enough rooms available"}

        rng_seed = int(hashlib.sha256(
            f"checkrate:{offer_id}:{self.config.current_time}".encode()
        ).hexdigest()[:12], 16)
        rng = __import__("random").Random(rng_seed)

        is_recheck = offer.is_recheck or (rp and rp.rate_type == "RECHECK")

        if is_recheck:
            if rng.random() < 0.25:
                fluctuation = 1.0 + (rng.random() * 16.0 - 8.0) / 100.0
            else:
                fluctuation = 1.0
        else:
            if rng.random() < 0.15:
                fluctuation = 1.0 + (rng.random() * 6.0 - 3.0) / 100.0
            else:
                fluctuation = 1.0

        nights = offer.nights
        los_discount = self._compute_los_discount(nights, rp.rate_class if rp else "NOR")
        base_total = (rp.base_net_price if rp else offer.total_net / (nights * offer.num_rooms)) * nights * offer.num_rooms
        total_net = round(base_total * los_discount * fluctuation, 2)
        total_taxes = round(total_net * 0.10, 2)
        total_gross = round(total_net + total_taxes, 2)

        new_expiry = _add_minutes(self.config.current_time, 15)

        cp_list = self._get_cancellation_policies_for_rate_plan(offer.rate_plan_id) if rp else []
        cp_dicts = [
            {"penalty_percent": cp.penalty_percent, "from_days_before_checkin": cp.from_days_before_checkin}
            for cp in cp_list
        ]

        updated_offer = RateOffer(
            offer_id=self._next_offer_id(),
            rate_plan_id=offer.rate_plan_id,
            hotel_code=offer.hotel_code,
            room_code=offer.room_code,
            board_code=offer.board_code,
            check_in=offer.check_in,
            check_out=offer.check_out,
            nights=offer.nights,
            num_rooms=offer.num_rooms,
            adults=offer.adults,
            children=offer.children,
            child_ages=offer.child_ages,
            total_net=total_net,
            total_taxes=total_taxes,
            total_gross=total_gross,
            currency=offer.currency,
            rate_key=offer.rate_key,
            allotment_available=rp.allotment if rp else offer.allotment_available,
            cancellation_policies=cp_dicts,
            expires_at=new_expiry,
            is_recheck=False,
        )
        self.config.offers[updated_offer.offer_id] = updated_offer

        # Build upselling options: alternative rooms at same hotel
        upselling: List[RateOffer] = []
        if rp:
            hotel = self.config.hotels.get(offer.hotel_code)
            if hotel:
                for other_rp in self.config.rate_plans.values():
                    if other_rp.stop_sale or other_rp.hotel_code != offer.hotel_code:
                        continue
                    if other_rp.rate_plan_id == rp.rate_plan_id:
                        continue
                    if other_rp.allotment < offer.num_rooms:
                        continue
                    other_room_key = _room_type_key(other_rp.hotel_code, other_rp.room_code)
                    other_room = self.config.room_types.get(other_room_key)
                    if not other_room or not other_room.is_active:
                        continue

                    if other_rp.room_code == rp.room_code and other_rp.board_code == rp.board_code:
                        continue

                    base_up = other_rp.base_net_price * nights * offer.num_rooms
                    los_up = self._compute_los_discount(nights, other_rp.rate_class)
                    total_net_up = round(base_up * los_up, 2)
                    total_taxes_up = round(total_net_up * 0.10, 2)
                    total_gross_up = round(total_net_up + total_taxes_up, 2)

                    cp_up = self._get_cancellation_policies_for_rate_plan(other_rp.rate_plan_id)
                    cp_up_dicts = [
                        {"penalty_percent": cp.penalty_percent, "from_days_before_checkin": cp.from_days_before_checkin}
                        for cp in cp_up
                    ]

                    up_offer = RateOffer(
                        offer_id=self._next_offer_id(),
                        rate_plan_id=other_rp.rate_plan_id,
                        hotel_code=other_rp.hotel_code,
                        room_code=other_rp.room_code,
                        board_code=other_rp.board_code,
                        check_in=offer.check_in,
                        check_out=offer.check_out,
                        nights=nights,
                        num_rooms=offer.num_rooms,
                        adults=offer.adults,
                        children=offer.children,
                        child_ages=offer.child_ages,
                        total_net=total_net_up,
                        total_taxes=total_taxes_up,
                        total_gross=total_gross_up,
                        currency=offer.currency,
                        rate_key=self._compute_rate_key(other_rp.rate_plan_id, offer.check_in,
                                                        offer.check_out, offer.num_rooms,
                                                        offer.adults, offer.children),
                        allotment_available=other_rp.allotment,
                        cancellation_policies=cp_up_dicts,
                        expires_at=new_expiry,
                        is_recheck=(other_rp.rate_type == "RECHECK"),
                    )
                    upselling.append(up_offer)
                    self.config.offers[up_offer.offer_id] = up_offer

        upselling.sort(key=lambda o: o.total_gross)

        result = updated_offer.model_dump()
        result["upselling_options"] = [o.model_dump() for o in upselling[:5]]
        return result

    @tool
    def create_booking(
        self,
        offer_id: str,
        holder: dict,
        rooms: list,
        client_reference: Optional[str] = None,
        remark: Optional[str] = None,
        tolerance: float = 2.0,
    ) -> dict:
        """Create a confirmed hotel booking from a valid RateOffer.

        Args:
            offer_id: UUID of the RateOffer to book.
            holder: Dict with 'first_name' and 'last_name' (strings).
            rooms: List of room dicts, each with: room_id (int), guests (list of
                   guest dicts with first_name, last_name, type, age?).
            client_reference: Optional external reference (max 20 alphanumeric chars).
            remark: Optional remark (max 2000 chars).
            tolerance: Acceptable price increase percentage (clamped 0.0-10.0, default 2.0).

        Returns:
            Full Booking object with nested rooms, or error dict.
        """
        if client_reference is not None:
            if len(client_reference) > 20:
                return {"error": "INVALID_HOLDER", "message": "client_reference must be max 20 characters"}
            if not re.match(r'^[a-zA-Z0-9]+$', client_reference):
                return {"error": "INVALID_HOLDER", "message": "client_reference must be alphanumeric"}

        if remark is not None and len(remark) > 2000:
            return {"error": "INVALID_HOLDER", "message": "remark must be max 2000 characters"}

        if not isinstance(holder, dict) or not holder.get("first_name") or not holder.get("last_name"):
            return {"error": "INVALID_HOLDER", "message": "Holder must have first_name and last_name"}

        if offer_id not in self.config.offers:
            return {"error": "OFFER_EXPIRED", "message": "Offer not found"}

        offer = self.config.offers[offer_id]
        if _is_expired(offer.expires_at, self.config.current_time):
            return {"error": "OFFER_EXPIRED", "message": "Offer has expired"}

        rp = self._get_rate_plan_for_offer(offer)
        if rp and rp.rate_type == "RECHECK" and offer.is_recheck:
            return {"error": "RECHECK_REQUIRED", "message": "This rate requires check_rate before booking"}

        tolerance = max(0.0, min(10.0, tolerance))

        hotel = self.config.hotels.get(offer.hotel_code)
        if not hotel or not hotel.is_active:
            return {"error": "PRODUCT_UNAVAILABLE", "message": "Hotel is no longer active"}

        room_type_key = _room_type_key(offer.hotel_code, offer.room_code)
        room_type = self.config.room_types.get(room_type_key)
        if not room_type or not room_type.is_active:
            return {"error": "PRODUCT_UNAVAILABLE", "message": "Room type is no longer active"}

        board_type = self.config.board_types.get(offer.board_code)
        if not board_type:
            return {"error": "PRODUCT_UNAVAILABLE", "message": "Board type not found"}

        if rp and rp.stop_sale:
            return {"error": "STOP_SALE", "message": "This rate plan is currently on stop-sale"}

        if rp and rp.allotment < offer.num_rooms:
            return {"error": "ALLOTMENT_EXHAUSTED", "message": "Not enough rooms available"}

        # Simulate potential price change at booking
        rng_seed = int(hashlib.sha256(
            f"create_booking:{offer_id}:{self.config.booking_counter}".encode()
        ).hexdigest()[:12], 16)
        rng = __import__("random").Random(rng_seed)

        if rng.random() < 0.10:
            fluctuation = 1.0 + (rng.random() * 4.0 - 1.0) / 100.0
            new_total_net = round(offer.total_net * fluctuation, 2)
            price_diff_pct = ((new_total_net - offer.total_net) / offer.total_net) * 100.0
            if price_diff_pct > tolerance:
                return {"error": "PRICE_CHANGED",
                        "message": f"Price has changed by {price_diff_pct:.1f}% which exceeds tolerance of {tolerance}%"}

        if rp and rp.advance_purchase_min_days > 0:
            days_before = _days_between_today(self.config.current_time, offer.check_in)
            if days_before < rp.advance_purchase_min_days:
                return {"error": "ADVANCE_PURCHASE_VIOLATION",
                        "message": f"Must book at least {rp.advance_purchase_min_days} days before check-in"}

        # Validate rooms
        if not rooms:
            return {"error": "INVALID_GUESTS", "message": "At least one room is required"}

        for room_data in rooms:
            guests = room_data.get("guests", [])
            adults_count = sum(1 for g in guests if g.get("type") == "AD")
            children_count = sum(1 for g in guests if g.get("type") == "CH")

            if adults_count < 1:
                return {"error": "INVALID_GUESTS", "message": "Each room must have at least one adult"}

            if adults_count > room_type.max_adults:
                return {"error": "INVALID_GUESTS", "message": f"Room max adults is {room_type.max_adults}"}
            if children_count > room_type.max_children:
                return {"error": "INVALID_GUESTS", "message": f"Room max children is {room_type.max_children}"}

            child_ages_for_room = [g.get("age", 0) for g in guests if g.get("type") == "CH" and g.get("age") is not None]
            eff_occ = self._get_effective_occupancy(adults_count, children_count, child_ages_for_room or None)
            if eff_occ > room_type.max_total_occupancy:
                return {"error": "INVALID_GUESTS",
                        "message": f"Effective occupancy {eff_occ} exceeds max of {room_type.max_total_occupancy}"}

            for g in guests:
                if g.get("type") == "CH":
                    age = g.get("age")
                    if age is None:
                        return {"error": "INVALID_GUEST_AGE", "message": "Children must have an age"}
                    if age >= 18:
                        return {"error": "INVALID_GUEST_AGE", "message": "Children must be aged 0-17"}
                    if age < 0:
                        return {"error": "INVALID_GUEST_AGE", "message": "Age cannot be negative"}

            if rp and rp.rate_class == "NRF" and children_count > 0:
                for g in guests:
                    if g.get("type") == "CH" and g.get("age", 0) < 2:
                        return {"error": "CHILD_AGE_MISMATCH",
                                "message": "Non-refundable rates do not accept children under 2"}

        # --- All validations passed — create the booking ---
        booking_id = self._next_booking_id()
        booking_ref = _make_booking_ref(self.config.booking_counter)

        nights = offer.nights
        per_room_net = round(offer.total_net / offer.num_rooms, 2) if offer.num_rooms > 0 else 0

        booked_rooms: List[BookedRoom] = []
        for room_data in rooms:
            room_id = room_data.get("room_id", len(booked_rooms) + 1)
            guests_data = room_data.get("guests", [])

            guest_objects = []
            for gd in guests_data:
                gid = self._next_guest_id()
                guest_objects.append(Guest(
                    guest_id=gid,
                    first_name=gd.get("first_name", ""),
                    last_name=gd.get("last_name", ""),
                    guest_type=gd.get("type", "AD"),
                    age=gd.get("age"),
                ))

            adults_in_room = sum(1 for g in guest_objects if g.guest_type == "AD")
            children_in_room = sum(1 for g in guest_objects if g.guest_type == "CH")

            br_id = self._next_booked_room_id()

            cp_list = self._get_cancellation_policies_for_rate_plan(offer.rate_plan_id) if rp else []
            cp_dicts = [
                {"penalty_percent": cp.penalty_percent, "from_days_before_checkin": cp.from_days_before_checkin}
                for cp in cp_list
            ]

            booked_rooms.append(BookedRoom(
                booked_room_id=br_id,
                booking_id=booking_id,
                room_id=room_id,
                room_code=offer.room_code,
                room_name=room_type.name if room_type else "",
                board_code=offer.board_code,
                board_name=board_type.name if board_type else "",
                status="CONFIRMED",
                adults=adults_in_room,
                children=children_in_room,
                supplier_reference=None,
                rate_key=offer.rate_key,
                rate_class=rp.rate_class if rp else "NOR",
                net=per_room_net,
                payment_type=rp.payment_type if rp else "AT_WEB",
                cancellation_policies=cp_dicts,
                guests=guest_objects,
            ))

        total_net = sum(br.net for br in booked_rooms)
        total_gross = round(total_net * 1.10, 2)

        if rp and rp.payment_type == "AT_HOTEL":
            pending_amount = total_gross
        else:
            pending_amount = 0.0

        is_nrf = rp and rp.rate_class == "NRF"
        mod_policies = {
            "cancellation": not is_nrf,
            "modification": not is_nrf,
        }

        booking = Booking(
            booking_id=booking_id,
            booking_reference=booking_ref,
            status="CONFIRMED",
            holder_first_name=holder.get("first_name", ""),
            holder_last_name=holder.get("last_name", ""),
            client_reference=client_reference,
            remark=remark,
            hotel_code=offer.hotel_code,
            check_in=offer.check_in,
            check_out=offer.check_out,
            total_net=total_net,
            total_gross=total_gross,
            currency=offer.currency,
            pending_amount=pending_amount,
            created_at=self.config.current_time,
            modification_policies=mod_policies,
            rooms=booked_rooms,
        )

        if rp:
            rp.allotment -= offer.num_rooms

        self.config.bookings[booking_id] = booking
        self.config.bookings_by_ref[booking_ref] = booking_id

        self.config.booking_creation_times[booking_id] = self.config.current_time
        delay_seed = int(hashlib.sha256(f"supdelay:{booking_id}".encode()).hexdigest()[:8], 16)
        self.config.supplier_delays[booking_id] = (delay_seed % 60) + 1

        return booking.model_dump()

    @tool
    def get_booking(self, booking_reference: str) -> dict:
        """Retrieve full booking details.

        Args:
            booking_reference: Booking reference (XXX-YYYYYY) or booking_id.

        Returns:
            Full Booking object with nested rooms, or error dict.
        """
        booking_id = self.config.bookings_by_ref.get(booking_reference)
        if not booking_id:
            booking_id = booking_reference

        booking = self.config.bookings.get(booking_id)
        if not booking:
            return {"error": "BOOKING_NOT_FOUND", "message": f"Booking '{booking_reference}' not found"}

        return booking.model_dump()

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
        from_param: int = 1,
        to_param: int = 20,
    ) -> dict:
        """List bookings with optional filters.

        Args:
            status: Filter by status: 'CONFIRMED', 'CANCELLED', or 'ALL'.
            destination_code: Filter by destination code.
            hotel_code: Filter by hotel code.
            check_in_from: Minimum check-in date (YYYY-MM-DD).
            check_in_to: Maximum check-in date (YYYY-MM-DD).
            created_from: Minimum creation date (YYYY-MM-DD).
            created_to: Maximum creation date (YYYY-MM-DD).
            from_param: Pagination start index (default 1).
            to_param: Pagination end index (default 20).

        Returns:
            Dict with bookings array, from, to, total.
        """
        matching: List[Booking] = []

        for booking in self.config.bookings.values():
            if status and status != "ALL":
                if booking.status != status:
                    continue

            if destination_code:
                hotel = self.config.hotels.get(booking.hotel_code)
                if not hotel or hotel.destination_code != destination_code:
                    continue

            if hotel_code is not None and booking.hotel_code != hotel_code:
                continue

            if check_in_from and booking.check_in < check_in_from:
                continue
            if check_in_to and booking.check_in > check_in_to:
                continue

            if created_from and booking.created_at[:10] < created_from:
                continue
            if created_to and booking.created_at[:10] > created_to:
                continue

            matching.append(booking)

        matching.sort(key=lambda b: b.created_at, reverse=True)

        total = len(matching)
        start = max(0, from_param - 1)
        end = min(total, to_param)
        page = matching[start:end]

        return {
            "bookings": [b.model_dump() for b in page],
            "from": from_param,
            "to": to_param,
            "total": total,
        }

    @tool
    def modify_booking(
        self,
        booking_reference: str,
        mode: str,
        changes: Optional[dict] = None,
    ) -> dict:
        """Modify an existing confirmed booking.

        Args:
            booking_reference: Booking reference or booking_id.
            mode: 'SIMULATION' (preview) or 'UPDATE' (apply).
            changes: Dict of changes. Supported keys: holder, remark, client_reference,
                     check_in, check_out, board_code, rooms_to_add, rooms_to_remove,
                     updated_guests.

        Returns:
            Updated Booking with modification_summary, or error dict.
        """
        booking_id = self.config.bookings_by_ref.get(booking_reference)
        if not booking_id:
            booking_id = booking_reference
        booking = self.config.bookings.get(booking_id)
        if not booking:
            return {"error": "BOOKING_NOT_FOUND", "message": f"Booking '{booking_reference}' not found"}

        if booking.status == "CANCELLED":
            return {"error": "BOOKING_CANCELLED", "message": "Booking is already cancelled"}

        is_nrf = any(r.rate_class == "NRF" for r in booking.rooms)
        if is_nrf or not booking.modification_policies.get("modification", True):
            return {"error": "MODIFICATION_NOT_ALLOWED",
                    "message": "Modifications are not allowed for this booking (NRF rate)"}

        days_to_checkin = _days_between_today(self.config.current_time, booking.check_in)
        if days_to_checkin < 1:
            return {"error": "MODIFICATION_NOT_ALLOWED",
                    "message": "Modifications must be made at least 24 hours before check-in"}

        if not changes:
            return {"error": "INVALID_CHANGE", "message": "No changes provided"}

        if mode == "SIMULATION":
            sim_booking = copy.deepcopy(booking)
            result = self._apply_modifications(sim_booking, changes, mode="SIMULATION")
            if isinstance(result, dict) and "error" in result:
                return result
            return result
        elif mode == "UPDATE":
            result = self._apply_modifications(booking, changes, mode="UPDATE")
            if isinstance(result, dict) and "error" in result:
                return result
            self.config.bookings[booking.booking_id] = booking
            return result
        else:
            return {"error": "INVALID_CHANGE", "message": f"Unknown mode: {mode}"}

    def _apply_modifications(self, booking: Booking, changes: dict, mode: str) -> dict:
        """Apply modifications to a booking (simulation or update).

        Returns the updated booking dict with modification_summary.
        """
        additional_charge = 0.0
        refund_amount = 0.0

        if "holder" in changes:
            holder = changes["holder"]
            if isinstance(holder, dict):
                booking.holder_first_name = holder.get("first_name", booking.holder_first_name)
                booking.holder_last_name = holder.get("last_name", booking.holder_last_name)

        if "remark" in changes:
            if changes["remark"] and len(changes["remark"]) > 2000:
                return {"error": "INVALID_CHANGE", "message": "Remark must be max 2000 characters"}
            booking.remark = changes["remark"]

        if "client_reference" in changes:
            cr = changes["client_reference"]
            if cr and (len(cr) > 20 or not re.match(r'^[a-zA-Z0-9]+$', cr)):
                return {"error": "INVALID_CHANGE", "message": "client_reference must be alphanumeric max 20 chars"}
            booking.client_reference = cr

        new_check_in = changes.get("check_in", booking.check_in)
        new_check_out = changes.get("check_out", booking.check_out)
        new_board_code = changes.get("board_code", booking.rooms[0].board_code if booking.rooms else None)

        dates_changed = (new_check_in != booking.check_in or new_check_out != booking.check_out)
        board_changed = new_board_code and new_board_code != (booking.rooms[0].board_code if booking.rooms else None)

        if dates_changed or board_changed:
            rate_plan_id = None
            if booking.rooms:
                for rp in self.config.rate_plans.values():
                    if rp.room_code == booking.rooms[0].room_code and rp.board_code == new_board_code:
                        rate_plan_id = rp.rate_plan_id
                        break

            if not rate_plan_id:
                for rp in self.config.rate_plans.values():
                    if rp.hotel_code == booking.hotel_code and rp.board_code == new_board_code:
                        if booking.rooms and rp.room_code == booking.rooms[0].room_code:
                            rate_plan_id = rp.rate_plan_id
                            break

            if not rate_plan_id:
                return {"error": "MODIFICATION_NOT_ALLOWED",
                        "message": "No matching rate plan available for the requested changes"}

            target_rp = self.config.rate_plans.get(rate_plan_id)
            if not target_rp or target_rp.stop_sale or target_rp.allotment < len(booking.rooms):
                return {"error": "ALLOTMENT_EXHAUSTED",
                        "message": "Rate plan not available for the requested dates/board"}

            nights_new = _compute_nights(new_check_in, new_check_out)
            if nights_new < target_rp.min_stay_nights:
                return {"error": "MODIFICATION_NOT_ALLOWED",
                        "message": f"Minimum stay for this rate is {target_rp.min_stay_nights} nights"}

            old_total = booking.total_gross
            new_total_net = target_rp.base_net_price * nights_new * len(booking.rooms)
            los_discount = self._compute_los_discount(nights_new, target_rp.rate_class)
            new_total_net = round(new_total_net * los_discount, 2)
            new_total_taxes = round(new_total_net * 0.10, 2)
            new_total_gross = round(new_total_net + new_total_taxes, 2)

            if mode == "UPDATE":
                booking.check_in = new_check_in
                booking.check_out = new_check_out
                booking.total_net = new_total_net
                booking.total_gross = new_total_gross
                for br in booking.rooms:
                    br.board_code = new_board_code
                    board_type = self.config.board_types.get(new_board_code)
                    if board_type:
                        br.board_name = board_type.name
                    br.net = round(new_total_net / len(booking.rooms), 2)

            if new_total_gross > old_total:
                additional_charge = round(new_total_gross - old_total, 2)
            elif new_total_gross < old_total:
                refund_amount = round(old_total - new_total_gross, 2)

        if "rooms_to_add" in changes:
            return {"error": "MODIFICATION_NOT_ALLOWED", "message": "Room additions not yet supported"}

        if "rooms_to_remove" in changes:
            room_ids_to_remove = changes["rooms_to_remove"]
            rooms_removed = []
            rooms_remaining = []

            for br in booking.rooms:
                if br.room_id in room_ids_to_remove:
                    rooms_removed.append(br)
                else:
                    rooms_remaining.append(br)

            if not rooms_remaining:
                return {"error": "INVALID_CHANGE", "message": "Cannot remove all rooms; use cancel_booking instead"}

            for br in rooms_removed:
                days_before = _days_between_today(self.config.current_time, booking.check_in)
                is_nrf = br.rate_class == "NRF"
                penalty_pct, desc = self._get_applicable_cancellation_penalty(
                    br.cancellation_policies, days_before, is_nrf
                )
                penalty = round(br.net * penalty_pct / 100.0, 2)
                refund_amount += round(br.net - penalty, 2)

                if mode == "UPDATE":
                    br.status = "CANCELLED"
                    for rp in self.config.rate_plans.values():
                        if rp.room_code == br.room_code and rp.board_code == br.board_code:
                            rp.allotment += 1
                            break

            if mode == "UPDATE":
                booking.rooms = rooms_remaining + rooms_removed
                booking.total_net = sum(r.net for r in rooms_remaining)
                booking.total_gross = round(booking.total_net * 1.10, 2)

                if all(r.status == "CANCELLED" for r in booking.rooms):
                    booking.status = "CANCELLED"

        if "updated_guests" in changes:
            for update in changes["updated_guests"]:
                room_id = update.get("room_id")
                new_guests_data = update.get("guests", [])
                for br in booking.rooms:
                    if br.room_id == room_id:
                        new_guest_objects = []
                        for gd in new_guests_data:
                            gid = self._next_guest_id()
                            new_guest_objects.append(Guest(
                                guest_id=gid,
                                first_name=gd.get("first_name", ""),
                                last_name=gd.get("last_name", ""),
                                guest_type=gd.get("type", "AD"),
                                age=gd.get("age"),
                            ))
                        if mode == "UPDATE":
                            br.guests = new_guest_objects
                        break

        result = booking.model_dump()
        result["modification_summary"] = {
            "additional_charge": additional_charge,
            "refund_amount": refund_amount,
        }
        return result

    @tool
    def cancel_booking(
        self,
        booking_reference: str,
        flag: str,
        room_ids: Optional[list] = None,
    ) -> dict:
        """Cancel a booking (full or partial).

        Args:
            booking_reference: Booking reference or booking_id.
            flag: 'SIMULATION' (preview penalty) or 'CANCELLATION' (execute).
            room_ids: Optional list of room IDs for partial cancellation.

        Returns:
            CancellationQuote (SIMULATION) or updated Booking (CANCELLATION), or error.
        """
        booking_id = self.config.bookings_by_ref.get(booking_reference)
        if not booking_id:
            booking_id = booking_reference
        booking = self.config.bookings.get(booking_id)
        if not booking:
            return {"error": "BOOKING_NOT_FOUND", "message": f"Booking '{booking_reference}' not found"}

        if booking.status == "CANCELLED":
            return {"error": "BOOKING_ALREADY_CANCELLED", "message": "Booking is already cancelled"}

        days_before_checkin = _days_between_today(self.config.current_time, booking.check_in)
        if days_before_checkin < 0:
            return {"error": "CANCELLATION_NOT_ALLOWED",
                    "message": "Cannot cancel after check-in date"}

        if room_ids:
            rooms_to_cancel = [br for br in booking.rooms if br.room_id in room_ids]
            rooms_remaining = [br for br in booking.rooms if br.room_id not in room_ids]
            if not rooms_to_cancel:
                return {"error": "BOOKING_NOT_FOUND", "message": "No matching rooms found"}
        else:
            rooms_to_cancel = list(booking.rooms)
            rooms_remaining = []

        total_penalty = 0.0
        breakdown = []

        for br in rooms_to_cancel:
            is_nrf = br.rate_class == "NRF"
            penalty_pct, desc = self._get_applicable_cancellation_penalty(
                br.cancellation_policies, days_before_checkin, is_nrf
            )
            if is_nrf:
                penalty_pct = 100.0
                desc = "Non-refundable rate - 100% penalty"
            penalty_amount = round(br.net * penalty_pct / 100.0, 2)
            total_penalty += penalty_amount
            breakdown.append({
                "room_id": br.room_id,
                "penalty_amount": penalty_amount,
                "description": desc,
            })

        total_value = booking.total_gross
        refund = round(total_value - total_penalty, 2)

        if flag == "SIMULATION":
            quote_id = self._next_cancellation_id()
            quote = CancellationQuote(
                quote_id=quote_id,
                booking_id=booking_id,
                is_simulation=True,
                cancellation_policy_applied=breakdown[0]["description"] if breakdown else "No penalty",
                penalty_amount=total_penalty,
                refund_amount=max(0, refund),
                total_booking_value=total_value,
                expires_at=_add_minutes(self.config.current_time, 15),
                cancellation_fee_breakdown=breakdown,
            )
            return quote.model_dump()

        elif flag == "CANCELLATION":
            if not booking.modification_policies.get("cancellation", True):
                return {"error": "CANCELLATION_NOT_ALLOWED",
                        "message": "Cancellation not allowed for this booking"}

            for br in rooms_to_cancel:
                br.status = "CANCELLED"
                for rp in self.config.rate_plans.values():
                    if rp.room_code == br.room_code and rp.board_code == br.board_code:
                        if rp.hotel_code == booking.hotel_code:
                            rp.allotment += 1
                            break

            if not rooms_remaining or all(r.status == "CANCELLED" for r in booking.rooms):
                booking.status = "CANCELLED"
                cancel_ref_num = int(hashlib.sha256(
                    f"cancel:{booking_id}".encode()
                ).hexdigest()[:8], 16) % 1000000
                booking.cancellation_reference = f"CNL-{cancel_ref_num:06d}"

            self.config.bookings[booking_id] = booking
            return booking.model_dump()
        else:
            return {"error": "INVALID_CHANGE", "message": f"Unknown flag: {flag}"}

    @tool
    def get_supplier_confirmation(self, booking_reference: str) -> dict:
        """Retrieve hotel supplier confirmation codes for a booking.

        Args:
            booking_reference: Booking reference or booking_id.

        Returns:
            Dict with booking_reference and rooms (with supplier_confirmation_code).
        """
        booking_id = self.config.bookings_by_ref.get(booking_reference)
        if not booking_id:
            booking_id = booking_reference
        booking = self.config.bookings.get(booking_id)
        if not booking:
            return {"error": "BOOKING_NOT_FOUND", "message": f"Booking '{booking_reference}' not found"}

        rooms_result = []
        for br in booking.rooms:
            if br.supplier_reference is not None:
                codes = br.supplier_reference
            else:
                delay = self.config.supplier_delays.get(booking_id, 10)
                rng_seed = int(hashlib.sha256(
                    f"supplier:{booking_id}:{br.room_id}:{self.config.booking_counter}".encode()
                ).hexdigest()[:12], 16)
                rng = __import__("random").Random(rng_seed)

                access_proxy = self.config.booking_counter
                made_available = (access_proxy + br.room_id) % max(1, delay) == 0
                if made_available:
                    codes = f"HTL-{rng.randint(100000, 999999)}"
                    if booking_id in self.config.bookings:
                        for bkr in self.config.bookings[booking_id].rooms:
                            if bkr.room_id == br.room_id:
                                bkr.supplier_reference = codes
                                break
                else:
                    codes = None

            rooms_result.append({
                "room_id": br.room_id,
                "supplier_confirmation_code": codes,
            })

        return {
            "booking_reference": booking.booking_reference,
            "rooms": rooms_result,
        }


# ---------------------------------------------------------------------------
# Required module-level variables
# ---------------------------------------------------------------------------

DATABASE_SCHEMA = [
    Destination,
    Hotel,
    RoomType,
    BoardType,
    CancellationPolicy,
    RatePlan,
    Guest,
    RateOffer,
    BookedRoom,
    Booking,
    CancellationQuote,
    HotelBookingScenario,
]

TOOL_CLASS = HotelBooking
