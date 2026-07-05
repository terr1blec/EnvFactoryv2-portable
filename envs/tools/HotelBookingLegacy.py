from pydantic import BaseModel, Field, ConfigDict
from typing import Dict, List, Optional, Any, Set
import uuid
import copy
from datetime import datetime, timedelta, timezone
import zoneinfo

from src.utils.decorator import tool


# ============================================================
# Database Schema
# ============================================================

class Destination(BaseModel):
    """A travel destination (city/area)."""
    code: str = Field(..., pattern=r"^[A-Z]{3,4}$", description="Destination code (3-4 uppercase letters, e.g., PMI)")
    name: str = Field(..., description="Destination name")
    country_code: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country code")
    timezone: str = Field(..., description="IANA timezone identifier")


class Hotel(BaseModel):
    """A hotel property."""
    code: str = Field(..., pattern=r"^\d{1,5}$", description="Hotel code (1-5 digit string)")
    name: str = Field(..., description="Full hotel name")
    category_code: str = Field(..., description="Category code (e.g., 4EST)")
    category_name: str = Field(..., description="Human-readable category (e.g., 4 STARS)")
    destination_code: str = Field(..., description="Destination code this hotel belongs to")
    latitude: str = Field(default="", description="Latitude coordinate")
    longitude: str = Field(default="", description="Longitude coordinate")
    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$", description="Default currency (ISO 4217)")


class Room(BaseModel):
    """A room type offered by a hotel."""
    code: str = Field(..., description="Room code (e.g., DBT.ST)")
    name: str = Field(..., description="Human-readable room name")
    hotel_code: str = Field(..., description="Hotel this room belongs to")


class CancellationPolicy(BaseModel):
    """A cancellation penalty tier."""
    amount: float = Field(..., ge=0, description="Penalty amount")
    from_time: str = Field(..., alias="from", description="Penalty effective-from timestamp (ISO 8601, hotel local time)")

    model_config = ConfigDict(populate_by_name=True)


class Promotion(BaseModel):
    """A promotion attached to a rate."""
    code: str = Field(..., description="Promotion code")
    name: str = Field(default="", description="Promotion name")


class Rate(BaseModel):
    """A rate/product offered for a room at a hotel."""
    rate_key: str = Field(default="", description="Opaque rate key identifier (assigned by search)")
    hotel_code: str = Field(..., description="Hotel code")
    room_code: str = Field(..., description="Room type code")
    rate_class: str = Field(..., pattern=r"^(NOR|NRF|PROMO|PUB|NEG)$", description="NOR, NRF, PROMO, PUB, or NEG")
    rate_type: str = Field(..., pattern=r"^(BOOKABLE|RECHECK)$", description="BOOKABLE or RECHECK")
    net: float = Field(..., ge=0, description="Net price")
    selling_rate: Optional[float] = Field(default=None, ge=0, description="Recommended selling price (optional)")
    hotel_mandatory: bool = Field(default=False, description="Whether selling_rate must be used")
    allotment: int = Field(default=10, ge=0, description="Available inventory")
    payment_type: str = Field(default="AT_WEB", pattern=r"^(AT_WEB|AT_HOTEL|DIRECT)$", description="AT_WEB, AT_HOTEL, or DIRECT")
    packaging: bool = Field(default=False, description="Whether this is an opaque/bundled rate")
    board_code: str = Field(default="RO", pattern=r"^(RO|BB|HB|FB|AI|SC|UU)$", description="Board type code")
    board_name: str = Field(default="Room Only", description="Board type name")
    cancellation_policies: List[CancellationPolicy] = Field(default_factory=list, description="List of CancellationPolicy objects")
    checkin_date: str = Field(..., description="Check-in date (ISO 8601)")
    checkout_date: str = Field(..., description="Check-out date (ISO 8601)")
    rooms: int = Field(default=1, ge=1, le=8, description="Number of rooms this rate covers")
    adults: int = Field(default=2, ge=1, le=9, description="Number of adults")
    children: int = Field(default=0, ge=0, le=9, description="Number of children")
    children_ages: List[int] = Field(default_factory=list, description="Ages of children (0-17)")
    promotions: List[Promotion] = Field(default_factory=list, description="Promotion objects attached to rate")


class Pax(BaseModel):
    """A passenger (guest) assigned to a room."""
    room_id: int = Field(..., ge=1, description="Room number within booking (1-based)")
    type: str = Field(..., pattern=r"^(AD|CH|IN)$", description="AD, CH, or IN")
    name: str = Field(..., description="Given name")
    surname: str = Field(..., description="Family name")
    age: Optional[int] = Field(default=None, ge=0, le=99, description="Age (required for CH and IN)")


class BookedRoom(BaseModel):
    """A booked room within a booking."""
    rate_key: str = Field(..., description="Rate key used for this room")
    room_code: str = Field(..., description="Room type code")
    board_code: str = Field(default="RO", description="Board type code")
    paxes: List[Pax] = Field(default_factory=list, description="List of Pax objects assigned to this room")


class Booking(BaseModel):
    """A confirmed/modified/cancelled booking."""
    reference: str = Field(..., description="Unique booking reference")
    status: str = Field(..., pattern=r"^(PENDING|CONFIRMED|AMENDED|CANCELLED|NO_SHOW)$", description="Booking status")
    creation_date: str = Field(..., description="Creation timestamp (ISO 8601)")
    holder: dict = Field(default_factory=dict, description="Holder with name and surname")
    client_reference: str = Field(default="", description="Agency/client reference (idempotency key)")
    rooms: List[BookedRoom] = Field(default_factory=list, description="List of BookedRoom objects")
    total_net: float = Field(default=0.0, ge=0, description="Total net price")
    currency: str = Field(default="EUR", description="Booking currency")
    remark: Optional[str] = Field(default=None, description="Booking remarks")
    tolerance: float = Field(default=0.0, ge=0, description="Accepted price variation margin")
    hotel_code: str = Field(default="", description="Hotel code for this booking")
    checkin_date: str = Field(default="", description="Check-in date")
    checkout_date: str = Field(default="", description="Check-out date")
    rate_class: str = Field(default="NOR", description="Rate class used")
    promotions: List[Promotion] = Field(default_factory=list, description="Promotions applied to this booking")


class HotelBookingScenario(BaseModel):
    """Top-level scenario model holding the complete hotel booking state."""
    current_time: str = Field(default="2024-06-15T12:00:00Z", description="Current time as an ISO-8601 string")

    # Data stores
    destinations: Dict[str, Destination] = Field(default_factory=lambda: _default_destinations())
    hotels: Dict[str, Hotel] = Field(default_factory=lambda: _default_hotels())
    rooms: Dict[str, Dict[str, Room]] = Field(default_factory=lambda: _default_rooms())
    rate_templates: Dict[str, List[dict]] = Field(default_factory=lambda: _default_rate_templates())

    # Runtime state
    rate_key_counter: int = Field(default=0)
    rate_key_registry: Dict[str, dict] = Field(default_factory=dict, description="rate_key -> rate data snapshot")
    valid_rate_keys: Dict[str, float] = Field(default_factory=dict, description="rate_key -> creation timestamp (epoch)")
    checked_rate_keys: List[str] = Field(default_factory=list, description="Rate keys that have been checked (RECHECK)")
    used_rate_keys: List[str] = Field(default_factory=list, description="Rate keys already used in bookings")
    bookings: Dict[str, Booking] = Field(default_factory=dict, description="All bookings keyed by reference")
    booking_counter: int = Field(default=0)
    rate_key_ttl_seconds: float = Field(default=3600.0, description="Rate key TTL in seconds")
    last_search_time: Optional[float] = Field(default=None, description="Timestamp of most recent search_hotels call")
    search_generation: int = Field(default=0, description="Incremented on each search to track newest keys")
    rate_key_search_gen: Dict[str, int] = Field(default_factory=dict, description="rate_key -> search_generation mapping")
    current_search_source_market: Optional[str] = Field(default=None, description="Source market from most recent search")


# ----- Default Data Factories -----

def _default_destinations() -> Dict[str, Destination]:
    return {
        "PMI": Destination(code="PMI", name="Palma de Mallorca", country_code="ES", timezone="Europe/Madrid"),
        "BCN": Destination(code="BCN", name="Barcelona", country_code="ES", timezone="Europe/Madrid"),
        "LIS": Destination(code="LIS", name="Lisbon", country_code="PT", timezone="Europe/Lisbon"),
    }


def _default_hotels() -> Dict[str, Hotel]:
    return {
        "1234": Hotel(code="1234", name="Gran Melia Victoria", category_code="5EST", category_name="5 STARS",
                      destination_code="PMI", latitude="39.5696", longitude="2.6502", currency="EUR"),
        "5678": Hotel(code="5678", name="Iberostar Playa de Palma", category_code="4EST", category_name="4 STARS",
                      destination_code="PMI", latitude="39.5275", longitude="2.7512", currency="EUR"),
        "9012": Hotel(code="9012", name="Hotel Arts Barcelona", category_code="5LUX", category_name="5 STARS LUXURY",
                      destination_code="BCN", latitude="41.3869", longitude="2.1954", currency="EUR"),
        "3456": Hotel(code="3456", name="Four Seasons Ritz Lisbon", category_code="5EST", category_name="5 STARS",
                      destination_code="LIS", latitude="38.7167", longitude="-9.1500", currency="EUR"),
    }


def _default_rooms() -> Dict[str, Dict[str, Room]]:
    rooms: Dict[str, Dict[str, Room]] = {}
    hotel_rooms = {
        "1234": [
            Room(code="DBT.ST", name="Double Standard", hotel_code="1234"),
            Room(code="DBT.SU", name="Double Superior", hotel_code="1234"),
            Room(code="SGL.ST", name="Single Standard", hotel_code="1234"),
        ],
        "5678": [
            Room(code="DBT.ST", name="Double Standard", hotel_code="5678"),
            Room(code="DBT.SU", name="Double Superior", hotel_code="5678"),
            Room(code="SGL.ST", name="Single Standard", hotel_code="5678"),
        ],
        "9012": [
            Room(code="DBT.ST", name="Double Standard", hotel_code="9012"),
            Room(code="DBT.SU", name="Double Superior", hotel_code="9012"),
            Room(code="SUI.PR", name="Presidential Suite", hotel_code="9012"),
        ],
        "3456": [
            Room(code="DBT.ST", name="Double Standard", hotel_code="3456"),
            Room(code="DBT.SU", name="Double Superior", hotel_code="3456"),
        ],
    }
    for h_code, rlist in hotel_rooms.items():
        rooms[h_code] = {r.code: r for r in rlist}
    return rooms


def _cancellation_policy_flexible(checkin_date: str) -> List[dict]:
    checkin = datetime.fromisoformat(checkin_date)
    free_until = (checkin - timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%S")
    penalty_from = checkin.strftime("%Y-%m-%dT%H:%M:%S")
    return [
        {"amount": 0, "from": free_until},
        {"amount": 0, "from": penalty_from},
    ]


def _cancellation_policy_moderate(checkin_date: str) -> List[dict]:
    checkin = datetime.fromisoformat(checkin_date)
    free_until = (checkin - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S")
    penalty_from = checkin.strftime("%Y-%m-%dT%H:%M:%S")
    return [
        {"amount": 0, "from": free_until},
        {"amount": 0, "from": penalty_from},
    ]


def _cancellation_policy_non_refundable() -> List[dict]:
    return [
        {"amount": 0, "from": "2020-01-01T00:00:00"},
    ]


def _default_rate_templates() -> Dict[str, List[dict]]:
    templates: Dict[str, List[dict]] = {}

    templates["1234"] = [
        {
            "hotel_code": "1234", "room_code": "DBT.ST",
            "rate_class": "NOR", "rate_type": "BOOKABLE",
            "net": 150.0, "selling_rate": 200.0, "hotel_mandatory": False,
            "allotment": 10, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "1234", "room_code": "DBT.ST",
            "rate_class": "NOR", "rate_type": "BOOKABLE",
            "net": 180.0, "selling_rate": 240.0, "hotel_mandatory": False,
            "allotment": 8, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "HB", "board_name": "Half Board",
            "cancellation_policies": _cancellation_policy_moderate("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "1234", "room_code": "DBT.ST",
            "rate_class": "NOR", "rate_type": "RECHECK",
            "net": 140.0, "selling_rate": 190.0, "hotel_mandatory": False,
            "allotment": 5, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "1234", "room_code": "DBT.ST",
            "rate_class": "NRF", "rate_type": "BOOKABLE",
            "net": 120.0, "selling_rate": 160.0, "hotel_mandatory": False,
            "allotment": 5, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "RO", "board_name": "Room Only",
            "cancellation_policies": _cancellation_policy_non_refundable(),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "1234", "room_code": "DBT.SU",
            "rate_class": "NOR", "rate_type": "BOOKABLE",
            "net": 200.0, "selling_rate": 280.0, "hotel_mandatory": False,
            "allotment": 6, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "1234", "room_code": "DBT.SU",
            "rate_class": "PROMO", "rate_type": "BOOKABLE",
            "net": 250.0, "selling_rate": 350.0, "hotel_mandatory": True,
            "allotment": 3, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "AI", "board_name": "All Inclusive",
            "cancellation_policies": _cancellation_policy_moderate("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [{"code": "073", "name": "Summer Special"}],
        },
        {
            "hotel_code": "1234", "room_code": "SGL.ST",
            "rate_class": "NOR", "rate_type": "BOOKABLE",
            "net": 100.0, "selling_rate": 140.0, "hotel_mandatory": False,
            "allotment": 10, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 1, "children": 0, "children_ages": [],
            "promotions": [],
        },
    ]

    templates["5678"] = [
        {
            "hotel_code": "5678", "room_code": "DBT.ST",
            "rate_class": "NOR", "rate_type": "BOOKABLE",
            "net": 80.0, "selling_rate": 120.0, "hotel_mandatory": False,
            "allotment": 15, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "5678", "room_code": "DBT.ST",
            "rate_class": "NOR", "rate_type": "BOOKABLE",
            "net": 100.0, "selling_rate": 150.0, "hotel_mandatory": False,
            "allotment": 10, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "HB", "board_name": "Half Board",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "5678", "room_code": "DBT.ST",
            "rate_class": "NEG", "rate_type": "BOOKABLE",
            "net": 70.0, "selling_rate": 110.0, "hotel_mandatory": False,
            "allotment": 5, "payment_type": "DIRECT", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "5678", "room_code": "DBT.SU",
            "rate_class": "NOR", "rate_type": "BOOKABLE",
            "net": 120.0, "selling_rate": 170.0, "hotel_mandatory": False,
            "allotment": 8, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "5678", "room_code": "SGL.ST",
            "rate_class": "NOR", "rate_type": "BOOKABLE",
            "net": 60.0, "selling_rate": 90.0, "hotel_mandatory": False,
            "allotment": 10, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 1, "children": 0, "children_ages": [],
            "promotions": [],
        },
    ]

    templates["9012"] = [
        {
            "hotel_code": "9012", "room_code": "DBT.ST",
            "rate_class": "PUB", "rate_type": "BOOKABLE",
            "net": 250.0, "selling_rate": 350.0, "hotel_mandatory": False,
            "allotment": 8, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_moderate("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "9012", "room_code": "DBT.SU",
            "rate_class": "NOR", "rate_type": "BOOKABLE",
            "net": 300.0, "selling_rate": 420.0, "hotel_mandatory": False,
            "allotment": 5, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "9012", "room_code": "SUI.PR",
            "rate_class": "NOR", "rate_type": "BOOKABLE",
            "net": 800.0, "selling_rate": 1200.0, "hotel_mandatory": False,
            "allotment": 2, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
    ]

    templates["3456"] = [
        {
            "hotel_code": "3456", "room_code": "DBT.ST",
            "rate_class": "NOR", "rate_type": "BOOKABLE",
            "net": 200.0, "selling_rate": 300.0, "hotel_mandatory": False,
            "allotment": 10, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "3456", "room_code": "DBT.ST",
            "rate_class": "NOR", "rate_type": "RECHECK",
            "net": 230.0, "selling_rate": 340.0, "hotel_mandatory": False,
            "allotment": 5, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "HB", "board_name": "Half Board",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
        {
            "hotel_code": "3456", "room_code": "DBT.SU",
            "rate_class": "NOR", "rate_type": "BOOKABLE",
            "net": 280.0, "selling_rate": 400.0, "hotel_mandatory": False,
            "allotment": 6, "payment_type": "AT_WEB", "packaging": False,
            "board_code": "BB", "board_name": "Bed & Breakfast",
            "cancellation_policies": _cancellation_policy_flexible("2024-07-01"),
            "rooms": 1, "adults": 2, "children": 0, "children_ages": [],
            "promotions": [],
        },
    ]

    return templates


DATABASE_SCHEMA = [
    Destination,
    Hotel,
    Room,
    CancellationPolicy,
    Promotion,
    Rate,
    Pax,
    BookedRoom,
    Booking,
    HotelBookingScenario,
]


# ============================================================
# Environment Class
# ============================================================

class HotelBookingLegacy:
    """A hotel reservation platform environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = HotelBookingScenario(**config)

    # ----- Internal helpers -----

    def _now_epoch(self) -> float:
        dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
        return dt.timestamp()

    def _now_aware(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))

    def _now_str(self) -> str:
        return self.config.current_time

    def _generate_rate_key(self) -> str:
        self.config.rate_key_counter += 1
        return f"RK-{uuid.uuid4().hex[:16]}"

    def _generate_booking_reference(self) -> str:
        self.config.booking_counter += 1
        return f"BK-{self.config.booking_counter:06d}"

    def _get_hotel_timezone(self, hotel_code: str) -> str:
        hotel = self.config.hotels.get(hotel_code)
        if not hotel:
            return "UTC"
        dest = self.config.destinations.get(hotel.destination_code)
        return dest.timezone if dest else "UTC"

    def _to_hotel_local(self, dt_utc: datetime, hotel_code: str) -> datetime:
        """Convert a UTC-aware datetime to the hotel's local timezone."""
        tz_name = self._get_hotel_timezone(hotel_code)
        try:
            tz = zoneinfo.ZoneInfo(tz_name)
            return dt_utc.astimezone(tz)
        except (KeyError, zoneinfo.ZoneInfoNotFoundError):
            return dt_utc

    def _parse_naive_to_utc(self, iso_str: str) -> datetime:
        """Parse a possibly-naive ISO string to an aware datetime (treat as UTC if naive)."""
        cleaned = iso_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    def _is_rate_key_valid(self, rate_key: str) -> bool:
        """Check if a rate key is valid: exists, not expired, not used, from latest search."""
        if rate_key not in self.config.valid_rate_keys:
            return False
        if rate_key in self.config.used_rate_keys:
            return False
        key_gen = self.config.rate_key_search_gen.get(rate_key, -1)
        if key_gen != self.config.search_generation:
            del self.config.valid_rate_keys[rate_key]
            return False
        creation_ts = self.config.valid_rate_keys[rate_key]
        now_ts = self._now_epoch()
        if now_ts - creation_ts > self.config.rate_key_ttl_seconds:
            del self.config.valid_rate_keys[rate_key]
            return False
        return True

    def _check_no_show(self, booking: Booking) -> Booking:
        """Transition CONFIRMED/AMENDED bookings to NO_SHOW if checkout has passed."""
        if booking.status in ("CONFIRMED", "AMENDED"):
            try:
                now_utc = self._now_aware()
                checkout = datetime.fromisoformat(booking.checkout_date)
                if checkout.tzinfo is not None:
                    checkout_utc = checkout
                else:
                    checkout_utc = checkout.replace(tzinfo=timezone.utc)
                if now_utc >= checkout_utc:
                    booking.status = "NO_SHOW"
            except (ValueError, TypeError):
                pass
        return booking

    def _compute_cancellation_penalty(self, booking: Booking, cancellation_time_str: str) -> float:
        """Compute cancellation penalty in the hotel's local timezone."""
        if booking.rate_class == "NRF":
            return booking.total_net

        hotel_code = booking.hotel_code
        cancellation_dt_utc = datetime.fromisoformat(cancellation_time_str.replace("Z", "+00:00"))
        cancellation_local = self._to_hotel_local(cancellation_dt_utc, hotel_code)

        total_penalty = 0.0
        for room in booking.rooms:
            rk = room.rate_key
            rate_data = self.config.rate_key_registry.get(rk)
            if not rate_data:
                total_penalty += booking.total_net / max(len(booking.rooms), 1)
                continue

            policies = rate_data.get("cancellation_policies", [])
            if not policies:
                continue

            applicable_policy = None
            applicable_from_ts = datetime.min.replace(tzinfo=timezone.utc)

            for policy in policies:
                p_from = policy.get("from", "")
                try:
                    p_dt = self._parse_naive_to_utc(p_from)
                except (ValueError, TypeError):
                    continue
                p_local = self._to_hotel_local(p_dt, hotel_code)
                if p_local <= cancellation_local and p_local > applicable_from_ts:
                    applicable_from_ts = p_local
                    applicable_policy = policy

            if applicable_policy:
                penalty_amount = applicable_policy.get("amount", 0.0)
                if penalty_amount > 0:
                    total_penalty += penalty_amount

        return total_penalty

    # ----- Helper to build search results -----

    def _build_search_response(self, hotel_codes: List[str], check_in: str, check_out: str,
                               rooms: int, adults: int, children: int, children_ages: Optional[List[int]],
                               board_codes: Optional[List[str]], room_codes: Optional[List[str]],
                               min_rate: Optional[float], max_rate: Optional[float],
                               min_category: Optional[int], max_category: Optional[int]) -> dict:
        """Build the search response. Bumps search_generation so only new keys are valid."""
        self.config.search_generation += 1
        now_ts = self._now_epoch()
        results = []

        for h_code in hotel_codes:
            hotel = self.config.hotels.get(h_code)
            if not hotel:
                continue

            if min_category is not None or max_category is not None:
                try:
                    cat_num = int(hotel.category_code[0]) if hotel.category_code else 0
                except (ValueError, IndexError):
                    cat_num = 0
                if min_category is not None and cat_num < min_category:
                    continue
                if max_category is not None and cat_num > max_category:
                    continue

            hotel_rooms = self.config.rooms.get(h_code, {})
            templates = self.config.rate_templates.get(h_code, [])

            matching_rates = []
            for tmpl in templates:
                if room_codes and tmpl["room_code"] not in room_codes:
                    continue
                if board_codes and tmpl["board_code"] not in board_codes:
                    continue
                if min_rate is not None and tmpl["net"] < min_rate:
                    continue
                if max_rate is not None and tmpl["net"] > max_rate:
                    continue
                if tmpl["rooms"] < rooms:
                    continue
                if tmpl["adults"] < adults:
                    continue
                if tmpl["children"] < children:
                    continue
                if children > 0 and tmpl["children"] < children:
                    continue
                if children_ages and len(children_ages) > tmpl["children"]:
                    continue

                rate_key = self._generate_rate_key()
                registry_entry = copy.deepcopy(tmpl)
                registry_entry["checkin_date"] = check_in
                registry_entry["checkout_date"] = check_out
                registry_entry["search_gen"] = self.config.search_generation
                registry_entry["_original_net"] = tmpl["net"]
                self.config.rate_key_registry[rate_key] = registry_entry
                self.config.valid_rate_keys[rate_key] = now_ts
                self.config.rate_key_search_gen[rate_key] = self.config.search_generation

                rate_dict = copy.deepcopy(tmpl)
                rate_dict["rate_key"] = rate_key
                rate_dict["checkin_date"] = check_in
                rate_dict["checkout_date"] = check_out
                rate_dict["rooms"] = rooms
                rate_dict["adults"] = adults
                rate_dict["children"] = children
                rate_dict["children_ages"] = children_ages or []

                matching_rates.append(rate_dict)

            if not matching_rates:
                continue

            room_rates: Dict[str, List[dict]] = {}
            for rt in matching_rates:
                rc = rt["room_code"]
                if rc not in room_rates:
                    room_rates[rc] = []
                room_rates[rc].append(rt)

            rooms_data = []
            for rc, rrates in room_rates.items():
                room_obj = hotel_rooms.get(rc)
                rooms_data.append({
                    "room": room_obj.model_dump() if room_obj else {"code": rc, "name": rc, "hotel_code": h_code},
                    "rates": rrates,
                })

            results.append({
                "hotel": hotel.model_dump(),
                "rooms": rooms_data,
            })

        self.config.last_search_time = now_ts
        return {"hotels": results}

    # ----- Tools -----

    @tool
    def search_hotels(self, destination_code: Optional[str] = None,
                      hotel_codes: Optional[List[str]] = None,
                      check_in: Optional[str] = None,
                      check_out: Optional[str] = None,
                      rooms: int = 1,
                      adults: int = 2,
                      children: int = 0,
                      children_ages: Optional[List[int]] = None,
                      source_market: Optional[str] = None,
                      currency: str = "EUR",
                      max_hotels: int = 2000,
                      board_codes: Optional[List[str]] = None,
                      room_codes: Optional[List[str]] = None,
                      min_rate: Optional[float] = None,
                      max_rate: Optional[float] = None,
                      min_category: Optional[int] = None,
                      max_category: Optional[int] = None) -> dict:
        """Search hotels by destination or specific hotel codes with filters.

        Args:
            destination_code: Destination code (mutually exclusive with hotel_codes).
            hotel_codes: List of hotel codes (max 2000, mutually exclusive with destination_code).
            check_in: Check-in date YYYY-MM-DD.
            check_out: Check-out date YYYY-MM-DD.
            rooms: Number of rooms (1-8).
            adults: Adults per room (1-9).
            children: Children per room (0-9, must be <= adults).
            children_ages: Ages of children (required if children>0).
            source_market: ISO country code for market-specific pricing.
            currency: Currency (ISO 4217).
            max_hotels: Maximum hotels in response.
            board_codes: Filter by board codes.
            room_codes: Filter by room codes.
            min_rate: Minimum rate filter.
            max_rate: Maximum rate filter.
            min_category: Minimum star rating (1-5).
            max_category: Maximum star rating (1-5).

        Returns:
            Dictionary with list of hotels, each containing rooms and rates.
        """
        if destination_code and hotel_codes:
            return {"error": "destination_code and hotel_codes are mutually exclusive"}
        if not destination_code and not hotel_codes:
            return {"error": "Either destination_code or hotel_codes must be provided"}
        if hotel_codes and len(hotel_codes) > 2000:
            return {"error": "MAX_HOTELS_EXCEEDED: Maximum 2000 hotel codes allowed per search"}
        if children > adults:
            return {"error": "Number of children cannot exceed number of adults"}
        if children > 0 and (not children_ages or len(children_ages) != children):
            return {"error": "children_ages must be provided and match the number of children"}
        if children_ages:
            for age in children_ages:
                if not (0 <= age <= 17):
                    return {"error": f"Invalid child age: {age}. Age must be between 0 and 17"}
        if check_in:
            try:
                ci_date = datetime.strptime(check_in, "%Y-%m-%d").date()
                co_date = datetime.strptime(check_out, "%Y-%m-%d").date() if check_out else None
                now = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00")).date()
                if ci_date < now:
                    return {"error": "Check-in date cannot be in the past"}
                if ci_date > now.replace(year=now.year + 1):
                    return {"error": "Check-in date cannot be more than 365 days in the future"}
                if co_date and (co_date - ci_date).days > 30:
                    return {"error": "Stay length cannot exceed 30 nights"}
                if co_date and co_date <= ci_date:
                    return {"error": "Check-out must be after check-in"}
            except ValueError as e:
                return {"error": f"Invalid date format: {e}"}
        if not (1 <= rooms <= 8):
            return {"error": "Number of rooms must be between 1 and 8"}
        if not (1 <= adults <= 9):
            return {"error": "Number of adults must be between 1 and 9 per room"}
        if not (0 <= children <= 9):
            return {"error": "Number of children must be between 0 and 9 per room"}

        if destination_code:
            dest = self.config.destinations.get(destination_code)
            if not dest:
                return {"error": f"Destination '{destination_code}' not found"}
            h_codes = [hc for hc, h in self.config.hotels.items() if h.destination_code == destination_code]
        else:
            h_codes = [hc for hc in hotel_codes if hc in self.config.hotels]
        if not h_codes:
            return {"hotels": []}
        h_codes = h_codes[:max_hotels]

        self.config.current_search_source_market = source_market

        result = self._build_search_response(
            h_codes, check_in, check_out, rooms, adults, children,
            children_ages, board_codes, room_codes, min_rate, max_rate,
            min_category, max_category
        )
        if source_market:
            result["source_market"] = source_market
        result["currency"] = currency
        return result

    @tool
    def check_rate(self, rate_keys: Optional[List[str]] = None, language: str = "ENG") -> dict:
        """Re-evaluate pricing and availability for RECHECK rates.

        Args:
            rate_keys: Rate keys to check (max 10, must be RECHECK type).
            language: Language for rate comments.

        Returns:
            Dictionary with updated rate info and comments.
        """
        if not rate_keys:
            return {"error": "rate_keys must be provided"}
        if len(rate_keys) > 10:
            return {"error": "MAX_RATES_EXCEEDED: Maximum 10 rate keys allowed per check"}

        results = []
        errors = []

        for rk in rate_keys:
            if rk not in self.config.rate_key_registry:
                errors.append(f"Rate key {rk}: not found")
                continue
            rate_data = self.config.rate_key_registry[rk]
            if rate_data.get("rate_type") != "RECHECK":
                errors.append(f"Rate key {rk}: is not a RECHECK rate (type={rate_data.get('rate_type')})")
                continue
            if not self._is_rate_key_valid(rk):
                errors.append(f"Rate key {rk}: expired, invalid, or not from the most recent search")
                continue

            import random
            delta = random.uniform(-0.05, 0.05)
            new_net = round(rate_data["net"] * (1 + delta), 2)
            new_allotment = max(0, rate_data["allotment"] - random.randint(0, 2))
            rate_data["net"] = new_net
            rate_data["allotment"] = new_allotment
            rate_data["rate_type"] = "BOOKABLE"
            if rk not in self.config.checked_rate_keys:
                self.config.checked_rate_keys.append(rk)

            results.append({
                "rate_key": rk,
                "net": new_net,
                "allotment": new_allotment,
                "rate_type": "BOOKABLE",
                "status": "OK",
                "comments": f"Rate re-checked successfully. Language: {language}",
            })

        response = {"results": results}
        if errors:
            response["errors"] = errors
        return response

    @tool
    def create_booking(self,
                       rate_keys: Optional[List[dict]] = None,
                       holder_name: Optional[str] = None,
                       holder_surname: Optional[str] = None,
                       client_reference: Optional[str] = None,
                       remark: Optional[str] = None,
                       tolerance: float = 0.0,
                       guest_nationality: Optional[str] = None) -> dict:
        """Confirm a hotel reservation.

        Args:
            rate_keys: List of dicts with rate_key, rooms, paxes.
            holder_name: Holder given name (must match lead pax).
            holder_surname: Holder family name.
            client_reference: Unique agency reference (idempotency key).
            remark: Booking remarks (max 2000 chars).
            tolerance: Acceptable price increase margin (in currency units).
            guest_nationality: ISO country code required if source_market was set during search.

        Returns:
            Dictionary with booking reference and status.
        """
        if not rate_keys:
            return {"error": "rate_keys must be provided"}
        if len(rate_keys) > 8:
            return {"error": "Maximum 8 room entries per booking"}
        if not holder_name or not holder_surname:
            return {"error": "holder_name and holder_surname are required"}
        if not client_reference:
            return {"error": "client_reference is required"}
        if remark and len(remark) > 2000:
            return {"error": "Remark exceeds 2000 character limit"}

        # Source market validation
        if self.config.current_search_source_market is not None:
            if not guest_nationality:
                return {"error": "guest_nationality is required because a source_market was set during search"}
            if guest_nationality != self.config.current_search_source_market:
                return {"error": f"Guest nationality '{guest_nationality}' does not match the source market '{self.config.current_search_source_market}' from the search"}

        # Idempotency
        for bk in self.config.bookings.values():
            if bk.client_reference == client_reference and bk.status not in ("CANCELLED",):
                return {
                    "booking_reference": bk.reference,
                    "status": bk.status,
                    "message": "Existing booking found for this client_reference",
                }

        validated_data = []
        first_hotel = None
        first_checkin = None
        first_checkout = None
        total_net = 0.0
        currency = "EUR"
        total_rooms_across_entries = 0

        for idx, rk_entry in enumerate(rate_keys):
            rk = rk_entry.get("rate_key") if isinstance(rk_entry, dict) else rk_entry
            rooms_requested = rk_entry.get("rooms", 1) if isinstance(rk_entry, dict) else 1
            paxes = rk_entry.get("paxes", []) if isinstance(rk_entry, dict) else []

            if not rk:
                return {"error": f"Entry {idx}: rate_key is required"}

            total_rooms_across_entries += rooms_requested
            if total_rooms_across_entries > 8:
                return {"error": "Total number of rooms across all entries cannot exceed 8"}

            if rk in self.config.used_rate_keys:
                return {"error": f"Rate key {rk}: already used in another booking"}
            if not self._is_rate_key_valid(rk):
                return {"error": f"Rate key {rk}: expired or invalid. Please search again."}

            rate_data = self.config.rate_key_registry.get(rk)
            if not rate_data:
                return {"error": f"Rate key {rk}: not found"}

            if rate_data.get("rate_type") == "RECHECK" and rk not in self.config.checked_rate_keys:
                return {"error": f"Rate key {rk}: is RECHECK type and must be checked before booking"}
            if rate_data.get("allotment", 0) < rooms_requested:
                return {"error": f"Rate key {rk}: insufficient allotment"}
            if rate_data.get("packaging", False):
                return {"error": f"Rate key {rk}: opaque/packaged rate cannot be booked alone"}

            # Price change tolerance check
            original_net = rate_data.get("_original_net", rate_data.get("net", 0))
            current_net = rate_data.get("net", 0)
            price_increase = current_net - original_net
            if price_increase > tolerance:
                return {"error": f"PRICE_CHANGED: Net price changed from {original_net} to {current_net}, increase of {price_increase} exceeds tolerance of {tolerance}"}

            # Paxes validation
            if paxes:
                ad_count = sum(1 for p in paxes if p.get("type") == "AD")
                ch_count = sum(1 for p in paxes if p.get("type") == "CH")
                in_count = sum(1 for p in paxes if p.get("type") == "IN")

                if ad_count < 1:
                    return {"error": f"Room {idx + 1}: must have at least 1 adult (AD)"}
                if ad_count > 9:
                    return {"error": f"Room {idx + 1}: maximum 9 adults per room"}
                # Children (CH) cannot exceed adults (AD)
                if ch_count > ad_count:
                    return {"error": f"Room {idx + 1}: number of children (CH) cannot exceed number of adults (AD)"}
                # Infants (IN) cannot exceed adults (AD)
                if in_count > ad_count:
                    return {"error": f"Room {idx + 1}: number of infants (IN) cannot exceed number of adults (AD)"}

                for pax in paxes:
                    pax_type = pax.get("type")
                    pax_age = pax.get("age")
                    if pax_type == "CH" and (pax_age is None or pax_age < 2 or pax_age > 17):
                        return {"error": f"Room {idx + 1}: CH type requires age 2-17"}
                    if pax_type == "IN" and (pax_age is None or pax_age < 0 or pax_age > 1):
                        return {"error": f"Room {idx + 1}: IN type requires age 0-1"}
            else:
                ad_default = rate_data.get("adults", 2)
                ch_default = rate_data.get("children", 0)
                paxes = []
                for i in range(ad_default):
                    paxes.append({"room_id": idx + 1, "type": "AD", "name": "", "surname": "", "age": None})
                for i in range(ch_default):
                    age_list = rate_data.get("children_ages", [])
                    age = age_list[i] if i < len(age_list) else 5
                    paxes.append({"room_id": idx + 1, "type": "CH", "name": "", "surname": "", "age": age})

            # Holder must match first pax of first room
            if idx == 0:
                first_pax = paxes[0] if paxes else {}
                if first_pax.get("name") != holder_name or first_pax.get("surname") != holder_surname:
                    return {"error": "Holder name/surname must exactly match the first pax (lead guest) in the first room"}

            h_code = rate_data.get("hotel_code")
            if first_hotel is None:
                first_hotel = h_code
            elif h_code != first_hotel:
                return {"error": "All rooms in a booking must belong to the same hotel"}

            ci = rate_data.get("checkin_date", "")
            co = rate_data.get("checkout_date", "")
            if first_checkin is None:
                first_checkin = ci
                first_checkout = co
            elif ci != first_checkin or co != first_checkout:
                return {"error": "All rooms in a booking must have the same check-in and check-out dates"}

            room_net = rate_data.get("net", 0) * rooms_requested
            total_net += room_net
            currency = rate_data.get("currency", "EUR") or "EUR"

            validated_data.append({
                "rate_key": rk,
                "rate_data": rate_data,
                "rooms": rooms_requested,
                "paxes": paxes,
                "room_code": rate_data.get("room_code", ""),
                "board_code": rate_data.get("board_code", "RO"),
            })

        ref = self._generate_booking_reference()
        now_str = self._now_str()

        booked_rooms = []
        for vd in validated_data:
            pax_objs = [Pax(**p) for p in vd["paxes"]]
            br = BookedRoom(rate_key=vd["rate_key"], room_code=vd["room_code"],
                            board_code=vd["board_code"], paxes=pax_objs)
            booked_rooms.append(br)

        first_rate_data = validated_data[0]["rate_data"]
        rate_class = first_rate_data.get("rate_class", "NOR")
        promotions = []
        for promo_dict in first_rate_data.get("promotions", []):
            if isinstance(promo_dict, dict):
                promotions.append(Promotion(**promo_dict))

        booking = Booking(
            reference=ref, status="CONFIRMED", creation_date=now_str,
            holder={"name": holder_name, "surname": holder_surname},
            client_reference=client_reference, rooms=booked_rooms,
            total_net=total_net, currency=currency, remark=remark,
            tolerance=tolerance, hotel_code=first_hotel or "",
            checkin_date=first_checkin or "", checkout_date=first_checkout or "",
            rate_class=rate_class, promotions=promotions,
        )
        self.config.bookings[ref] = booking

        for vd in validated_data:
            self.config.used_rate_keys.append(vd["rate_key"])
            if vd["rate_key"] in self.config.rate_key_registry:
                self.config.rate_key_registry[vd["rate_key"]]["allotment"] -= vd["rooms"]

        return {"booking_reference": ref, "status": "CONFIRMED", "total_net": total_net, "currency": currency}

    @tool
    def get_booking(self, booking_reference: Optional[str] = None, language: str = "ENG") -> dict:
        """Retrieve full booking details.

        Args:
            booking_reference: Booking reference.
            language: Language for content.

        Returns:
            Dictionary with full booking details.
        """
        if not booking_reference:
            return {"error": "booking_reference is required"}
        booking = self.config.bookings.get(booking_reference)
        if not booking:
            return {"error": f"Booking {booking_reference} not found"}
        booking = self._check_no_show(booking)
        return {"booking": booking.model_dump()}

    @tool
    def list_bookings(self, status: Optional[str] = None, client_reference: Optional[str] = None,
                      hotel_code: Optional[str] = None, date_from: Optional[str] = None,
                      date_to: Optional[str] = None, page: int = 1, per_page: int = 20) -> dict:
        """List bookings with optional filters.

        Args:
            status: Filter by status.
            client_reference: Filter by client reference.
            hotel_code: Filter by hotel code.
            date_from: Creation date start YYYY-MM-DD.
            date_to: Creation date end YYYY-MM-DD.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Dictionary with paginated list of booking summaries.
        """
        for ref in list(self.config.bookings.keys()):
            self._check_no_show(self.config.bookings[ref])
        per_page = min(per_page, 100)
        bookings_list = list(self.config.bookings.values())
        if status:
            bookings_list = [b for b in bookings_list if b.status == status]
        if client_reference:
            bookings_list = [b for b in bookings_list if b.client_reference == client_reference]
        if hotel_code:
            bookings_list = [b for b in bookings_list if b.hotel_code == hotel_code]
        if date_from:
            df_ts = datetime.fromisoformat(date_from + "T00:00:00Z").timestamp()
            bookings_list = [b for b in bookings_list if datetime.fromisoformat(b.creation_date.replace("Z", "+00:00")).timestamp() >= df_ts]
        if date_to:
            dt_ts = datetime.fromisoformat(date_to + "T23:59:59Z").timestamp()
            bookings_list = [b for b in bookings_list if datetime.fromisoformat(b.creation_date.replace("Z", "+00:00")).timestamp() <= dt_ts]
        bookings_list.sort(key=lambda b: b.creation_date, reverse=True)
        total = len(bookings_list)
        total_pages = max(1, (total + per_page - 1) // per_page)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = bookings_list[start:end]
        summaries = [{
            "reference": b.reference, "status": b.status, "holder": b.holder,
            "client_reference": b.client_reference, "hotel_code": b.hotel_code,
            "checkin_date": b.checkin_date, "checkout_date": b.checkout_date,
            "total_net": b.total_net, "currency": b.currency,
            "creation_date": b.creation_date, "rooms_count": len(b.rooms),
        } for b in page_items]
        return {"bookings": summaries, "page": page, "per_page": per_page, "total": total, "total_pages": total_pages}

    @tool
    def cancel_booking(self, booking_reference: Optional[str] = None, simulate: bool = False) -> dict:
        """Cancel a booking (or simulate penalties).

        Args:
            booking_reference: Booking reference to cancel.
            simulate: If true, returns cancellation conditions without cancelling.

        Returns:
            Dictionary with cancellation result and penalty info.
        """
        if not booking_reference:
            return {"error": "booking_reference is required"}
        booking = self.config.bookings.get(booking_reference)
        if not booking:
            return {"error": f"Booking {booking_reference} not found"}
        booking = self._check_no_show(booking)
        if booking.status in ("CANCELLED", "NO_SHOW"):
            return {"error": f"Booking {booking_reference} is already {booking.status}"}

        cancellation_time = self._now_str()
        penalty = self._compute_cancellation_penalty(booking, cancellation_time)
        if booking.rate_class == "NRF":
            penalty = booking.total_net

        info = {"booking_reference": booking_reference, "current_status": booking.status,
                "penalty": penalty, "currency": booking.currency, "cancellation_time": cancellation_time}
        if simulate:
            return {"simulation": True, **info}
        booking.status = "CANCELLED"
        return {"simulation": False, "status": "CANCELLED", **info}

    @tool
    def modify_booking(self, booking_reference: Optional[str] = None, rooms: Optional[List[dict]] = None,
                       holder_name: Optional[str] = None, holder_surname: Optional[str] = None,
                       remark: Optional[str] = None) -> dict:
        """Modify an existing booking.

        Args:
            booking_reference: Booking to modify.
            rooms: New room assignments.
            holder_name: Updated holder name.
            holder_surname: Updated holder surname.
            remark: Updated remark.

        Returns:
            Dictionary with modification result.
        """
        if not booking_reference:
            return {"error": "booking_reference is required"}
        booking = self.config.bookings.get(booking_reference)
        if not booking:
            return {"error": f"Booking {booking_reference} not found"}
        booking = self._check_no_show(booking)
        if booking.status in ("CANCELLED", "NO_SHOW"):
            return {"error": f"Cannot modify booking in {booking.status} status"}
        if booking.rate_class == "NRF":
            return {"error": "NRF (non-refundable) rate bookings cannot be modified"}
        for promo in booking.promotions:
            if promo.code == "073":
                return {"error": "Booking with promotion code 073 cannot be modified"}

        if rooms is not None:
            new_booked_rooms = []
            for room_entry in rooms:
                rk = room_entry.get("rate_key", "")
                rc = room_entry.get("room_code", "")
                bc = room_entry.get("board_code", "RO")
                paxes_data = room_entry.get("paxes", [])
                pax_objs = [Pax(**p) for p in paxes_data]
                new_booked_rooms.append(BookedRoom(rate_key=rk, room_code=rc, board_code=bc, paxes=pax_objs))
            booking.rooms = new_booked_rooms
        if holder_name is not None:
            booking.holder["name"] = holder_name
        if holder_surname is not None:
            booking.holder["surname"] = holder_surname
        if remark is not None:
            booking.remark = remark
        booking.status = "AMENDED"
        return {"booking_reference": booking_reference, "status": "AMENDED", "message": "Booking modified successfully"}

    @tool
    def generate_voucher(self, booking_reference: Optional[str] = None, format: str = "JSON") -> dict:
        """Generate a voucher for a confirmed booking.

        Args:
            booking_reference: Booking to generate voucher for.
            format: Voucher format (JSON or PDF stub).

        Returns:
            Dictionary with voucher data.
        """
        if not booking_reference:
            return {"error": "booking_reference is required"}
        booking = self.config.bookings.get(booking_reference)
        if not booking:
            return {"error": f"Booking {booking_reference} not found"}
        booking = self._check_no_show(booking)
        if booking.status not in ("CONFIRMED", "AMENDED"):
            return {"error": f"Voucher can only be generated for CONFIRMED or AMENDED bookings, got {booking.status}"}

        hotel = self.config.hotels.get(booking.hotel_code)
        pax_list = []
        for room in booking.rooms:
            for pax in room.paxes:
                pax_list.append({"room_id": pax.room_id, "type": pax.type, "name": pax.name, "surname": pax.surname, "age": pax.age})

        voucher = {
            "voucher_type": format, "booking_reference": booking.reference, "status": booking.status,
            "holder": booking.holder,
            "hotel": hotel.model_dump() if hotel else {"code": booking.hotel_code},
            "checkin_date": booking.checkin_date, "checkout_date": booking.checkout_date,
            "rooms": [{"room_code": r.room_code, "board_code": r.board_code, "paxes": [p.model_dump() for p in r.paxes]} for r in booking.rooms],
            "pax_list": pax_list, "total_net": booking.total_net, "currency": booking.currency,
            "creation_date": booking.creation_date, "remark": booking.remark,
            "payment_info": {"payment_type": "AT_WEB", "status": "PENDING"},
        }
        if format == "JSON":
            return {"voucher": voucher}
        return {"voucher": voucher, "format": format, "content": "PDF stub would be generated"}


TOOL_CLASS = HotelBookingLegacy
