"""
FlightHub — Flight Booking & Reservation System

A flight booking engine that allows users to search for flights, confirm pricing,
add ancillaries, create bookings with traveler details and payment, manage orders
(retrieve, cancel, ticket), and handle exceptions like offer expiry, price changes,
and inventory loss.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic.v1 import validate_arguments

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _parse_iso(dt_str: str) -> datetime:
    """Parse an ISO-8601 datetime string, handling Z suffix."""
    if dt_str.endswith("Z"):
        dt_str = dt_str[:-1] + "+00:00"
    return datetime.fromisoformat(dt_str)


def _format_iso(dt: datetime) -> str:
    """Format a datetime as ISO-8601 with Z suffix."""
    s = dt.isoformat()
    if "+" in s or s.endswith("Z"):
        if "+" in s:
            s = s.rsplit("+", 1)[0] + "Z"
    return s


def _advance_time(current_time: str, minutes: int = 1) -> str:
    """Advance an ISO-8601 time string by the given number of minutes."""
    dt = _parse_iso(current_time) + timedelta(minutes=minutes)
    return _format_iso(dt)


def _add_days(current_time: str, days: int) -> str:
    """Add days to an ISO-8601 time string."""
    dt = _parse_iso(current_time) + timedelta(days=days)
    return _format_iso(dt)


def _decimal_str(value: str) -> str:
    """Normalize a decimal string to two decimal places."""
    d = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{d:.2f}"


def _decimal_add(*values: str) -> str:
    """Add decimal strings and return normalized result."""
    total = Decimal("0")
    for v in values:
        total += Decimal(v)
    return f"{total.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def _decimal_mul(a: str, b: str) -> str:
    """Multiply two decimal strings."""
    d = Decimal(a) * Decimal(b)
    return f"{d.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def _decimal_sub(a: str, b: str) -> str:
    """Subtract b from a."""
    d = Decimal(a) - Decimal(b)
    return f"{d.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def _decimal_gt(a: str, b: str) -> bool:
    """Check if decimal a > decimal b."""
    return Decimal(a) > Decimal(b)


def _decimal_gte(a: str, b: str) -> bool:
    """Check if decimal a >= decimal b."""
    return Decimal(a) >= Decimal(b)


def _percent_change(old_total: str, new_total: str) -> float:
    """Calculate absolute percent change between two totals."""
    if Decimal(old_total) == Decimal("0"):
        return 0.0
    return float(abs((Decimal(new_total) - Decimal(old_total)) / Decimal(old_total)) * 100)


def _generate_id(prefix: str, counter: int) -> str:
    """Generate a deterministic ID string."""
    return f"{prefix}_{counter}"


def _generate_record_locator(counter: int) -> str:
    """Generate a deterministic 6-char alphanumeric record locator."""
    chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    result = []
    n = counter
    for _ in range(6):
        result.append(chars[n % len(chars)])
        n //= len(chars)
    return "".join(result)


def _generate_ticket_number(order_counter: int, traveler_index: int) -> str:
    """Generate a deterministic e-ticket number."""
    base = 100000000000 + order_counter * 100 + traveler_index
    return str(base)


def _extract_order_index(order_id: str) -> int:
    """Extract the numeric index from an order ID like 'ORD_5'."""
    parts = order_id.split("_")
    if len(parts) == 2 and parts[1].isdigit():
        return int(parts[1])
    return 0


# ---------------------------------------------------------------------------
# Reference data — airports
# ---------------------------------------------------------------------------

AIRPORTS_DATA: Dict[str, dict] = {
    "JFK": {"code": "JFK", "name": "John F. Kennedy Intl", "city": "New York", "country": "US", "timezone": "America/New_York"},
    "LGA": {"code": "LGA", "name": "LaGuardia Airport", "city": "New York", "country": "US", "timezone": "America/New_York"},
    "EWR": {"code": "EWR", "name": "Newark Liberty Intl", "city": "Newark", "country": "US", "timezone": "America/New_York"},
    "LAX": {"code": "LAX", "name": "Los Angeles Intl", "city": "Los Angeles", "country": "US", "timezone": "America/Los_Angeles"},
    "ORD": {"code": "ORD", "name": "O'Hare Intl", "city": "Chicago", "country": "US", "timezone": "America/Chicago"},
    "DFW": {"code": "DFW", "name": "Dallas/Fort Worth Intl", "city": "Dallas", "country": "US", "timezone": "America/Chicago"},
    "MIA": {"code": "MIA", "name": "Miami Intl", "city": "Miami", "country": "US", "timezone": "America/New_York"},
    "ATL": {"code": "ATL", "name": "Hartsfield-Jackson", "city": "Atlanta", "country": "US", "timezone": "America/New_York"},
    "SFO": {"code": "SFO", "name": "San Francisco Intl", "city": "San Francisco", "country": "US", "timezone": "America/Los_Angeles"},
    "SEA": {"code": "SEA", "name": "Seattle-Tacoma Intl", "city": "Seattle", "country": "US", "timezone": "America/Los_Angeles"},
    "BOS": {"code": "BOS", "name": "Logan Intl", "city": "Boston", "country": "US", "timezone": "America/New_York"},
    "IAD": {"code": "IAD", "name": "Washington Dulles Intl", "city": "Washington", "country": "US", "timezone": "America/New_York"},
    "DEN": {"code": "DEN", "name": "Denver Intl", "city": "Denver", "country": "US", "timezone": "America/Denver"},
    "LAS": {"code": "LAS", "name": "Harry Reid Intl", "city": "Las Vegas", "country": "US", "timezone": "America/Los_Angeles"},
    "MCO": {"code": "MCO", "name": "Orlando Intl", "city": "Orlando", "country": "US", "timezone": "America/New_York"},
    "LHR": {"code": "LHR", "name": "Heathrow", "city": "London", "country": "GB", "timezone": "Europe/London"},
    "LGW": {"code": "LGW", "name": "Gatwick", "city": "London", "country": "GB", "timezone": "Europe/London"},
    "CDG": {"code": "CDG", "name": "Charles de Gaulle", "city": "Paris", "country": "FR", "timezone": "Europe/Paris"},
    "FRA": {"code": "FRA", "name": "Frankfurt Airport", "city": "Frankfurt", "country": "DE", "timezone": "Europe/Berlin"},
    "AMS": {"code": "AMS", "name": "Amsterdam Schiphol", "city": "Amsterdam", "country": "NL", "timezone": "Europe/Amsterdam"},
    "DXB": {"code": "DXB", "name": "Dubai Intl", "city": "Dubai", "country": "AE", "timezone": "Asia/Dubai"},
    "SIN": {"code": "SIN", "name": "Changi Airport", "city": "Singapore", "country": "SG", "timezone": "Asia/Singapore"},
    "NRT": {"code": "NRT", "name": "Narita Intl", "city": "Tokyo", "country": "JP", "timezone": "Asia/Tokyo"},
    "HKG": {"code": "HKG", "name": "Hong Kong Intl", "city": "Hong Kong", "country": "HK", "timezone": "Asia/Hong_Kong"},
    "ICN": {"code": "ICN", "name": "Incheon Intl", "city": "Seoul", "country": "KR", "timezone": "Asia/Seoul"},
}

# ---------------------------------------------------------------------------
# Reference data — airlines
# ---------------------------------------------------------------------------

AIRLINES_DATA: Dict[str, dict] = {
    "AA": {"code": "AA", "name": "American Airlines", "alliance": "ONEWORLD"},
    "DL": {"code": "DL", "name": "Delta Air Lines", "alliance": "SKYTEAM"},
    "UA": {"code": "UA", "name": "United Airlines", "alliance": "STAR_ALLIANCE"},
    "BA": {"code": "BA", "name": "British Airways", "alliance": "ONEWORLD"},
    "LH": {"code": "LH", "name": "Lufthansa", "alliance": "STAR_ALLIANCE"},
    "EK": {"code": "EK", "name": "Emirates", "alliance": "NONE"},
    "SQ": {"code": "SQ", "name": "Singapore Airlines", "alliance": "STAR_ALLIANCE"},
    "CX": {"code": "CX", "name": "Cathay Pacific", "alliance": "ONEWORLD"},
    "AF": {"code": "AF", "name": "Air France", "alliance": "SKYTEAM"},
    "KL": {"code": "KL", "name": "KLM Royal Dutch Airlines", "alliance": "SKYTEAM"},
    "JL": {"code": "JL", "name": "Japan Airlines", "alliance": "ONEWORLD"},
    "NH": {"code": "NH", "name": "All Nippon Airways", "alliance": "STAR_ALLIANCE"},
    "TK": {"code": "TK", "name": "Turkish Airlines", "alliance": "STAR_ALLIANCE"},
    "QR": {"code": "QR", "name": "Qatar Airways", "alliance": "ONEWORLD"},
    "EY": {"code": "EY", "name": "Etihad Airways", "alliance": "NONE"},
    "AC": {"code": "AC", "name": "Air Canada", "alliance": "STAR_ALLIANCE"},
    "QF": {"code": "QF", "name": "Qantas", "alliance": "ONEWORLD"},
    "IB": {"code": "IB", "name": "Iberia", "alliance": "ONEWORLD"},
    "AZ": {"code": "AZ", "name": "ITA Airways", "alliance": "SKYTEAM"},
    "FR": {"code": "FR", "name": "Ryanair", "alliance": "NONE"},
    "U2": {"code": "U2", "name": "easyJet", "alliance": "NONE"},
    "WN": {"code": "WN", "name": "Southwest Airlines", "alliance": "NONE"},
    "AS": {"code": "AS", "name": "Alaska Airlines", "alliance": "ONEWORLD"},
    "B6": {"code": "B6", "name": "JetBlue Airways", "alliance": "NONE"},
    "F9": {"code": "F9", "name": "Frontier Airlines", "alliance": "NONE"},
    "NK": {"code": "NK", "name": "Spirit Airlines", "alliance": "NONE"},
}

# ---------------------------------------------------------------------------
# Supported payment brands
# ---------------------------------------------------------------------------

SUPPORTED_PAYMENT_BRANDS = ["VISA", "MASTERCARD", "AMEX", "DINERS", "DISCOVER"]

# Airline -> accepted payment brands (some may restrict)
AIRLINE_PAYMENT_BRANDS: Dict[str, List[str]] = {
    "FR": ["VISA", "MASTERCARD", "DISCOVER"],
    "U2": ["VISA", "MASTERCARD"],
    "NK": ["VISA", "MASTERCARD", "DISCOVER"],
    "F9": ["VISA", "MASTERCARD"],
    "WN": ["VISA", "MASTERCARD", "AMEX"],
}

# Routes that are domestic (same country)
DOMESTIC_COUNTRY_PAIRS = {
    ("US", "US"), ("GB", "GB"), ("DE", "DE"), ("FR", "FR"),
    ("JP", "JP"), ("SG", "SG"), ("AE", "AE"), ("HK", "HK"),
    ("KR", "KR"), ("NL", "NL"),
}


# ===========================================================================
# ENTITY MODELS
# ===========================================================================

class Airport(BaseModel):
    """An airport with IATA code and location details."""
    code: str = Field(..., pattern=r"^[A-Z]{3}$", description="IATA airport code (e.g., 'JFK')")
    name: str = Field(..., max_length=100, description="Full airport name")
    city: str = Field(..., max_length=50, description="City name")
    country: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country code")
    timezone: str = Field(..., description="IANA timezone (e.g., 'America/New_York')")


class Airline(BaseModel):
    """An airline with IATA code and alliance."""
    code: str = Field(..., pattern=r"^[0-9A-Z]{2}$", description="IATA airline code (e.g., 'AA')")
    name: str = Field(..., max_length=100, description="Full airline name")
    alliance: str = Field(default="NONE", description="Airline alliance")


class Fee(BaseModel):
    """A fee applied to a fare."""
    amount: str = Field(..., description="Fee amount, decimal >= 0")
    type: str = Field(..., description="Fee category: TICKETING, FORM_OF_PAYMENT, SUPPLIER")

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, v: str) -> str:
        return _decimal_str(v)


class Tax(BaseModel):
    """A tax applied to a fare."""
    amount: str = Field(..., description="Tax amount, decimal >= 0")
    code: str = Field(..., max_length=5, description="Tax code (e.g., 'MX', 'YQ')")

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, v: str) -> str:
        return _decimal_str(v)


class Price(BaseModel):
    """Pricing information for a flight offer or traveler."""
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    base: str = Field(default="0.00", description="Fare without taxes/fees")
    total: str = Field(default="0.00", description="Total with taxes and fees")
    grand_total: str = Field(default="0.00", description="Total including ancillaries")
    fees: List[Fee] = Field(default=[], description="Applicable fees")
    taxes: List[Tax] = Field(default=[], description="Applicable taxes")
    refundable_taxes: str = Field(default="0.00", description="Amount of refundable taxes")
    billing_currency: Optional[str] = Field(default=None, description="Currency used for billing")

    @field_validator("base", "total", "grand_total", "refundable_taxes")
    @classmethod
    def validate_decimal(cls, v: str) -> str:
        return _decimal_str(v)


class Co2Emission(BaseModel):
    """CO2 emission data for a flight segment."""
    weight: int = Field(..., ge=0, description="CO2 weight")
    weight_unit: str = Field(default="KG", description="Unit: KG or LB")
    cabin: str = Field(..., description="Cabin class for this emission calculation")


class Stop(BaseModel):
    """A technical stop during a flight segment."""
    iata_code: str = Field(..., pattern=r"^[A-Z]{3}$", description="Stop airport IATA code")
    duration: str = Field(..., description="ISO 8601 layover duration")
    arrival_at: str = Field(..., description="Local arrival time at stop, ISO 8601")
    departure_at: str = Field(..., description="Local departure time from stop, ISO 8601")


class Segment(BaseModel):
    """A single flight segment within an itinerary."""
    id: str = Field(..., description="Auto-generated segment identifier")
    carrier_code: str = Field(..., pattern=r"^[0-9A-Z]{2}$", description="Marketing airline IATA code")
    flight_number: str = Field(..., max_length=4, description="Flight number")
    operating_carrier_code: str = Field(..., pattern=r"^[0-9A-Z]{2}$", description="Operating airline IATA code")
    departure_iata: str = Field(..., pattern=r"^[A-Z]{3}$", description="Departure airport code")
    departure_terminal: Optional[str] = Field(default=None, max_length=3, description="Departure terminal")
    departure_at: str = Field(..., description="Scheduled departure time (local), ISO 8601")
    arrival_iata: str = Field(..., pattern=r"^[A-Z]{3}$", description="Arrival airport code")
    arrival_terminal: Optional[str] = Field(default=None, max_length=3, description="Arrival terminal")
    arrival_at: str = Field(..., description="Scheduled arrival time (local), ISO 8601")
    duration: str = Field(..., description="ISO 8601 segment flight time")
    aircraft_code: str = Field(..., pattern=r"^[a-zA-Z0-9]{3}$", description="IATA aircraft type code")
    stops: List[Stop] = Field(default=[], description="Intermediate stops")
    co2_emissions: List[Co2Emission] = Field(default=[], description="CO2 emissions data")


class Itinerary(BaseModel):
    """An itinerary containing one or more flight segments."""
    id: str = Field(..., description="Auto-generated itinerary identifier")
    duration: str = Field(..., description="ISO 8601 total journey time")
    segments: List[Segment] = Field(..., min_length=1, description="Flight segments")


class ChargeableBag(BaseModel):
    """Paid checked baggage information."""
    quantity: int = Field(default=0, ge=0, le=9, description="Number of checked bags")


class AdditionalServices(BaseModel):
    """Ancillary services selected for a traveler."""
    chargeable_checked_bags: Optional[ChargeableBag] = Field(default=None, description="Paid baggage")
    chargeable_seat_number: Optional[str] = Field(default=None, max_length=3, description="Selected seat number")


class FareDetail(BaseModel):
    """Per-segment fare breakdown for a traveler."""
    segment_id: str = Field(..., description="References the segment this fare applies to")
    cabin: str = Field(default="ECONOMY", description="Cabin class")
    fare_basis: Optional[str] = Field(default=None, max_length=8, description="Fare basis code")
    booking_class: str = Field(default="Y", description="Booking class code (single uppercase letter)")
    is_allocated: bool = Field(default=False, description="Whether seat is allocated")
    allotment_details: Optional[str] = Field(default=None, description="Allotment information")


class TravelerPricing(BaseModel):
    """Per-traveler pricing breakdown within a flight offer."""
    traveler_id: str = Field(..., description="References a Traveler in the order")
    traveler_type: str = Field(..., description="Type: ADULT, CHILD, HELD_INFANT, SEATED_INFANT")
    fare_option: str = Field(default="STANDARD", description="Fare type: STANDARD, FLEXIBLE, CORPORATE")
    associated_adult_id: Optional[str] = Field(default=None, description="Required if HELD_INFANT")
    price: Price = Field(default_factory=lambda: Price(), description="This traveler's portion of the price")
    fare_details_by_segment: List[FareDetail] = Field(default=[], min_length=1, description="Per-segment fare breakdown")
    additional_services: Optional[AdditionalServices] = Field(default=None, description="Selected ancillaries")


class FlightOffer(BaseModel):
    """A flight offer returned by a search, representing available flights and pricing."""
    id: str = Field(..., description="Unique offer identifier")
    state: str = Field(default="SEARCHED", description="Offer state: SEARCHED, PRICED, CONSUMED, EXPIRED")
    source: str = Field(default="GDS", description="Source: GDS or NDC")
    instant_ticketing_required: bool = Field(default=False, description="Whether ticket must be issued immediately")
    non_homogeneous: bool = Field(default=False, description="Whether travelers may be on different fare classes")
    last_ticketing_date_time: str = Field(..., description="Deadline by which ticket must be issued")
    itineraries: List[Itinerary] = Field(..., min_length=1, max_length=2, description="One-way or round-trip itineraries")
    price: Price = Field(default_factory=lambda: Price(), description="Pricing information")
    traveler_pricings: List[TravelerPricing] = Field(..., min_length=1, max_length=9, description="Per-traveler pricing")
    created_at: str = Field(..., description="When the offer was generated")
    expires_at: str = Field(..., description="When the offer expires")
    priced_at: Optional[str] = Field(default=None, description="When the offer was priced")


class Phone(BaseModel):
    """A phone contact for a traveler or billing contact."""
    device_type: str = Field(default="MOBILE", description="Phone type: MOBILE, LANDLINE, FAX")
    country_calling_code: str = Field(..., max_length=5, description="Country calling code")
    number: str = Field(..., max_length=20, description="Phone number")


class TravelDocument(BaseModel):
    """A travel document (passport, visa, ID card, etc.)."""
    document_type: str = Field(default="PASSPORT", description="Document type")
    number: str = Field(..., max_length=30, description="Document number")
    issuance_country: str = Field(..., pattern=r"^[A-Z]{2}$", description="Issuing country code")
    nationality: str = Field(..., pattern=r"^[A-Z]{2}$", description="Nationality code")
    expiry_date: str = Field(..., description="Expiration date, ISO 8601 date")
    birth_place: Optional[str] = Field(default=None, max_length=100, description="Place of birth")
    issuance_date: Optional[str] = Field(default=None, description="Date issued, ISO 8601 date")
    holder: bool = Field(default=True, description="Whether the traveler is the document holder")


class Traveler(BaseModel):
    """A traveler (passenger) on a flight booking."""
    id: str = Field(..., description="Traveler identifier")
    date_of_birth: str = Field(..., description="Date of birth, ISO 8601 date")
    first_name: str = Field(..., max_length=50, description="Given name")
    last_name: str = Field(..., max_length=50, description="Family name")
    gender: str = Field(..., description="Gender: MALE or FEMALE")
    email_address: str = Field(..., description="Contact email")
    phones: List[Phone] = Field(default=[], description="Contact phone numbers")
    documents: List[TravelDocument] = Field(default=[], description="Travel documents")


class Address(BaseModel):
    """A street address for billing or contact purposes."""
    line_1: str = Field(..., max_length=100, description="Street address line 1")
    line_2: str = Field(default="", max_length=100, description="Street address line 2")
    city: str = Field(..., max_length=50, description="City")
    state_province_code: str = Field(..., max_length=10, description="State or province code")
    postal_code: str = Field(..., max_length=10, description="Postal/ZIP code")
    country_code: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country code")


class BillingContact(BaseModel):
    """Cardholder billing contact details."""
    given_name: str = Field(..., max_length=50, description="Cardholder first name")
    family_name: str = Field(..., max_length=50, description="Cardholder last name")
    email: str = Field(..., description="Cardholder email")
    phone: Optional[Phone] = Field(default=None, description="Cardholder phone")
    address: Address = Field(..., description="Billing address")


class Payment(BaseModel):
    """Payment details for a flight booking."""
    type: str = Field(default="CUSTOMER_CARD", description="Payment method")
    brand: str = Field(..., description="Card brand: VISA, MASTERCARD, AMEX, DINERS, DISCOVER")
    number: str = Field(..., min_length=13, max_length=19, description="Card number (last 4 digits stored)")
    expiration_month: str = Field(..., pattern=r"^(0[1-9]|1[0-2])$", description="Expiration month (01-12)")
    expiration_year: str = Field(..., pattern=r"^20[2-9][0-9]$", description="Expiration year (e.g., '2027')")
    billing_contact: BillingContact = Field(..., description="Billing contact details")


class CancellationInfo(BaseModel):
    """Cancellation details for a flight order."""
    cancelled_at: str = Field(..., description="ISO 8601 datetime when cancelled")
    reason: Optional[str] = Field(default=None, max_length=200, description="Cancellation reason")
    refund_amount: str = Field(default="0.00", description="Refund amount processed")
    refund_currency: str = Field(default="USD", description="Refund currency")
    penalty_amount: str = Field(default="0.00", description="Cancellation penalty charged")


class CancelPenalty(BaseModel):
    """A cancellation penalty window and associated penalty."""
    start: str = Field(..., description="Penalty window start, ISO 8601")
    end: str = Field(..., description="Penalty window end, ISO 8601")
    amount: Optional[str] = Field(default=None, description="Fixed penalty amount")
    nights: Optional[int] = Field(default=None, ge=0, description="Nights penalty")
    percent: Optional[str] = Field(default=None, description="Percentage penalty (e.g., '100%')")
    currency: str = Field(default="USD", description="Penalty currency")


class FlightOrder(BaseModel):
    """A confirmed flight booking/order."""
    id: str = Field(..., description="Unique order identifier")
    record_locator: str = Field(..., description="PNR/airline record locator (6 chars)")
    status: str = Field(default="CONFIRMED", description="Order status")
    flight_offers: List[FlightOffer] = Field(..., min_length=1, description="The flight offers booked")
    travelers: List[Traveler] = Field(..., min_length=1, max_length=9, description="Travelers on the booking")
    payments: List[Payment] = Field(..., min_length=1, description="Payment information")
    queued_for_ticketing: bool = Field(default=False, description="Whether ticketing has been requested")
    ticket_numbers: List[str] = Field(default=[], description="E-ticket numbers (after ticketing)")
    creation_date_time: str = Field(..., description="When the order was created")
    cancellation_info: Optional[CancellationInfo] = Field(default=None, description="Cancellation details")


# ===========================================================================
# MAIN STATE MODEL
# ===========================================================================

class FlightHubState(BaseModel):
    """Top-level state model for the FlightHub environment."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO-8601 string")
    next_offer_id: int = Field(default=1, ge=1, description="Counter for generating offer IDs")
    next_order_id: int = Field(default=1, ge=1, description="Counter for generating order IDs")
    next_traveler_id: int = Field(default=1, ge=1, description="Counter for generating traveler IDs")
    next_segment_id: int = Field(default=1, ge=1, description="Counter for generating segment IDs")
    next_itinerary_id: int = Field(default=1, ge=1, description="Counter for generating itinerary IDs")
    airports: Dict[str, Airport] = Field(default={}, description="Known airports keyed by IATA code")
    airlines: Dict[str, Airline] = Field(default={}, description="Known airlines keyed by IATA code")
    offers: Dict[str, FlightOffer] = Field(default={}, description="Flight offers keyed by offer ID")
    orders: Dict[str, FlightOrder] = Field(default={}, description="Flight orders keyed by order ID")
    used_affiliate_ids: Dict[str, str] = Field(default={}, description="Affiliate reference IDs to order IDs mapping")


DATABASE_SCHEMA = [
    Airport, Airline, Fee, Tax, Price, Co2Emission, Stop, Segment, Itinerary,
    ChargeableBag, AdditionalServices, FareDetail, TravelerPricing, FlightOffer,
    Phone, TravelDocument, Traveler, Address, BillingContact, Payment,
    CancellationInfo, CancelPenalty, FlightOrder, FlightHubState,
]


# ===========================================================================
# ENVIRONMENT CLASS
# ===========================================================================

class FlightHub:
    """Flight booking environment — search, price, book, manage, and ticket flights."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = FlightHubState(**config)
        # Preload reference data if not already loaded
        if not self.config.airports:
            for code, data in AIRPORTS_DATA.items():
                self.config.airports[code] = Airport(**data)
        if not self.config.airlines:
            for code, data in AIRLINES_DATA.items():
                self.config.airlines[code] = Airline(**data)

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _now(self) -> str:
        """Return the current time string."""
        return self.config.current_time

    def _advance(self, minutes: int = 1):
        """Advance current time by the given number of minutes."""
        self.config.current_time = _advance_time(self.config.current_time, minutes)

    def _next_offer_id(self) -> str:
        """Generate the next offer ID."""
        n = self.config.next_offer_id
        self.config.next_offer_id += 1
        return _generate_id("OFR", n)

    def _next_order_id(self) -> str:
        """Generate the next order ID."""
        n = self.config.next_order_id
        self.config.next_order_id += 1
        return _generate_id("ORD", n)

    def _next_traveler_id(self) -> str:
        """Generate the next traveler ID."""
        n = self.config.next_traveler_id
        self.config.next_traveler_id += 1
        return _generate_id("TRV", n)

    def _next_segment_id(self) -> str:
        """Generate the next segment ID."""
        n = self.config.next_segment_id
        self.config.next_segment_id += 1
        return _generate_id("SEG", n)

    def _next_itinerary_id(self) -> str:
        """Generate the next itinerary ID."""
        n = self.config.next_itinerary_id
        self.config.next_itinerary_id += 1
        return _generate_id("ITN", n)

    def _find_offer(self, offer_id: str) -> FlightOffer:
        """Find a flight offer by ID, or raise ValueError."""
        offer = self.config.offers.get(offer_id)
        if offer is None:
            raise ValueError("OFFER_NOT_FOUND")
        return offer

    def _find_order(self, order_id: str) -> FlightOrder:
        """Find a flight order by ID, or raise ValueError."""
        order = self.config.orders.get(order_id)
        if order is None:
            raise ValueError("ORDER_NOT_FOUND")
        return order

    def _check_offer_expired(self, offer: FlightOffer) -> bool:
        """Check if the offer has expired based on current time."""
        if offer.state == "EXPIRED":
            return True
        now = _parse_iso(self._now())
        # Check original last_ticketing_date_time
        if now >= _parse_iso(offer.last_ticketing_date_time):
            return True
        # G48: Check 30-minute pricing validity
        if offer.priced_at is not None:
            priced_dt = _parse_iso(offer.priced_at)
            if now >= priced_dt + timedelta(minutes=30):
                return True
        return False

    def _is_domestic_route(self, origin: str, destination: str) -> bool:
        """Check if a route is domestic (origin and destination in same country)."""
        orig_airport = self.config.airports.get(origin)
        dest_airport = self.config.airports.get(destination)
        if orig_airport and dest_airport:
            return (orig_airport.country, dest_airport.country) in DOMESTIC_COUNTRY_PAIRS
        return False

    def _get_airline_accepted_brands(self, airline_code: str) -> List[str]:
        """Get accepted payment brands for an airline (default all)."""
        return AIRLINE_PAYMENT_BRANDS.get(airline_code, SUPPORTED_PAYMENT_BRANDS)

    def _check_min_connection_time(self, segments: List[Segment]) -> Optional[str]:
        """Check minimum connection times between segments.
        Returns error message if violated, None if OK."""
        for i in range(len(segments) - 1):
            arrival = _parse_iso(segments[i].arrival_at)
            departure = _parse_iso(segments[i + 1].departure_at)
            layover_minutes = (departure - arrival).total_seconds() / 60.0

            # Determine if domestic or international connection
            dep_airport = self.config.airports.get(segments[i].arrival_iata)
            arr_airport = self.config.airports.get(segments[i + 1].departure_iata)
            is_domestic = dep_airport and arr_airport and dep_airport.country == arr_airport.country
            min_required = 45 if is_domestic else 90

            if layover_minutes < min_required:
                return f"Connection time {layover_minutes:.0f}m at {segments[i].arrival_iata} below minimum {min_required}m"
        return None

    def _compute_age_at_departure(self, date_of_birth: str, departure_date: str) -> int:
        """Compute age in years at the departure date."""
        dob = datetime.strptime(date_of_birth, "%Y-%m-%d").date()
        dep = datetime.strptime(departure_date[:10], "%Y-%m-%d").date()
        age = dep.year - dob.year
        if (dep.month, dep.day) < (dob.month, dob.day):
            age -= 1
        return age

    def _resolve_traveler_type(self, traveler: Traveler, departure_date: str) -> str:
        """Determine the traveler type based on age at departure."""
        age = self._compute_age_at_departure(traveler.date_of_birth, departure_date)
        if age >= 12:
            return "ADULT"
        elif age >= 2:
            return "CHILD"
        else:
            return "HELD_INFANT"

    def _calculate_base_price(self, origin: str, destination: str,
                              airline_code: str, cabin: str,
                              departure_date: str) -> str:
        """Calculate a deterministic base price for a route."""
        orig_val = sum(ord(c) for c in origin)
        dest_val = sum(ord(c) for c in destination)
        air_val = sum(ord(c) for c in airline_code)

        # Base varies by route distance (simulated)
        base = 100 + (orig_val + dest_val) % 800 + air_val * 5

        # Cabin multiplier
        cabin_mult = {"ECONOMY": 1.0, "PREMIUM_ECONOMY": 1.5, "BUSINESS": 2.5, "FIRST": 4.0}
        mult = cabin_mult.get(cabin, 1.0)

        total_base = Decimal(str(base)) * Decimal(str(mult))
        return f"{total_base.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"

    def _calculate_taxes_and_fees(self, base: str, currency: str) -> (List[Tax], List[Fee], str):
        """Calculate taxes and fees for a base fare."""
        base_d = Decimal(base)
        tax_amount = _decimal_mul(base, "0.10")
        fee_amount = _decimal_mul(base, "0.02")

        taxes = [Tax(amount=tax_amount, code="YQ")]
        fees = [Fee(amount=fee_amount, type="TICKETING")]
        total = _decimal_add(base, tax_amount, fee_amount)
        return taxes, fees, total

    def _calculate_ancillary_costs(self, additional_services: Optional[AdditionalServices],
                                   currency: str) -> str:
        """Calculate the cost of ancillary services."""
        total = Decimal("0")
        if additional_services:
            if additional_services.chargeable_checked_bags:
                total += Decimal(str(additional_services.chargeable_checked_bags.quantity * 50))
            if additional_services.chargeable_seat_number:
                total += Decimal("25")
        return f"{total.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"

    def _mark_offer_expired(self):
        """Mark any offers that have passed their expiry as EXPIRED."""
        now = _parse_iso(self._now())
        for oid, offer in self.config.offers.items():
            if offer.state not in ("EXPIRED", "CONSUMED"):
                if now >= _parse_iso(offer.last_ticketing_date_time):
                    offer.state = "EXPIRED"

    # -----------------------------------------------------------------------
    # TOOLS
    # -----------------------------------------------------------------------

    @tool
    def search_flights(self, origin: str, destination: str, departure_date: str,
                       return_date: Optional[str] = None,
                       adults: int = 1, children: int = 0, infants: int = 0,
                       travel_class: Optional[str] = None,
                       airline_codes: Optional[str] = None,
                       excluded_airline_codes: Optional[str] = None,
                       non_stop: bool = False,
                       currency_code: str = "USD",
                       max_price: Optional[float] = None,
                       max_results: int = 50) -> dict:
        """Search for available flight offers based on origin, destination, dates, and traveler composition.

        Args:
            origin: IATA origin airport code (e.g., 'JFK').
            destination: IATA destination airport code (e.g., 'LHR').
            departure_date: Departure date in YYYY-MM-DD format.
            return_date: Return date for round-trip (YYYY-MM-DD). Optional.
            adults: Number of adult travelers (1-9). Default 1.
            children: Number of child travelers (0-9). Default 0.
            infants: Number of infant travelers (0-9). Default 0.
            travel_class: Cabin class filter: ECONOMY, PREMIUM_ECONOMY, BUSINESS, FIRST. Optional.
            airline_codes: Comma-separated IATA airline codes to include. Mutually exclusive with excluded_airline_codes.
            excluded_airline_codes: Comma-separated IATA airline codes to exclude. Mutually exclusive with airline_codes.
            non_stop: If true, only return non-stop offers. Default false.
            currency_code: Preferred currency ISO 4217 code. Default 'USD'.
            max_price: Maximum price per traveler. Optional.
            max_results: Maximum number of offers to return (1-250). Default 50.

        Returns:
            Dictionary with list of FlightOffer objects.
        """
        # --- Validation ---
        # G1: Same origin and destination
        if origin == destination:
            return {"error": "INVALID_IATA_CODE", "message": "Origin and destination must differ"}

        # Validate airport codes
        if origin not in self.config.airports:
            return {"error": "INVALID_IATA_CODE", "message": f"Unknown airport code: {origin}"}
        if destination not in self.config.airports:
            return {"error": "INVALID_IATA_CODE", "message": f"Unknown airport code: {destination}"}

        # G2: Mutually exclusive airline filters
        if airline_codes is not None and excluded_airline_codes is not None:
            return {"error": "INCOMPATIBLE_FILTERS", "message": "airline_codes and excluded_airline_codes are mutually exclusive"}

        # G3: Infants must not exceed adults
        if infants > adults:
            return {"error": "TRAVELER_LIMIT_EXCEEDED", "message": "Infants must not exceed adults"}

        # G4: Total seated passengers (adults + children) must not exceed 9
        seated = adults + children
        if seated > 9:
            return {"error": "TRAVELER_LIMIT_EXCEEDED", "message": "Total seated passengers (adults + children) must not exceed 9"}

        # G5: Date validation
        now = _parse_iso(self._now())
        dep_dt = datetime.strptime(departure_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        max_future = now + timedelta(days=365)
        min_future = now + timedelta(hours=2)

        if dep_dt > max_future:
            return {"error": "INVALID_DATE", "message": "Departure date must be within 365 days from today"}
        if dep_dt < min_future:
            return {"error": "INVALID_DATE", "message": "Departure date must be at least 2 hours from now"}

        # G42: Return date must be after departure date
        if return_date:
            ret_dt = datetime.strptime(return_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            if ret_dt <= dep_dt:
                return {"error": "INVALID_DATE", "message": "Return date must be after departure date"}

        # Clamp max_results
        max_results = max(1, min(250, max_results))

        # --- Parse airline filters ---
        included_airlines = []
        excluded_airlines = []
        if airline_codes:
            included_airlines = [c.strip() for c in airline_codes.split(",") if c.strip()]
        if excluded_airline_codes:
            excluded_airlines = [c.strip() for c in excluded_airline_codes.split(",") if c.strip()]

        # --- Generate offers ---
        self._advance(2)  # time passes during search
        now_str = self._now()

        # Determine which airlines to use
        available_airlines = [code for code in self.config.airlines
                              if code in AIRLINES_DATA]

        if included_airlines:
            available_airlines = [a for a in available_airlines if a in included_airlines]
        available_airlines = [a for a in available_airlines if a not in excluded_airlines]

        if not available_airlines:
            # Try to pick some default airlines
            available_airlines = ["AA", "UA", "DL", "BA", "LH"]

        # Generate a deterministic but varied set of offers
        num_offers = min(max_results, min(5, len(available_airlines)))
        cabin_choices = ["ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST"]

        offers = []
        departure_time_base = dep_dt.hour * 60 + dep_dt.minute

        for i in range(num_offers):
            airline = available_airlines[i % len(available_airlines)]
            cabin = travel_class if travel_class else cabin_choices[i % len(cabin_choices)]

            # Offer ID
            offer_id = self._next_offer_id()

            # Generate departure/arrival times
            dep_offset = i * 120  # stagger flights by 2 hours
            dep_hour = (departure_time_base + dep_offset) // 60
            dep_min = (departure_time_base + dep_offset) % 60
            dep_str = f"{departure_date}T{dep_hour:02d}:{dep_min:02d}:00Z"

            # Calculate flight duration
            base_duration_min = 60 + (sum(ord(c) for c in origin) + sum(ord(c) for c in destination)) % 480
            arr_dt = _parse_iso(dep_str) + timedelta(minutes=base_duration_min)
            arr_str = _format_iso(arr_dt)

            dur_hours = base_duration_min // 60
            dur_mins = base_duration_min % 60
            duration_str = f"PT{dur_hours}H{dur_mins}M"

            # Generate segment
            seg_id = self._next_segment_id()
            segment = Segment(
                id=seg_id,
                carrier_code=airline,
                flight_number=str(100 + i),
                operating_carrier_code=airline,
                departure_iata=origin,
                departure_at=dep_str,
                arrival_iata=destination,
                arrival_at=arr_str,
                duration=duration_str,
                aircraft_code="320",
            )

            # Generate itinerary
            itin_id = self._next_itinerary_id()
            itinerary = Itinerary(
                id=itin_id,
                duration=duration_str,
                segments=[segment],
            )

            itineraries = [itinerary]

            # If round-trip, add return itinerary
            if return_date:
                ret_itin_id = self._next_itinerary_id()
                ret_seg_id = self._next_segment_id()
                ret_dep_str = f"{return_date}T{12 + i * 2:02d}:00:00Z"
                ret_arr_dt = _parse_iso(ret_dep_str) + timedelta(minutes=base_duration_min)
                ret_arr_str = _format_iso(ret_arr_dt)

                ret_segment = Segment(
                    id=ret_seg_id,
                    carrier_code=airline,
                    flight_number=str(200 + i),
                    operating_carrier_code=airline,
                    departure_iata=destination,
                    departure_at=ret_dep_str,
                    arrival_iata=origin,
                    arrival_at=ret_arr_str,
                    duration=duration_str,
                    aircraft_code="320",
                )
                ret_itinerary = Itinerary(
                    id=ret_itin_id,
                    duration=duration_str,
                    segments=[ret_segment],
                )
                itineraries.append(ret_itinerary)

            # Calculate pricing
            base_price = self._calculate_base_price(origin, destination, airline, cabin, departure_date)
            taxes, fees, total = self._calculate_taxes_and_fees(base_price, currency_code)
            grand_total = total

            price = Price(
                currency=currency_code,
                base=base_price,
                total=total,
                grand_total=grand_total,
                fees=fees,
                taxes=taxes,
            )

            # Traveller pricing
            total_travelers = adults + children + infants
            traveler_pricings = []
            for t in range(total_travelers):
                t_type = "ADULT"
                if t < adults:
                    t_type = "ADULT"
                elif t < adults + children:
                    t_type = "CHILD"
                else:
                    t_type = "HELD_INFANT"

                traveler_price = Price(
                    currency=currency_code,
                    base=base_price,
                    total=total,
                    grand_total=grand_total,
                    fees=[Fee(amount=f.amount, type=f.type) for f in fees],
                    taxes=[Tax(amount=t.amount, code=t.code) for t in taxes],
                )
                if t_type == "CHILD":
                    child_base = _decimal_mul(base_price, "0.75")
                    child_taxes, child_fees, child_total = self._calculate_taxes_and_fees(child_base, currency_code)
                    traveler_price = Price(
                        currency=currency_code,
                        base=child_base,
                        total=child_total,
                        grand_total=child_total,
                        fees=child_fees,
                        taxes=child_taxes,
                    )
                elif t_type == "HELD_INFANT":
                    infant_base = _decimal_mul(base_price, "0.10")
                    infant_taxes, infant_fees, infant_total = self._calculate_taxes_and_fees(infant_base, currency_code)
                    traveler_price = Price(
                        currency=currency_code,
                        base=infant_base,
                        total=infant_total,
                        grand_total=infant_total,
                        fees=infant_fees,
                        taxes=infant_taxes,
                    )

                fare_detail = FareDetail(
                    segment_id=seg_id,
                    cabin=cabin,
                    booking_class="Y",
                )
                # Add fare details for return segment too
                fare_details = [fare_detail]
                if return_date:
                    fare_details.append(FareDetail(
                        segment_id=ret_seg_id,
                        cabin=cabin,
                        booking_class="Y",
                    ))

                tp = TravelerPricing(
                    traveler_id=f"T{t+1}",
                    traveler_type=t_type,
                    price=traveler_price,
                    fare_details_by_segment=fare_details,
                )
                traveler_pricings.append(tp)

            # Set last_ticketing_date_time based on fare type
            is_instant = (i == 0 and adults > 0)  # first offer is instant-ticketing
            if is_instant:
                last_ticketing = _advance_time(now_str, 120)  # 2 hours for instant
            else:
                last_ticketing = _add_days(now_str, 2)  # 48 hours for standard

            # Price filter
            if max_price is not None and Decimal(total) > Decimal(str(max_price)):
                continue

            # Non-stop filter
            if non_stop and len(itineraries) > 0 and len(itineraries[0].segments) > 0:
                # Already non-stop since we generate direct flights
                pass

            offer = FlightOffer(
                id=offer_id,
                source="GDS",
                instant_ticketing_required=is_instant,
                itineraries=itineraries,
                price=price,
                traveler_pricings=traveler_pricings,
                created_at=now_str,
                expires_at=last_ticketing,
                last_ticketing_date_time=last_ticketing,
            )

            self.config.offers[offer_id] = offer
            offers.append(offer)

        if not offers:
            return {"error": "NO_OFFERS_FOUND", "message": "No flight offers match the search criteria"}

        return {
            "offers": [o.model_dump() for o in offers],
            "currency": currency_code,
        }

    @tool
    def price_flight_offer(self, offer_id: str, traveler_ids: List[str],
                           additional_services: Optional[dict] = None,
                           payment_brand: Optional[str] = None,
                           accept_new_price: bool = False) -> dict:
        """Validate a selected flight offer against live inventory, recalculate pricing, and add ancillaries.

        Args:
            offer_id: ID of a FlightOffer returned by search_flights.
            traveler_ids: Array of traveler IDs (strings) that will be on this booking.
            additional_services: Object mapping traveler_id to ancillary selections.
            payment_brand: Card brand for payment validation (e.g., 'VISA'). Optional.
            accept_new_price: If True, accept any price change and proceed to PRICED state. Default False.

        Returns:
            Dictionary with updated FlightOffer and booking_requirements.
        """
        # Find the offer
        offer = self._find_offer(offer_id)

        # G7: Check if expired
        if self._check_offer_expired(offer):
            return {"error": "OFFER_EXPIRED", "message": "The flight offer has expired"}

        # G8: Check if already priced - if PRICED, return error (must search fresh)
        if offer.state == "PRICED":
            return {"error": "INVALID_OFFER", "message": "Offer has already been priced. A fresh search is required."}

        if offer.state == "CONSUMED":
            return {"error": "INVALID_OFFER", "message": "Offer has already been consumed in a booking"}

        # Must be in SEARCHED state
        if offer.state != "SEARCHED":
            return {"error": "INVALID_OFFER", "message": f"Offer is in {offer.state} state, cannot be priced"}

        # G45: Validate traveler count matches
        expected_count = len(offer.traveler_pricings)
        if len(traveler_ids) != expected_count:
            return {"error": "TRAVELER_MISMATCH", "message": f"Expected {expected_count} travelers, got {len(traveler_ids)}"}

        # Parse additional services
        ancillary_map = {}
        if additional_services:
            for tid, svc in additional_services.items():
                ancillary_map[tid] = svc

        # Recalculate price (simulate small fluctuation)
        old_total = offer.price.total
        base_d = Decimal(offer.price.base)
        # Add small random-like fluctuation (deterministic based on offer id)
        fluctuation = Decimal(str((sum(ord(c) for c in offer_id) % 10) / 100.0))
        new_base = base_d * (Decimal("1") + fluctuation - Decimal("0.05"))
        new_base_str = f"{new_base.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"

        new_taxes, new_fees, new_total = self._calculate_taxes_and_fees(new_base_str, offer.price.currency)

        # Add ancillary costs
        ancillary_total = Decimal("0")
        if ancillary_map:
            for tid, svc in ancillary_map.items():
                bags = svc.get("chargeable_checked_bags", 0)
                seat = svc.get("chargeable_seat_number")
                ancillary_total += Decimal(str(bags * 50))
                if seat:
                    ancillary_total += Decimal("25")
        ancillary_total_str = f"{ancillary_total.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"
        new_grand_total = _decimal_add(new_total, ancillary_total_str)

        # G9: Check price change threshold
        change_pct = _percent_change(old_total, new_total)
        price_changed = change_pct > 5.0 or (offer.instant_ticketing_required and change_pct > 0)
        if price_changed:
            if not accept_new_price:
                # Return the new pricing but don't mark as PRICED - user must accept
                updated_price = Price(
                    currency=offer.price.currency,
                    base=new_base_str,
                    total=new_total,
                    grand_total=new_grand_total,
                    fees=new_fees,
                    taxes=new_taxes,
                )
                return {
                    "error": "PRICE_CHANGED",
                    "message": f"Price has changed by {change_pct:.1f}%",
                    "new_price": updated_price.model_dump(),
                }
            # accept_new_price is True, proceed with pricing using the new price

        # G10: Check ancillary availability
        if ancillary_map:
            for tid, svc in ancillary_map.items():
                seat = svc.get("chargeable_seat_number")
                if seat and seat in ("1A", "1B", "1C", "1D"):  # Some seats are "unavailable"
                    return {
                        "error": "ANCILLARY_UNAVAILABLE",
                        "message": f"Seat {seat} is not available for traveler {tid}",
                        "ancillary": f"seat_{tid}",
                    }

        # Advance time and update the offer
        self._advance(2)
        new_price = Price(
            currency=offer.price.currency,
            base=new_base_str,
            total=new_total,
            grand_total=new_grand_total,
            fees=new_fees,
            taxes=new_taxes,
        )
        offer.price = new_price
        offer.state = "PRICED"
        offer.priced_at = self._now()

        # Update traveler pricings
        for tp in offer.traveler_pricings:
            tp.price = Price(
                currency=offer.price.currency,
                base=new_base_str,
                total=new_total,
                grand_total=new_grand_total,
                fees=new_fees,
                taxes=new_taxes,
            )

        # Apply ancillary selections to traveler pricings
        if ancillary_map:
            for tp in offer.traveler_pricings:
                if tp.traveler_id in ancillary_map:
                    svc_data = ancillary_map[tp.traveler_id]
                    bag = ChargeableBag(quantity=svc_data.get("chargeable_checked_bags", 0))
                    seat = svc_data.get("chargeable_seat_number")
                    tp.additional_services = AdditionalServices(
                        chargeable_checked_bags=bag,
                        chargeable_seat_number=seat,
                    )

        return {
            "offer": offer.model_dump(),
            "booking_requirements": {
                "email_required": True,
                "mobile_phone_required": False,
                "documents_required": not self._is_domestic_route(
                    offer.itineraries[0].segments[0].departure_iata,
                    offer.itineraries[0].segments[0].arrival_iata,
                ),
            },
        }

    @tool
    def create_booking(self, offer_id: str, travelers: List[dict],
                       payment: dict,
                       affiliate_reference_id: Optional[str] = None) -> dict:
        """Create a confirmed flight booking with traveler details and payment.

        Args:
            offer_id: ID of a priced FlightOffer.
            travelers: Array of Traveler objects with full details.
            payment: Payment object with type, brand, number, etc.
            affiliate_reference_id: Unique ID for idempotency. Optional.

        Returns:
            FlightOrder with id, record_locator, status='CONFIRMED', and details.
        """

        # G17: Check duplicate affiliate reference
        if affiliate_reference_id:
            existing_order_id = self.config.used_affiliate_ids.get(affiliate_reference_id)
            if existing_order_id:
                existing_order = self.config.orders.get(existing_order_id)
                if existing_order:
                    return {
                        "error": "DUPLICATE_BOOKING",
                        "message": f"A booking with this affiliate reference already exists",
                        "existing_order_id": existing_order_id,
                    }

        # Find the offer
        offer = self._find_offer(offer_id)

        # G11: Offer must be priced (not SEARCHED)
        if offer.state == "SEARCHED":
            return {"error": "INVALID_OFFER", "message": "Offer must be priced before booking"}

        if offer.state == "CONSUMED":
            return {"error": "INVALID_OFFER", "message": "Offer has already been used in a booking"}

        # G12: Check if expired
        if self._check_offer_expired(offer):
            return {"error": "OFFER_EXPIRED", "message": "The flight offer has expired"}

        # G18: Check booking window - departure must be at least 2 hours from now
        first_segment = offer.itineraries[0].segments[0]
        dep_dt = _parse_iso(first_segment.departure_at)
        now_dt = _parse_iso(self._now())
        if (dep_dt - now_dt).total_seconds() < 7200:
            return {"error": "INVALID_TRAVELER_DETAILS", "message": "Departure is less than 2 hours from now, booking window closed"}

        # G50: Check minimum connection times
        for itin in offer.itineraries:
            if len(itin.segments) > 1:
                conn_error = self._check_min_connection_time(itin.segments)
                if conn_error:
                    return {"error": "INVALID_OFFER", "message": conn_error}

        # Parse travelers
        traveler_objects = []
        for t_data in travelers:
            t_obj = Traveler(**t_data)
            traveler_objects.append(t_obj)

        # G15: Validate infant-adult associations
        for tp in offer.traveler_pricings:
            if tp.traveler_type == "HELD_INFANT":
                if not tp.associated_adult_id:
                    return {"error": "INVALID_TRAVELER_DETAILS", "message": f"Traveler {tp.traveler_id} is HELD_INFANT but has no associated_adult_id"}
                # Verify the associated adult exists
                adult_exists = any(t.id == tp.associated_adult_id for t in traveler_objects)
                if not adult_exists:
                    return {"error": "INVALID_TRAVELER_DETAILS", "message": f"Associated adult {tp.associated_adult_id} not found for infant {tp.traveler_id}"}

        # G13: Check documents for international routes
        is_domestic = self._is_domestic_route(first_segment.departure_iata, first_segment.arrival_iata)
        if not is_domestic:
            for t_obj in traveler_objects:
                has_passport = any(d.document_type == "PASSPORT" for d in t_obj.documents)
                if not has_passport:
                    return {"error": "INVALID_TRAVELER_DETAILS", "message": f"Traveler {t_obj.id} missing passport for international route"}

                # G14: Check passport expiry (at least 6 months beyond trip end)
                # Find the latest date in the itinerary
                latest_date = _parse_iso(first_segment.arrival_at)
                for itin in offer.itineraries:
                    for seg in itin.segments:
                        arr = _parse_iso(seg.arrival_at)
                        if arr > latest_date:
                            latest_date = arr

                for doc in t_obj.documents:
                    if doc.document_type == "PASSPORT":
                        expiry = datetime.strptime(doc.expiry_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                        min_validity = latest_date + timedelta(days=180)
                        if expiry < min_validity:
                            return {
                                "error": "DOCUMENT_EXPIRED",
                                "message": f"Traveler {t_obj.id} passport expires {doc.expiry_date}, less than 6 months after trip",
                            }

        # G16: Check payment brand
        pmt = Payment(**payment)
        if pmt.brand not in SUPPORTED_PAYMENT_BRANDS:
            return {"error": "PAYMENT_FAILED", "message": f"Payment brand {pmt.brand} is not supported"}

        # Check if the operating carrier accepts this brand
        operating_carrier = first_segment.operating_carrier_code
        accepted_brands = self._get_airline_accepted_brands(operating_carrier)
        if pmt.brand not in accepted_brands:
            return {"error": "PAYMENT_FAILED", "message": f"Airline {operating_carrier} does not accept {pmt.brand}"}

        # Advance time and create the order
        self._advance(5)
        order_id = self._next_order_id()
        record_locator = _generate_record_locator(self.config.next_order_id - 1)
        now_str = self._now()

        order = FlightOrder(
            id=order_id,
            record_locator=record_locator,
            status="CONFIRMED",
            flight_offers=[offer],
            travelers=traveler_objects,
            payments=[pmt],
            creation_date_time=now_str,
        )

        self.config.orders[order_id] = order

        # Mark offer as consumed
        offer.state = "CONSUMED"

        # Record affiliate reference
        if affiliate_reference_id:
            self.config.used_affiliate_ids[affiliate_reference_id] = order_id

        return {"order": order.model_dump()}

    @tool
    def get_order(self, order_id: str) -> dict:
        """Retrieve the current state of a flight order.

        Args:
            order_id: Flight order ID.

        Returns:
            Complete FlightOrder object.
        """
        try:
            order = self._find_order(order_id)
            return {"order": order.model_dump()}
        except ValueError:
            return {"error": "ORDER_NOT_FOUND", "message": f"Order {order_id} not found"}

    @tool
    def list_orders(self, status: Optional[str] = None,
                    traveler_email: Optional[str] = None,
                    page: int = 1,
                    per_page: int = 20) -> dict:
        """List flight orders with optional filtering and pagination.

        Args:
            status: Filter by order status. Optional.
            traveler_email: Filter by traveler email. Optional.
            page: Page number (>=1). Default 1.
            per_page: Results per page (1-100). Default 20.

        Returns:
            Paginated list of FlightOrder summaries.
        """
        per_page = max(1, min(100, per_page))
        page = max(1, page)

        orders = list(self.config.orders.values())
        # Sort deterministically by ID
        orders.sort(key=lambda o: o.id)

        # G22: Filter by status
        if status:
            orders = [o for o in orders if o.status == status]

        # G23: Filter by traveler email
        if traveler_email:
            orders = [o for o in orders if any(t.email_address == traveler_email for t in o.travelers)]

        total = len(orders)
        start = (page - 1) * per_page
        end = start + per_page
        page_orders = orders[start:end]

        summaries = []
        for o in page_orders:
            summaries.append({
                "id": o.id,
                "status": o.status,
                "creation_date_time": o.creation_date_time,
                "record_locator": o.record_locator,
            })

        return {
            "orders": summaries,
            "total": total,
            "page": page,
            "per_page": per_page,
            "total_pages": (total + per_page - 1) // per_page if total > 0 else 0,
        }

    @tool
    def cancel_order(self, order_id: str, reason: Optional[str] = None) -> dict:
        """Cancel a flight order and calculate refund.

        Args:
            order_id: Flight order ID.
            reason: Cancellation reason (max 200 chars). Optional.

        Returns:
            Updated FlightOrder with status='CANCELLED' and cancellation_info.
        """
        # G24: Order not found
        try:
            order = self._find_order(order_id)
        except ValueError:
            return {"error": "ORDER_NOT_FOUND", "message": f"Order {order_id} not found"}

        # G25: Already cancelled
        if order.status == "CANCELLED" or order.status == "REFUNDED":
            return {"error": "ORDER_ALREADY_CANCELLED", "message": "Order has already been cancelled"}

        # Determine cancellation policy based on fare option
        # Get the first flight offer's traveler pricings to determine fare option
        fare_option = "STANDARD"
        if order.flight_offers:
            first_offer_data = order.flight_offers[0]
            if isinstance(first_offer_data, dict):
                tps = first_offer_data.get("traveler_pricings", [])
            else:
                tps = first_offer_data.traveler_pricings
            if tps:
                if isinstance(tps[0], dict):
                    fare_option = tps[0].get("fare_option", "STANDARD")
                else:
                    fare_option = tps[0].fare_option

        # Calculate refund
        total_price = "0.00"
        if order.flight_offers:
            first_fo = order.flight_offers[0]
            if isinstance(first_fo, dict):
                total_price = first_fo.get("price", {}).get("total", "0.00")
            else:
                total_price = first_fo.price.total

        # G26: Ticketed orders may have different (higher) penalties
        is_ticketed = order.status == "TICKETED"

        # G27: Calculate penalty and refund
        if fare_option == "FLEXIBLE":
            # Flexible fare: partial penalty based on timing
            penalty_amount = _decimal_mul(total_price, "0.25")  # 25% penalty
            refund_amount = _decimal_sub(total_price, penalty_amount)
        elif fare_option == "CORPORATE":
            # Corporate fare: fully refundable (minus ticketing fee if ticketed)
            if is_ticketed:
                penalty_amount = _decimal_mul(total_price, "0.05")
            else:
                penalty_amount = "0.00"
            refund_amount = _decimal_sub(total_price, penalty_amount)
        else:
            # STANDARD: non-refundable (100% penalty)
            penalty_amount = total_price
            refund_amount = "0.00"

        # If ticketed, higher penalties
        if is_ticketed and fare_option != "CORPORATE":
            penalty_amount = total_price
            refund_amount = "0.00"

        # Advance time before mutation
        self._advance(2)
        now_str = self._now()
        refund_currency = "USD"
        if order.flight_offers:
            first_fo = order.flight_offers[0]
            if isinstance(first_fo, dict):
                refund_currency = first_fo.get("price", {}).get("currency", "USD")
            else:
                refund_currency = first_fo.price.currency

        cancel_info = CancellationInfo(
            cancelled_at=now_str,
            reason=reason,
            refund_amount=refund_amount,
            refund_currency=refund_currency,
            penalty_amount=penalty_amount,
        )
        order.cancellation_info = cancel_info

        # G28: Set status
        if Decimal(refund_amount) > Decimal("0"):
            order.status = "REFUNDED"
        else:
            order.status = "CANCELLED"

        return {"order": order.model_dump()}

    @tool
    def ticket_order(self, order_id: str) -> dict:
        """Issue e-tickets for a confirmed booking.

        Args:
            order_id: Flight order ID.

        Returns:
            Updated FlightOrder with status='TICKETED' and ticket_numbers.
        """
        try:
            order = self._find_order(order_id)
        except ValueError:
            return {"error": "ORDER_NOT_FOUND", "message": f"Order {order_id} not found"}

        # G29: Must be in CONFIRMED state
        if order.status != "CONFIRMED":
            if order.status == "TICKETED":
                return {"error": "ALREADY_TICKETED", "message": "Order has already been ticketed"}
            return {"error": "ORDER_NOT_CONFIRMED", "message": f"Order is in {order.status} state, must be CONFIRMED to ticket"}

        # G30: Already ticketed
        if order.queued_for_ticketing or order.ticket_numbers:
            return {"error": "ALREADY_TICKETED", "message": "Order has already been ticketed"}

        # G31: Check ticketing deadline
        if order.flight_offers:
            first_fo = order.flight_offers[0]
            if isinstance(first_fo, dict):
                last_ticketing = first_fo.get("last_ticketing_date_time", "")
            else:
                last_ticketing = first_fo.last_ticketing_date_time
            if last_ticketing and _parse_iso(self._now()) >= _parse_iso(last_ticketing):
                return {"error": "TICKETING_DEADLINE_PASSED", "message": "Ticketing deadline has passed"}

        # Advance time and generate ticket numbers
        self._advance(3)
        order_index = int(order.id.split("_")[-1]) if "_" in order.id else 0
        ticket_numbers = []
        for i, traveler in enumerate(order.travelers):
            ticket_num = _generate_ticket_number(order_index, i)
            ticket_numbers.append(ticket_num)

        order.ticket_numbers = ticket_numbers
        order.queued_for_ticketing = True
        order.status = "TICKETED"

        return {"order": order.model_dump()}

    @tool
    def modify_ancillaries(self, order_id: str, traveler_id: str,
                           additional_services: dict) -> dict:
        """Modify ancillary services for a traveler on an existing order.

        Args:
            order_id: Flight order ID.
            traveler_id: ID of the traveler whose ancillaries to modify.
            additional_services: New ancillary selections
                (e.g., {"chargeable_checked_bags": 1, "chargeable_seat_number": "8A"}).

        Returns:
            Updated FlightOrder with recalculated pricing.
        """
        try:
            order = self._find_order(order_id)
        except ValueError:
            return {"error": "ORDER_NOT_FOUND", "message": f"Order {order_id} not found"}

        # G33: Cannot modify cancelled order
        if order.status in ("CANCELLED", "REFUNDED"):
            return {"error": "ORDER_CANCELLED", "message": "Cannot modify a cancelled order"}

        # G35: Check seat availability
        seat = additional_services.get("chargeable_seat_number")
        if seat and seat in ("1A", "1B", "1C", "1D"):
            return {"error": "ANCILLARY_UNAVAILABLE", "message": f"Seat {seat} is not available"}

        # Update traveller ancillary selections in flight offers
        for fo in order.flight_offers:
            for tp in fo.traveler_pricings:
                if tp.traveler_id == traveler_id:
                    bags = additional_services.get("chargeable_checked_bags", 0)
                    seat_num = additional_services.get("chargeable_seat_number")
                    bag_obj = ChargeableBag(quantity=bags)
                    tp.additional_services = AdditionalServices(
                        chargeable_checked_bags=bag_obj,
                        chargeable_seat_number=seat_num,
                    )

        # Advance time and recalculate pricing based on ancillary changes
        self._advance(2)
        if order.flight_offers:
            first_fo = order.flight_offers[0]
            old_grand_total = first_fo.price.grand_total

            # Calculate total ancillary cost across all travelers
            current_anc_cost = Decimal("0")
            for tp in first_fo.traveler_pricings:
                if tp.additional_services:
                    if tp.additional_services.chargeable_checked_bags:
                        current_anc_cost += Decimal(str(tp.additional_services.chargeable_checked_bags.quantity * 50))
                    if tp.additional_services.chargeable_seat_number:
                        current_anc_cost += Decimal("25")

            # Old ancillary cost was already part of old_grand_total
            # Reconstruct new grand_total as: (old_grand_total - old_anc_cost) + new_anc_cost
            # But we don't easily know old_anc_cost. Instead: new_total = old_non_anc + new_anc_cost
            # where old_non_anc = old_grand_total - old_anc_cost_for_this_traveler
            # Simpler: compute the delta for this traveler only
            old_tp_anc = Decimal("0")
            for tp in first_fo.traveler_pricings:
                if tp.traveler_id == traveler_id and tp.additional_services:
                    # The OLD additional_services (before we just updated it above)
                    # We already updated above, so we need to compute what it WAS
                    pass

            # Recalculate from scratch - rebuild grand total
            price = first_fo.price
            base_plus_taxes = _decimal_sub(old_grand_total, "0")
            # The old grand_total = base + taxes + fees + ancillaries
            # We know the new ancillary total, so:
            new_grand_total = _decimal_add(price.total, f"{current_anc_cost:.2f}")

            first_fo.price.grand_total = new_grand_total

        return {"order": order.model_dump()}


TOOL_CLASS = FlightHub
