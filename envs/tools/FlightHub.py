from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from src.utils.decorator import tool
import string
import random
from datetime import datetime, timedelta, timezone

# ============================================================
# Database Schema – Pydantic Models
# ============================================================

class Fee(BaseModel):
    amount: str = Field(default="0.00", description="Fee amount as decimal string")
    type: str = Field(default="SUPPLIER", description="Fee type (SUPPLIER, TICKETING, etc.)")


class Tax(BaseModel):
    amount: str = Field(default="0.00", description="Tax amount as decimal string")
    code: str = Field(default="ZZ", description="Tax code (e.g. US, YR, XY)")


class Price(BaseModel):
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    base: str = Field(default="0.00", description="Base fare")
    total: str = Field(default="0.00", description="Total including fees and taxes")
    grand_total: Optional[str] = Field(default=None, description="Grand total (may include additional charges)")
    fees: List[Fee] = Field(default=[], description="List of fees")
    taxes: List[Tax] = Field(default=[], description="List of taxes")


class Segment(BaseModel):
    departure: Dict[str, str] = Field(default={}, description="Departure info: iataCode, at (ISO 8601)")
    arrival: Dict[str, str] = Field(default={}, description="Arrival info: iataCode, at (ISO 8601)")
    carrier_code: str = Field(default="", description="IATA marketing carrier code")
    number: str = Field(default="", description="Flight number")
    aircraft: Dict[str, str] = Field(default={}, description="Aircraft info: code")
    operating: Optional[Dict[str, str]] = Field(default=None, description="Operating carrier info: carrierCode")
    duration: str = Field(default="PT0H", description="Segment duration (ISO 8601 duration)")
    number_of_stops: int = Field(default=0, ge=0, description="Number of intermediate stops")
    id: str = Field(default="", description="Segment identifier")


class Itinerary(BaseModel):
    duration: str = Field(default="PT0H", description="Total itinerary duration (ISO 8601)")
    segments: List[Segment] = Field(default=[], description="Segments making up the itinerary")


class FareDetailsBySegment(BaseModel):
    segment_id: str = Field(default="", description="Segment identifier")
    cabin: str = Field(default="ECONOMY", description="Cabin class")
    fare_basis: str = Field(default="Y", description="Fare basis code")
    class_field: str = Field(default="Y", alias="class", description="Booking class code")
    branded_fare: Optional[str] = Field(default=None, description="Branded fare name")
    included_checked_bags: int = Field(default=0, ge=0, description="Number of free checked bags included")


class AdditionalServices(BaseModel):
    chargeable_checked_bags: int = Field(default=0, ge=0, le=3, description="Number of paid checked bags (max 3)")
    chargeable_seat_number: Optional[str] = Field(default=None, description="Selected seat number")


class TravelerPricing(BaseModel):
    traveler_id: str = Field(default="", description="Traveler identifier")
    fare_option: str = Field(default="STANDARD", description="Fare option (STANDARD, CORPORATE, etc.)")
    traveler_type: str = Field(default="ADULT", description="Traveler type: ADULT, CHILD, HELD_INFANT, SEATED_INFANT")
    price: Price = Field(default=Price(), description="Price for this traveler")
    fare_details_by_segment: List[FareDetailsBySegment] = Field(default=[], description="Fare details per segment")
    associated_adult_id: Optional[str] = Field(default=None, description="For HELD_INFANT, the associated adult traveler ID")
    additional_services: Optional[AdditionalServices] = Field(default=None, description="Ancillary services")


class FlightOffer(BaseModel):
    id: str = Field(default="", description="Unique offer identifier (auto-generated)")
    source: str = Field(default="GDS", description="Source: GDS or NDC")
    instant_ticketing_required: bool = Field(default=False, description="Whether ticket must be issued immediately")
    non_homogeneous: bool = Field(default=False, description="Whether travelers may be on different fare classes")
    last_ticketing_date_time: str = Field(default="", description="ISO 8601 deadline for ticketing")
    itineraries: List[Itinerary] = Field(default=[], description="Itineraries (1 for one-way, 2 for round-trip)")
    price: Price = Field(default=Price(), description="Overall pricing")
    traveler_pricings: List[TravelerPricing] = Field(default=[], description="Per-traveler pricing breakdown")
    created_at: str = Field(default="", description="Timestamp when the offer was generated")
    expires_at: str = Field(default="", description="Timestamp when the offer expires")
    status: str = Field(default="SEARCHED", description="Offer state: SEARCHED, PRICED, EXPIRED, BOOKED")


class Document(BaseModel):
    document_type: str = Field(default="PASSPORT", description="Type: PASSPORT, VISA, ID_CARD, KNOWN_TRAVELER")
    number: str = Field(default="", description="Document number")
    issuance_date: str = Field(default="", description="ISO 8601 date of issuance")
    expiry_date: str = Field(default="", description="ISO 8601 date of expiry")
    issuance_country: str = Field(default="US", description="ISO 3166-1 alpha-2 country code of issuance")
    nationality: str = Field(default="US", description="Nationality country code")
    holder: bool = Field(default=True, description="Whether the traveler is the document holder")


class Phone(BaseModel):
    device_type: str = Field(default="MOBILE", description="Device type: MOBILE, LANDLINE, FAX")
    country_calling_code: str = Field(default="1", description="Country calling code")
    number: str = Field(default="", description="Phone number")


class Traveler(BaseModel):
    id: str = Field(default="", description="Traveler identifier (auto-generated)")
    date_of_birth: str = Field(default="", description="Date of birth (ISO 8601 date)")
    first_name: str = Field(default="", max_length=50, description="Given name (max 50 characters)")
    last_name: str = Field(default="", max_length=50, description="Family name (max 50 characters)")
    gender: str = Field(default="MALE", pattern=r"^(MALE|FEMALE)$", description="Gender: MALE or FEMALE")
    email_address: str = Field(default="", description="Contact email address")
    phones: List[Phone] = Field(default=[], description="Contact phone numbers (0-3)")
    documents: List[Document] = Field(default=[], description="Travel documents (max 3)")
    traveler_type: str = Field(default="ADULT", description="Traveler type: ADULT, CHILD, HELD_INFANT, SEATED_INFANT")
    associated_adult_id: Optional[str] = Field(default=None, description="For HELD_INFANT, references an ADULT traveler in the same booking")


class BillingContact(BaseModel):
    first_name: str = Field(default="", description="Billing first name")
    last_name: str = Field(default="", description="Billing last name")
    email_address: str = Field(default="", description="Billing email")
    phone: str = Field(default="", description="Billing phone number")
    address: Optional[Dict[str, str]] = Field(default=None, description="Billing address as key-value pairs")


class Payment(BaseModel):
    type: str = Field(default="CUSTOMER_CARD", description="Payment method: CUSTOMER_CARD, VIRTUAL_CARD, CORPORATE_CARD, AFFILIATE_COLLECT")
    brand: str = Field(default="VISA", description="Card brand: VISA, MASTERCARD, AMEX, DINERS, DISCOVER")
    number: str = Field(default="", min_length=13, max_length=19, description="Masked card number (last 4 digits stored)")
    expiration_month: str = Field(default="01", pattern=r"^(0[1-9]|1[0-2])$", description="Expiration month (MM)")
    expiration_year: str = Field(default="2027", pattern=r"^\d{4}$", description="Expiration year (e.g., '2027')")
    billing_contact: BillingContact = Field(default=BillingContact(), description="Billing contact details")


class CancellationInfo(BaseModel):
    cancelled_at: str = Field(default="", description="ISO 8601 timestamp of cancellation")
    reason: str = Field(default="", description="Cancellation reason")
    refund_amount: str = Field(default="0.00", description="Refund amount processed")
    refund_currency: str = Field(default="USD", description="ISO 4217 currency code for refund")
    penalty_amount: str = Field(default="0.00", description="Cancellation penalty charged")


class FlightOrder(BaseModel):
    id: str = Field(default="", description="Unique order identifier (auto-generated)")
    record_locator: str = Field(default="", pattern=r"^[A-Z0-9]{6}$", description="PNR / airline record locator (6 alphanumeric)")
    status: str = Field(default="CREATED", description="Status: CREATED, CONFIRMED, TICKETED, CANCELLED, REFUNDED")
    flight_offers: List[FlightOffer] = Field(default=[], description="The flight offers that were booked")
    travelers: List[Traveler] = Field(default=[], description="Travelers on the booking")
    payments: List[Payment] = Field(default=[], description="Payments used for the booking")
    queued_for_ticketing: bool = Field(default=False, description="Whether ticketing has been requested")
    ticket_numbers: List[str] = Field(default=[], description="E-ticket numbers after successful ticketing")
    creation_date_time: str = Field(default="", description="ISO 8601 timestamp of order creation")
    cancellation_info: Optional[CancellationInfo] = Field(default=None, description="Cancellation details if cancelled")


class Airport(BaseModel):
    code: str = Field(default="", pattern=r"^[A-Z]{3}$", description="IATA airport code (3 uppercase letters)")
    name: str = Field(default="", description="Full airport name")
    city: str = Field(default="", description="City name")
    country: str = Field(default="", description="ISO 3166-1 alpha-2 country code")
    timezone: str = Field(default="UTC", description="IANA timezone")


class Airline(BaseModel):
    code: str = Field(default="", pattern=r"^[A-Z0-9]{2}$", description="IATA airline code (2 letters/digits)")
    name: str = Field(default="", description="Full airline name")
    alliance: str = Field(default="NONE", description="Alliance: STAR_ALLIANCE, ONEWORLD, SKYTEAM, NONE")


class CancelPenalty(BaseModel):
    number_of_days_before_departure: int = Field(default=0, ge=0, description="Days before departure for this tier")
    amount: str = Field(default="0.00", description="Penalty amount or percentage as decimal string")
    type: str = Field(default="PERCENTAGE", description="PERCENTAGE or FIXED")


class NonRefundableDateRange(BaseModel):
    start_date: str = Field(default="", description="Start date (ISO 8601 date)")
    end_date: str = Field(default="", description="End date (ISO 8601 date)")
    description: str = Field(default="", description="Description of the blackout period")


class RouteInfo(BaseModel):
    origin: str = Field(default="", description="Origin airport code")
    destination: str = Field(default="", description="Destination airport code")
    airline: str = Field(default="", description="Operating airline code")
    base_price: float = Field(default=0.0, ge=0, description="Base price in USD")
    duration_minutes: int = Field(default=0, ge=0, description="Flight duration in minutes")
    departure_times: List[str] = Field(default=[], description="Available departure times (HH:MM format)")
    aircraft: str = Field(default="", description="Aircraft type code")
    flight_number: int = Field(default=0, ge=0, description="Flight number")


class FlightHubScenario(BaseModel):
    """Top-level scenario model holding the complete environment state."""
    current_time: str = Field(default="2025-06-15T10:00:00Z", description="Current time as ISO 8601 string")
    airports: Dict[str, Airport] = Field(default={}, description="Airport database keyed by IATA code")
    airlines: Dict[str, Airline] = Field(default={}, description="Airline database keyed by IATA code")
    routes: Dict[str, RouteInfo] = Field(default={}, description="Route database keyed by 'ORIG-DEST-AIRLINE'")
    flight_offers: Dict[str, FlightOffer] = Field(default={}, description="Active flight offers keyed by offer ID")
    flight_orders: Dict[str, FlightOrder] = Field(default={}, description="Flight orders keyed by order ID")
    offer_id_counter: int = Field(default=0, ge=0, description="Counter for generating offer IDs")
    order_id_counter: int = Field(default=0, ge=0, description="Counter for generating order IDs")
    traveler_id_counter: int = Field(default=0, ge=0, description="Counter for generating traveler IDs")
    cancellation_penalties: List[CancelPenalty] = Field(default=[
        CancelPenalty(number_of_days_before_departure=60, amount="0.00", type="PERCENTAGE"),
        CancelPenalty(number_of_days_before_departure=30, amount="25.00", type="PERCENTAGE"),
        CancelPenalty(number_of_days_before_departure=14, amount="50.00", type="PERCENTAGE"),
        CancelPenalty(number_of_days_before_departure=0, amount="100.00", type="PERCENTAGE"),
    ], description="Cancellation penalty tiers")
    non_refundable_date_ranges: List[NonRefundableDateRange] = Field(default=[
        NonRefundableDateRange(start_date="2025-12-20", end_date="2026-01-05", description="Christmas / New Year"),
        NonRefundableDateRange(start_date="2025-11-24", end_date="2025-11-30", description="Thanksgiving"),
    ], description="Non-refundable date ranges (holidays)")
    payment_brand_acceptance: Dict[str, List[str]] = Field(default={
        "AA": ["VISA", "MASTERCARD", "AMEX"],
        "UA": ["VISA", "MASTERCARD", "AMEX", "DISCOVER"],
        "DL": ["VISA", "MASTERCARD", "AMEX", "DINERS"],
        "BA": ["VISA", "MASTERCARD", "AMEX", "DISCOVER"],
        "LH": ["VISA", "MASTERCARD", "DINERS"],
        "EK": ["VISA", "MASTERCARD", "AMEX", "DISCOVER"],
        "SQ": ["VISA", "MASTERCARD", "AMEX"],
        "CX": ["VISA", "MASTERCARD", "AMEX", "DINERS"],
        "QF": ["VISA", "MASTERCARD", "AMEX", "DISCOVER"],
        "NH": ["VISA", "MASTERCARD", "AMEX", "DINERS"],
    }, description="Accepted card brands per airline code")
    priced_offers: Dict[str, dict] = Field(default={}, description="Tracking info for priced offers (offer_id -> pricing data)")
    affiliate_references: Dict[str, str] = Field(default={}, description="affiliate_reference_id -> order_id mapping for idempotency")
    seat_map: Dict[str, List[str]] = Field(default={}, description="RouteKey -> list of available seat numbers")
    _default_airports: Dict[str, dict] = {
        "JFK": {"name": "John F. Kennedy International Airport", "city": "New York", "country": "US", "timezone": "America/New_York"},
        "LHR": {"name": "London Heathrow Airport", "city": "London", "country": "GB", "timezone": "Europe/London"},
        "CDG": {"name": "Charles de Gaulle Airport", "city": "Paris", "country": "FR", "timezone": "Europe/Paris"},
        "NRT": {"name": "Narita International Airport", "city": "Tokyo", "country": "JP", "timezone": "Asia/Tokyo"},
        "DXB": {"name": "Dubai International Airport", "city": "Dubai", "country": "AE", "timezone": "Asia/Dubai"},
        "SIN": {"name": "Singapore Changi Airport", "city": "Singapore", "country": "SG", "timezone": "Asia/Singapore"},
        "LAX": {"name": "Los Angeles International Airport", "city": "Los Angeles", "country": "US", "timezone": "America/Los_Angeles"},
        "FRA": {"name": "Frankfurt Airport", "city": "Frankfurt", "country": "DE", "timezone": "Europe/Berlin"},
        "SYD": {"name": "Sydney Kingsford Smith Airport", "city": "Sydney", "country": "AU", "timezone": "Australia/Sydney"},
        "HND": {"name": "Tokyo Haneda Airport", "city": "Tokyo", "country": "JP", "timezone": "Asia/Tokyo"},
        "ORD": {"name": "O'Hare International Airport", "city": "Chicago", "country": "US", "timezone": "America/Chicago"},
        "SFO": {"name": "San Francisco International Airport", "city": "San Francisco", "country": "US", "timezone": "America/Los_Angeles"},
        "MIA": {"name": "Miami International Airport", "city": "Miami", "country": "US", "timezone": "America/New_York"},
        "IST": {"name": "Istanbul Airport", "city": "Istanbul", "country": "TR", "timezone": "Europe/Istanbul"},
        "AMS": {"name": "Amsterdam Airport Schiphol", "city": "Amsterdam", "country": "NL", "timezone": "Europe/Amsterdam"},
    }
    _default_airlines: Dict[str, dict] = {
        "AA": {"name": "American Airlines", "alliance": "ONEWORLD"},
        "UA": {"name": "United Airlines", "alliance": "STAR_ALLIANCE"},
        "DL": {"name": "Delta Air Lines", "alliance": "SKYTEAM"},
        "BA": {"name": "British Airways", "alliance": "ONEWORLD"},
        "LH": {"name": "Lufthansa", "alliance": "STAR_ALLIANCE"},
        "EK": {"name": "Emirates", "alliance": "NONE"},
        "SQ": {"name": "Singapore Airlines", "alliance": "STAR_ALLIANCE"},
        "CX": {"name": "Cathay Pacific", "alliance": "ONEWORLD"},
        "QF": {"name": "Qantas", "alliance": "ONEWORLD"},
        "NH": {"name": "All Nippon Airways", "alliance": "STAR_ALLIANCE"},
    }
    _default_routes: Dict[str, dict] = {
        "JFK-LHR-BA": {"origin": "JFK", "destination": "LHR", "airline": "BA", "base_price": 520.0, "duration_minutes": 420, "departure_times": ["08:00", "14:00", "21:00"], "aircraft": "B77W", "flight_number": 100},
        "JFK-LHR-AA": {"origin": "JFK", "destination": "LHR", "airline": "AA", "base_price": 500.0, "duration_minutes": 415, "departure_times": ["09:00", "15:00", "22:00"], "aircraft": "B789", "flight_number": 104},
        "LHR-JFK-BA": {"origin": "LHR", "destination": "JFK", "airline": "BA", "base_price": 540.0, "duration_minutes": 450, "departure_times": ["07:30", "13:30", "20:30"], "aircraft": "B77W", "flight_number": 101},
        "LHR-JFK-AA": {"origin": "LHR", "destination": "JFK", "airline": "AA", "base_price": 510.0, "duration_minutes": 445, "departure_times": ["08:30", "14:30", "21:30"], "aircraft": "B789", "flight_number": 105},
        "JFK-CDG-DL": {"origin": "JFK", "destination": "CDG", "airline": "DL", "base_price": 480.0, "duration_minutes": 450, "departure_times": ["07:00", "13:00", "20:00"], "aircraft": "A359", "flight_number": 200},
        "CDG-JFK-DL": {"origin": "CDG", "destination": "JFK", "airline": "DL", "base_price": 490.0, "duration_minutes": 480, "departure_times": ["08:00", "14:00", "21:00"], "aircraft": "A359", "flight_number": 201},
        "LAX-HND-NH": {"origin": "LAX", "destination": "HND", "airline": "NH", "base_price": 750.0, "duration_minutes": 660, "departure_times": ["10:00", "22:00"], "aircraft": "B789", "flight_number": 300},
        "HND-LAX-NH": {"origin": "HND", "destination": "LAX", "airline": "NH", "base_price": 770.0, "duration_minutes": 570, "departure_times": ["16:00", "23:00"], "aircraft": "B789", "flight_number": 301},
        "LHR-DXB-EK": {"origin": "LHR", "destination": "DXB", "airline": "EK", "base_price": 600.0, "duration_minutes": 420, "departure_times": ["09:00", "15:00", "22:00"], "aircraft": "A388", "flight_number": 400},
        "DXB-LHR-EK": {"origin": "DXB", "destination": "LHR", "airline": "EK", "base_price": 620.0, "duration_minutes": 450, "departure_times": ["07:00", "13:00", "20:00"], "aircraft": "A388", "flight_number": 401},
        "SIN-NRT-SQ": {"origin": "SIN", "destination": "NRT", "airline": "SQ", "base_price": 550.0, "duration_minutes": 420, "departure_times": ["08:00", "23:00"], "aircraft": "A359", "flight_number": 500},
        "NRT-SIN-SQ": {"origin": "NRT", "destination": "SIN", "airline": "SQ", "base_price": 570.0, "duration_minutes": 450, "departure_times": ["09:00", "22:00"], "aircraft": "A359", "flight_number": 501},
        "FRA-JFK-LH": {"origin": "FRA", "destination": "JFK", "airline": "LH", "base_price": 510.0, "duration_minutes": 480, "departure_times": ["08:00", "14:00", "20:00"], "aircraft": "A343", "flight_number": 600},
        "JFK-FRA-LH": {"origin": "JFK", "destination": "FRA", "airline": "LH", "base_price": 490.0, "duration_minutes": 450, "departure_times": ["07:30", "13:30", "20:30"], "aircraft": "A343", "flight_number": 601},
        "SYD-LAX-QF": {"origin": "SYD", "destination": "LAX", "airline": "QF", "base_price": 850.0, "duration_minutes": 900, "departure_times": ["09:00", "21:00"], "aircraft": "B789", "flight_number": 700},
        "LAX-SYD-QF": {"origin": "LAX", "destination": "SYD", "airline": "QF", "base_price": 870.0, "duration_minutes": 930, "departure_times": ["11:00", "23:00"], "aircraft": "B789", "flight_number": 701},
        "JFK-ORD-AA": {"origin": "JFK", "destination": "ORD", "airline": "AA", "base_price": 180.0, "duration_minutes": 180, "departure_times": ["06:00", "09:00", "12:00", "15:00", "18:00", "21:00"], "aircraft": "B738", "flight_number": 800},
        "ORD-JFK-AA": {"origin": "ORD", "destination": "JFK", "airline": "AA", "base_price": 190.0, "duration_minutes": 165, "departure_times": ["06:30", "09:30", "12:30", "15:30", "18:30", "21:30"], "aircraft": "B738", "flight_number": 801},
        "SFO-JFK-UA": {"origin": "SFO", "destination": "JFK", "airline": "UA", "base_price": 350.0, "duration_minutes": 330, "departure_times": ["06:00", "10:00", "14:00", "18:00", "22:00"], "aircraft": "B739", "flight_number": 900},
        "JFK-SFO-UA": {"origin": "JFK", "destination": "SFO", "airline": "UA", "base_price": 360.0, "duration_minutes": 390, "departure_times": ["07:00", "11:00", "15:00", "19:00", "23:00"], "aircraft": "B739", "flight_number": 901},
        "MIA-LHR-BA": {"origin": "MIA", "destination": "LHR", "airline": "BA", "base_price": 600.0, "duration_minutes": 480, "departure_times": ["09:00", "16:00", "22:00"], "aircraft": "B77W", "flight_number": 110},
        "LHR-MIA-BA": {"origin": "LHR", "destination": "MIA", "airline": "BA", "base_price": 620.0, "duration_minutes": 510, "departure_times": ["08:00", "14:00", "21:00"], "aircraft": "B77W", "flight_number": 111},
        "AMS-JFK-DL": {"origin": "AMS", "destination": "JFK", "airline": "DL", "base_price": 470.0, "duration_minutes": 480, "departure_times": ["08:00", "14:00", "20:00"], "aircraft": "A333", "flight_number": 210},
        "JFK-AMS-DL": {"origin": "JFK", "destination": "AMS", "airline": "DL", "base_price": 460.0, "duration_minutes": 420, "departure_times": ["07:00", "13:00", "19:00"], "aircraft": "A333", "flight_number": 211},
    }

    def __init__(self, **data):
        super().__init__(**data)
        if not self.airports:
            for code, info in self._default_airports.items():
                self.airports[code] = Airport(code=code, **info)
        if not self.airlines:
            for code, info in self._default_airlines.items():
                self.airlines[code] = Airline(code=code, **info)
        if not self.routes:
            for key, info in self._default_routes.items():
                self.routes[key] = RouteInfo(**info)
        if not self.seat_map:
            for route_key in self.routes:
                self.seat_map[route_key] = [f"{r}{c}" for r in "ABCDEFGH" for c in range(1, 31)]
    model_config = {"extra": "allow"}


DATABASE_SCHEMA = [
    Fee, Tax, Price, Segment, Itinerary, FareDetailsBySegment, AdditionalServices,
    TravelerPricing, FlightOffer, Document, Phone, Traveler, BillingContact, Payment,
    CancellationInfo, FlightOrder, Airport, Airline, CancelPenalty, NonRefundableDateRange,
    RouteInfo, FlightHubScenario
]

# ============================================================
# Environment Class
# ============================================================

class FlightHub:
    """Flight booking platform inspired by Amadeus GDS APIs."""

    def __init__(self, config: dict):
        self.config = FlightHubScenario(**config)

    # ---------------------------------------------------------
    # Internal / helper methods
    # ---------------------------------------------------------

    def _now(self) -> datetime:
        return self._parse_dt(self.config.current_time)

    def _format_dt(self, dt: datetime) -> str:
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _parse_dt(self, dt_str: str) -> datetime:
        dt_str = dt_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(dt_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    def _gen_id(self, prefix: str, counter_attr: str) -> str:
        counter = getattr(self.config, counter_attr)
        counter += 1
        setattr(self.config, counter_attr, counter)
        return f"{prefix}{counter:06d}"

    def _gen_offer_id(self) -> str:
        return self._gen_id("OFF", "offer_id_counter")

    def _gen_order_id(self) -> str:
        return self._gen_id("ORD", "order_id_counter")

    def _gen_traveler_id(self) -> str:
        return self._gen_id("TRV", "traveler_id_counter")

    def _gen_record_locator(self) -> str:
        chars = string.ascii_uppercase + string.digits
        return ''.join(random.choices(chars, k=6))

    def _get_airline_for_route(self, route_key: str) -> str:
        parts = route_key.split("-")
        if len(parts) >= 3:
            return parts[-1]
        return ""

    def _find_routes(self, origin: str, destination: str,
                     airline_codes: Optional[set] = None,
                     excluded_codes: Optional[set] = None) -> List[RouteInfo]:
        results = []
        for key, route in self.config.routes.items():
            if route.origin == origin and route.destination == destination:
                if airline_codes and route.airline not in airline_codes:
                    continue
                if excluded_codes and route.airline in excluded_codes:
                    continue
                results.append(route)
        return results

    def _build_segment(self, route: RouteInfo, dep_time_str: str,
                       date_str: str, seg_index: int) -> Segment:
        dep_dt_str = f"{date_str}T{dep_time_str}:00"
        dep_dt = datetime.fromisoformat(dep_dt_str).replace(tzinfo=timezone.utc)
        arr_dt = dep_dt + timedelta(minutes=route.duration_minutes)
        segment_id = f"{seg_index}"
        flight_num_str = f"{route.flight_number + seg_index}"
        return Segment(
            id=segment_id,
            departure={"iataCode": route.origin, "at": self._format_dt(dep_dt)},
            arrival={"iataCode": route.destination, "at": self._format_dt(arr_dt)},
            carrier_code=route.airline, number=flight_num_str,
            aircraft={"code": route.aircraft},
            operating={"carrierCode": route.airline},
            duration=f"PT{route.duration_minutes}M", number_of_stops=0
        )

    def _calc_price(self, base_price: float, traveler_type: str,
                    cabin_multiplier: float = 1.0) -> Price:
        currency = "USD"
        if traveler_type == "CHILD":
            fare = round(base_price * 0.75 * cabin_multiplier, 2)
        elif traveler_type in ("HELD_INFANT", "SEATED_INFANT"):
            fare = round(base_price * 0.10 * cabin_multiplier, 2)
        else:
            fare = round(base_price * cabin_multiplier, 2)
        base_str = f"{fare:.2f}"
        tax_amount = round(fare * 0.11, 2)
        fee_amount = round(fare * 0.03, 2)
        total = round(fare + tax_amount + fee_amount, 2)
        return Price(currency=currency, base=base_str, total=f"{total:.2f}",
                     grand_total=f"{total:.2f}",
                     fees=[Fee(amount=f"{fee_amount:.2f}", type="TICKETING")],
                     taxes=[Tax(amount=f"{tax_amount:.2f}", code="ZZ")])

    def _resolve_cabin_multiplier(self, travel_class: Optional[str]) -> float:
        multipliers = {"ECONOMY": 1.0, "PREMIUM_ECONOMY": 1.5, "BUSINESS": 3.0, "FIRST": 5.0}
        if travel_class:
            return multipliers.get(travel_class.upper(), 1.0)
        return 1.0

    def _get_departure_dt_from_offer(self, offer: FlightOffer) -> Optional[datetime]:
        if not offer.itineraries or not offer.itineraries[0].segments:
            return None
        dep_str = offer.itineraries[0].segments[0].departure.get("at", "")
        if not dep_str:
            return None
        return self._parse_dt(dep_str)

    def _calculate_cancellation_refund(self, offer: FlightOffer,
                                        cancel_time: datetime) -> Dict[str, str]:
        dep_dt = self._get_departure_dt_from_offer(offer)
        if not dep_dt:
            return {"refund_amount": "0.00", "penalty_amount": "0.00", "refund_currency": "USD"}
        dep_date = dep_dt.date()
        cancel_date = cancel_time.date()
        days_before = (dep_date - cancel_date).days
        penalty_pct = 100.0
        for penalty in sorted(self.config.cancellation_penalties,
                               key=lambda p: p.number_of_days_before_departure, reverse=True):
            if days_before >= penalty.number_of_days_before_departure:
                penalty_pct = float(penalty.amount)
                break
        total_price = float(offer.price.total)
        penalty_amount = round(total_price * penalty_pct / 100.0, 2)
        for nr_range in self.config.non_refundable_date_ranges:
            nr_start = datetime.fromisoformat(nr_range.start_date).date()
            nr_end = datetime.fromisoformat(nr_range.end_date).date()
            if nr_start <= dep_date <= nr_end:
                penalty_amount = total_price
                break
        refund_amount = round(max(0, total_price - penalty_amount), 2)
        return {"refund_amount": f"{refund_amount:.2f}", "penalty_amount": f"{penalty_amount:.2f}",
                "refund_currency": "USD"}

    def _validate_documents_for_itinerary(self, travelers: List[Traveler],
                                           offer: FlightOffer) -> Optional[str]:
        if not offer.itineraries:
            return None
        first_seg = offer.itineraries[0].segments[0]
        last_it = offer.itineraries[-1]
        last_seg = last_it.segments[-1]
        origin_code = first_seg.departure.get("iataCode", "")
        dest_code = last_seg.arrival.get("iataCode", "")
        origin_country = self.config.airports.get(origin_code, Airport()).country if origin_code else ""
        dest_country = self.config.airports.get(dest_code, Airport()).country if dest_code else ""
        is_international = origin_country != dest_country and origin_country and dest_country
        if not is_international:
            return None
        last_arrival_str = last_seg.arrival.get("at", "")
        if not last_arrival_str:
            return None
        last_arrival_date = self._parse_dt(last_arrival_str).date()
        for traveler in travelers:
            if traveler.traveler_type == "HELD_INFANT":
                continue
            has_valid_passport = False
            for doc in traveler.documents:
                if doc.document_type == "PASSPORT":
                    expiry = datetime.fromisoformat(doc.expiry_date[:10]).date()
                    if expiry >= last_arrival_date + timedelta(days=180):
                        has_valid_passport = True
                        break
            if not has_valid_passport:
                return "DOCUMENT_EXPIRED"
        return None

    def _check_seat_availability(self, route_key: str, seat_number: str) -> bool:
        return seat_number in self.config.seat_map.get(route_key, [])

    def _allocate_seat(self, route_key: str, seat_number: str) -> bool:
        if not self._check_seat_availability(route_key, seat_number):
            return False
        self.config.seat_map[route_key].remove(seat_number)
        return True

    def _get_route_key_from_offer(self, offer: FlightOffer) -> str:
        if not offer.itineraries or not offer.itineraries[0].segments:
            return ""
        seg = offer.itineraries[0].segments[0]
        return f"{seg.departure.get('iataCode', '')}-{seg.arrival.get('iataCode', '')}-{seg.carrier_code}"

    def _check_currency_consistency(self, offer: FlightOffer) -> Optional[str]:
        currencies = set()
        currencies.add(offer.price.currency)
        for tp in offer.traveler_pricings:
            currencies.add(tp.price.currency)
        if len(currencies) > 1:
            return f"MIXED_CURRENCY: Multiple currencies detected: {', '.join(currencies)}"
        return None

    def _build_traveler_pricings(self, price_per_adult: float, adults: int, children: int,
                                  infants: int, cabin_display: str, segment_id: str,
                                  traveler_start_idx: int) -> tuple:
        """Build traveler pricing list for a given route price. Returns (pricings, grand_total, next_idx)."""
        pricings = []
        grand_total = 0.0
        idx = traveler_start_idx
        for _ in range(adults):
            tp = TravelerPricing(traveler_id=f"t{idx}", traveler_type="ADULT",
                fare_option="STANDARD", price=self._calc_price(price_per_adult, "ADULT", 1.0),
                fare_details_by_segment=[FareDetailsBySegment(segment_id=segment_id, cabin=cabin_display,
                    fare_basis="Y", class_field="Y", included_checked_bags=1)])
            grand_total += float(tp.price.total)
            pricings.append(tp)
            idx += 1
        for _ in range(children):
            tp = TravelerPricing(traveler_id=f"t{idx}", traveler_type="CHILD",
                fare_option="STANDARD", price=self._calc_price(price_per_adult, "CHILD", 1.0),
                fare_details_by_segment=[FareDetailsBySegment(segment_id=segment_id, cabin=cabin_display,
                    fare_basis="YCH", class_field="Y", included_checked_bags=1)])
            grand_total += float(tp.price.total)
            pricings.append(tp)
            idx += 1
        for _ in range(infants):
            tp = TravelerPricing(traveler_id=f"t{idx}", traveler_type="HELD_INFANT",
                fare_option="STANDARD", price=self._calc_price(price_per_adult, "HELD_INFANT", 1.0),
                fare_details_by_segment=[FareDetailsBySegment(segment_id=segment_id, cabin=cabin_display,
                    fare_basis="YIN", class_field="Y", included_checked_bags=0)])
            grand_total += float(tp.price.total)
            pricings.append(tp)
            idx += 1
        return pricings, grand_total, idx

    # ---------------------------------------------------------
    # Agent Tools
    # ---------------------------------------------------------

    @tool
    def search_flights(
        self,
        origin: str,
        destination: str,
        departure_date: str,
        return_date: Optional[str] = None,
        adults: int = 1,
        children: int = 0,
        infants: int = 0,
        travel_class: Optional[str] = None,
        airline_codes: Optional[str] = None,
        excluded_airline_codes: Optional[str] = None,
        non_stop: bool = False,
        currency_code: str = "USD",
        max_price: Optional[float] = None,
        max_results: int = 50
    ) -> dict:
        """Searches for available flight offers based on origin, destination, dates, and traveler composition.

        Args:
            origin: IATA origin airport code (e.g., 'JFK').
            destination: IATA destination airport code (e.g., 'LHR').
            departure_date: Departure date in YYYY-MM-DD format.
            return_date: Return date for round-trip (optional).
            adults: Number of adult travelers (1-9).
            children: Number of children (0-9).
            infants: Number of infants (0-9, must not exceed adults).
            travel_class: Cabin class filter: ECONOMY, PREMIUM_ECONOMY, BUSINESS, FIRST.
            airline_codes: Comma-separated IATA airline codes to include.
            excluded_airline_codes: Comma-separated IATA airline codes to exclude.
            non_stop: Only show non-stop flights.
            currency_code: ISO 4217 currency code for pricing.
            max_price: Maximum price per traveler.
            max_results: Maximum number of offers to return (capped at 250).

        Returns:
            Dictionary with 'data' (list of offers) or 'error' string.
        """
        if origin not in self.config.airports:
            return {"error": f"Unknown origin airport: {origin}"}
        if destination not in self.config.airports:
            return {"error": f"Unknown destination airport: {destination}"}
        if adults < 1 or adults > 9:
            return {"error": "Adults must be between 1 and 9"}
        if children < 0 or children > 9:
            return {"error": "Children must be between 0 and 9"}
        if infants < 0 or infants > 9:
            return {"error": "Infants must be between 0 and 9"}
        if infants > adults:
            return {"error": "Infants must not exceed the number of adults"}
        if adults + children > 9:
            return {"error": "Total seated passengers (adults + children) must not exceed 9"}
        now = self._now()
        try:
            dep_date = datetime.fromisoformat(departure_date).replace(tzinfo=timezone.utc)
        except ValueError:
            return {"error": f"Invalid departure date format: {departure_date}"}
        now_midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if dep_date < now_midnight:
            return {"error": "Departure date cannot be in the past"}
        if dep_date > now + timedelta(days=365):
            return {"error": "Cannot book flights more than 365 days in advance"}
        if (dep_date - now).total_seconds() < 7200:
            return {"error": "Cannot book flights less than 2 hours before departure"}
        if return_date:
            try:
                ret_date = datetime.fromisoformat(return_date).replace(tzinfo=timezone.utc)
            except ValueError:
                return {"error": f"Invalid return date format: {return_date}"}
            if ret_date < dep_date:
                return {"error": "Return date must be after departure date"}
        inc_set: Optional[set] = None
        exc_set: Optional[set] = None
        if airline_codes and excluded_airline_codes:
            return {"error": "INCOMPATIBLE_FILTERS: Cannot specify both airline_codes and excluded_airline_codes"}
        if airline_codes:
            inc_set = set(c.strip() for c in airline_codes.split(","))
            for code in inc_set:
                if code not in self.config.airlines:
                    return {"error": f"Unknown airline code: {code}"}
        if excluded_airline_codes:
            exc_set = set(c.strip() for c in excluded_airline_codes.split(","))
            for code in exc_set:
                if code not in self.config.airlines:
                    return {"error": f"Unknown airline code: {code}"}
        dep_routes = self._find_routes(origin, destination, inc_set, exc_set)
        if not dep_routes:
            return {"error": f"No flights found from {origin} to {destination}"}
        cabin_mult = self._resolve_cabin_multiplier(travel_class)
        max_results = min(max_results, 250)
        cabin_display = travel_class if travel_class else "ECONOMY"
        now_str = self._format_dt(now)
        last_ticketing = now + timedelta(days=1)
        last_ticketing = last_ticketing.replace(hour=23, minute=59, second=0)
        expires_at_str = self._format_dt(last_ticketing)

        # Build one-way offers
        oneway_offers = []
        for route in dep_routes:
            if len(oneway_offers) >= max_results:
                break
            dep_price = round(route.base_price * cabin_mult, 2)
            for dep_time in route.departure_times:
                if len(oneway_offers) >= max_results:
                    break
                segment = self._build_segment(route, dep_time, departure_date, 0)
                itinerary = Itinerary(duration=f"PT{route.duration_minutes}M", segments=[segment])
                tp_list, gt, _ = self._build_traveler_pricings(
                    dep_price, adults, children, infants, cabin_display, "0", 0)
                if max_price is not None:
                    per_traveler = gt / max(1, adults + children + infants)
                    if per_traveler > max_price:
                        continue
                total_str = f"{gt:.2f}"
                offer = FlightOffer(id=self._gen_offer_id(), source="GDS",
                    instant_ticketing_required=False, non_homogeneous=False,
                    last_ticketing_date_time=expires_at_str, itineraries=[itinerary],
                    price=Price(currency=currency_code, base=f"{dep_price:.2f}", total=total_str,
                        grand_total=total_str,
                        fees=[Fee(amount=f"{round(gt * 0.03, 2):.2f}", type="TICKETING")],
                        taxes=[Tax(amount=f"{round(gt * 0.11, 2):.2f}", code="ZZ")]),
                    traveler_pricings=tp_list, created_at=now_str,
                    expires_at=expires_at_str, status="SEARCHED")
                self.config.flight_offers[offer.id] = offer
                oneway_offers.append(offer)

        if not return_date:
            return {"data": [o.model_dump() for o in oneway_offers]}

        # Build round-trip offers by pairing departure + return routes
        ret_routes = self._find_routes(destination, origin, inc_set, exc_set)
        if not ret_routes:
            return {"data": [o.model_dump() for o in oneway_offers[:max_results]]}

        roundtrip_offers = []
        for dep_offer in oneway_offers:
            if len(roundtrip_offers) >= max_results:
                break
            dep_base = float(dep_offer.price.base)
            dep_gt = float(dep_offer.price.total)
            for ret_route in ret_routes:
                if len(roundtrip_offers) >= max_results:
                    break
                ret_price = round(ret_route.base_price * cabin_mult, 2)
                for ret_time in ret_route.departure_times:
                    if len(roundtrip_offers) >= max_results:
                        break
                    ret_segment = self._build_segment(ret_route, ret_time, return_date, 0)
                    ret_itinerary = Itinerary(duration=f"PT{ret_route.duration_minutes}M", segments=[ret_segment])
                    ret_tp_list, ret_gt, _ = self._build_traveler_pricings(
                        ret_price, adults, children, infants, cabin_display, "1", 0)
                    total_combined = round(dep_gt + ret_gt, 2)
                    combined_base = round(dep_base + ret_price, 2)
                    combined_price = Price(currency=currency_code,
                        base=f"{combined_base:.2f}",
                        total=f"{total_combined:.2f}", grand_total=f"{total_combined:.2f}",
                        fees=[Fee(amount=f"{round(total_combined * 0.03, 2):.2f}", type="TICKETING")],
                        taxes=[Tax(amount=f"{round(total_combined * 0.11, 2):.2f}", code="ZZ")])
                    all_tp = []
                    for tp in dep_offer.traveler_pricings:
                        all_tp.append(tp.model_copy(deep=True))
                    for tp in ret_tp_list:
                        all_tp.append(tp)
                    rt_offer = FlightOffer(id=self._gen_offer_id(), source="GDS",
                        instant_ticketing_required=False, non_homogeneous=False,
                        last_ticketing_date_time=expires_at_str,
                        itineraries=[dep_offer.itineraries[0], ret_itinerary],
                        price=combined_price, traveler_pricings=all_tp,
                        created_at=now_str, expires_at=expires_at_str, status="SEARCHED")
                    self.config.flight_offers[rt_offer.id] = rt_offer
                    roundtrip_offers.append(rt_offer)
        return {"data": [o.model_dump() for o in roundtrip_offers[:max_results]]}

    @tool
    def price_flight_offer(
        self,
        offer_id: str,
        traveler_ids: Optional[List[str]] = None,
        additional_services: Optional[dict] = None,
        payment_brand: Optional[str] = None
    ) -> dict:
        """Validates a selected flight offer against live inventory and recalculates pricing.

        If the price has changed (any change when instant_ticketing_required=True, or >5%
        otherwise), the method returns PRICE_CHANGED with the new pricing data. The offer
        remains in SEARCHED status and the user must call confirm_price() to explicitly
        accept the new price before proceeding to booking.

        Args:
            offer_id: ID of a flight offer returned by search_flights.
            traveler_ids: Array of traveler IDs to associate with this pricing.
            additional_services: Ancillary services per traveler, e.g., {'chargeable_checked_bags': 1, 'chargeable_seat_number': '8A'}.
            payment_brand: Card brand for payment validation (VISA, MASTERCARD, AMEX, DINERS, DISCOVER).

        Returns:
            Dictionary with pricing data or error string.
        """
        if offer_id not in self.config.flight_offers:
            return {"error": f"Unknown offer: {offer_id}"}
        offer = self.config.flight_offers[offer_id]
        if offer.status != "SEARCHED":
            if offer.status == "PRICED":
                return {"error": "OFFER_ALREADY_PRICED: This offer has already been priced. A fresh search is required."}
            elif offer.status == "EXPIRED":
                return {"error": "OFFER_EXPIRED: This offer has expired."}
            elif offer.status == "BOOKED":
                return {"error": "OFFER_ALREADY_BOOKED: This offer has already been booked."}
            else:
                return {"error": f"Invalid offer state: {offer.status}"}
        now = self._now()
        expires_at = self._parse_dt(offer.expires_at)
        if now > expires_at:
            offer.status = "EXPIRED"
            return {"error": "OFFER_EXPIRED: The last ticketing date/time has passed."}
        currency_error = self._check_currency_consistency(offer)
        if currency_error:
            return {"error": currency_error}
        random.seed(offer_id + self.config.current_time)
        variation_pct = random.uniform(-0.03, 0.05)
        old_total = float(offer.price.total)
        new_total = round(old_total * (1 + variation_pct), 2)
        price_changed = abs(new_total - old_total) > 0.01
        new_price = offer.price.model_copy(deep=True)
        new_price.total = f"{new_total:.2f}"
        new_price.grand_total = f"{new_total:.2f}"
        if offer.instant_ticketing_required and price_changed:
            return {
                "error": "PRICE_CHANGED",
                "data": {
                    "type": "instant_ticketing",
                    "new_price": new_price.model_dump(),
                    "old_total": old_total,
                    "new_total": new_total,
                    "message": f"Price changed from {old_total} to {new_total}. Use confirm_price() to accept the new price."
                }
            }
        if old_total > 0 and abs(new_total - old_total) / old_total > 0.05:
            return {
                "error": "PRICE_CHANGED",
                "data": {
                    "type": "threshold_exceeded",
                    "new_price": new_price.model_dump(),
                    "old_total": old_total,
                    "new_total": new_total,
                    "message": f"Price changed from {old_total} to {new_total}. Use confirm_price() to accept the new price."
                }
            }
        offer.price.total = f"{new_total:.2f}"
        offer.price.grand_total = f"{new_total:.2f}"
        for tp in offer.traveler_pricings:
            tp_old_total = float(tp.price.total)
            if old_total > 0:
                tp_new_total = round(tp_old_total * (new_total / old_total), 2)
                tp.price.total = f"{tp_new_total:.2f}"
                tp.price.grand_total = f"{tp_new_total:.2f}"
        if additional_services:
            checked_bags = additional_services.get("chargeable_checked_bags", 0)
            seat_number = additional_services.get("chargeable_seat_number")
            if checked_bags > 3:
                return {"error": "Maximum 3 checked bags per traveler"}
            if checked_bags < 0:
                return {"error": "Checked bags cannot be negative"}
            if seat_number:
                route_key = self._get_route_key_from_offer(offer)
                if not route_key:
                    return {"error": "Cannot determine route for seat selection"}
                if not self._check_seat_availability(route_key, seat_number):
                    return {"error": f"Seat {seat_number} is not available on this flight"}
            bag_fee = checked_bags * 50.0
            new_total += bag_fee
            offer.price.total = f"{new_total:.2f}"
            offer.price.grand_total = f"{new_total:.2f}"
            if offer.traveler_pricings:
                tp = offer.traveler_pricings[0]
                tp.additional_services = AdditionalServices(
                    chargeable_checked_bags=checked_bags, chargeable_seat_number=seat_number)
        currency_error = self._check_currency_consistency(offer)
        if currency_error:
            return {"error": currency_error}
        offer.status = "PRICED"
        self.config.priced_offers[offer_id] = {
            "priced_at": self.config.current_time,
            "pricing": offer.price.model_dump(),
            "traveler_pricings": [tp.model_dump() for tp in offer.traveler_pricings]}
        result = {
            "data": {
                "id": offer_id,
                "source": offer.source,
                "instant_ticketing_required": offer.instant_ticketing_required,
                "last_ticketing_date_time": offer.last_ticketing_date_time,
                "itineraries": [it.model_dump() for it in offer.itineraries],
                "price": offer.price.model_dump(),
                "traveler_pricings": [tp.model_dump() for tp in offer.traveler_pricings]
            }
        }
        if payment_brand:
            route_key = self._get_route_key_from_offer(offer)
            airline_code = self._get_airline_for_route(route_key) if route_key else ""
            if airline_code and airline_code in self.config.payment_brand_acceptance:
                accepted = self.config.payment_brand_acceptance[airline_code]
                if payment_brand not in accepted:
                    result["payment_warning"] = f"Brand {payment_brand} may not be accepted by {airline_code}"
            result["payment_brand_validated"] = payment_brand
        return result

    @tool
    def confirm_price(self, offer_id: str) -> dict:
        """Explicitly accepts a price change and marks the offer as PRICED with the updated pricing.

        Must be called after price_flight_offer returns PRICE_CHANGED. The offer must still
        be in SEARCHED status and not expired. On success, the offer transitions to PRICED
        and can be used with create_booking.

        Args:
            offer_id: ID of a flight offer that returned PRICE_CHANGED.

        Returns:
            Dictionary with confirmed pricing data or error string.
        """
        if offer_id not in self.config.flight_offers:
            return {"error": f"Unknown offer: {offer_id}"}
        offer = self.config.flight_offers[offer_id]
        if offer.status != "SEARCHED":
            if offer.status == "PRICED":
                return {"error": "OFFER_ALREADY_PRICED"}
            elif offer.status == "EXPIRED":
                return {"error": "OFFER_EXPIRED"}
            elif offer.status == "BOOKED":
                return {"error": "OFFER_ALREADY_BOOKED"}
            else:
                return {"error": f"Invalid offer state: {offer.status}"}
        now = self._now()
        expires_at = self._parse_dt(offer.expires_at)
        if now > expires_at:
            offer.status = "EXPIRED"
            return {"error": "OFFER_EXPIRED"}
        random.seed(offer_id + self.config.current_time)
        variation_pct = random.uniform(-0.03, 0.05)
        old_total = float(offer.price.total)
        new_total = round(old_total * (1 + variation_pct), 2)
        offer.price.total = f"{new_total:.2f}"
        offer.price.grand_total = f"{new_total:.2f}"
        for tp in offer.traveler_pricings:
            tp_old_total = float(tp.price.total)
            if old_total > 0:
                tp_new_total = round(tp_old_total * (new_total / old_total), 2)
                tp.price.total = f"{tp_new_total:.2f}"
                tp.price.grand_total = f"{tp_new_total:.2f}"
        offer.status = "PRICED"
        self.config.priced_offers[offer_id] = {
            "priced_at": self.config.current_time,
            "pricing": offer.price.model_dump(),
            "traveler_pricings": [tp.model_dump() for tp in offer.traveler_pricings]}
        return {
            "data": {
                "id": offer_id,
                "status": "PRICED",
                "price": offer.price.model_dump(),
                "message": "Price accepted. The offer is now ready for booking."
            }
        }

    @tool
    def create_booking(
        self,
        offer_id: str,
        travelers: List[dict],
        payment: dict,
        affiliate_reference_id: Optional[str] = None
    ) -> dict:
        """Creates a confirmed flight booking.

        Validates offer state, traveler details (documents, DOB, associated adults for
        HELD_INFANT), currency consistency, booking window constraints, and payment.

        Args:
            offer_id: ID of a priced flight offer.
            travelers: Array of Traveler objects with full details.
            payment: Payment object with type, brand, number, expiration, billing contact.
            affiliate_reference_id: Unique ID to prevent duplicate bookings (idempotency key).

        Returns:
            Dictionary with FlightOrder data or error string.
        """
        if affiliate_reference_id:
            if affiliate_reference_id in self.config.affiliate_references:
                existing_order_id = self.config.affiliate_references[affiliate_reference_id]
                return {
                    "error": "DUPLICATE_BOOKING",
                    "data": {
                        "existing_order_id": existing_order_id,
                        "message": f"A booking with reference '{affiliate_reference_id}' already exists (Order {existing_order_id})."
                    }
                }
        if offer_id not in self.config.flight_offers:
            return {"error": f"Unknown offer: {offer_id}"}
        offer = self.config.flight_offers[offer_id]
        if offer.status != "PRICED":
            if offer.status == "SEARCHED":
                return {"error": "INVALID_OFFER: This offer has not been priced. Use price_flight_offer first."}
            elif offer.status == "EXPIRED":
                return {"error": "OFFER_EXPIRED: This offer has expired."}
            elif offer.status == "BOOKED":
                return {"error": "OFFER_ALREADY_BOOKED: This offer has already been booked."}
            else:
                return {"error": f"Invalid offer state: {offer.status}"}
        now = self._now()
        expires_at = self._parse_dt(offer.expires_at)
        if now > expires_at:
            offer.status = "EXPIRED"
            return {"error": "OFFER_EXPIRED: The last ticketing date/time has passed."}
        priced_info = self.config.priced_offers.get(offer_id, {})
        priced_at_str = priced_info.get("priced_at", "")
        if priced_at_str:
            priced_at = self._parse_dt(priced_at_str)
            if (now - priced_at) > timedelta(minutes=30):
                return {"error": "PRICING_EXPIRED: The offer was priced more than 30 minutes ago. Please re-price using a fresh search."}
        dep_dt = self._get_departure_dt_from_offer(offer)
        if dep_dt:
            if dep_dt < now + timedelta(hours=2):
                return {"error": "BOOKING_WINDOW_VIOLATED: Cannot book flights less than 2 hours before departure."}
            if dep_dt > now + timedelta(days=365):
                return {"error": "BOOKING_WINDOW_VIOLATED: Cannot book flights more than 365 days in advance."}
        currency_error = self._check_currency_consistency(offer)
        if currency_error:
            return {"error": currency_error}
        traveler_objects = []
        traveler_map = {}
        for t_data in travelers:
            traveler = Traveler(**t_data)
            if len(traveler.first_name) > 50:
                return {"error": "First name must be at most 50 characters"}
            if len(traveler.last_name) > 50:
                return {"error": "Last name must be at most 50 characters"}
            if traveler.gender not in ("MALE", "FEMALE"):
                return {"error": "Gender must be MALE or FEMALE"}
            if len(traveler.phones) > 3:
                return {"error": "Maximum 3 phone numbers per traveler"}
            if len(traveler.documents) > 3:
                return {"error": "Maximum 3 documents per traveler"}
            if not traveler.id:
                traveler.id = self._gen_traveler_id()
            traveler_objects.append(traveler)
            traveler_map[traveler.id] = traveler
        for traveler in traveler_objects:
            if traveler.traveler_type == "HELD_INFANT":
                if not traveler.associated_adult_id:
                    return {"error": "MISSING_ASSOCIATED_ADULT: HELD_INFANT traveler must have an associated_adult_id referencing an ADULT traveler in the same booking."}
                adult = traveler_map.get(traveler.associated_adult_id)
                if adult is None or adult.traveler_type != "ADULT":
                    return {"error": "MISSING_ASSOCIATED_ADULT: The associated_adult_id for HELD_INFANT must reference a valid ADULT traveler in the same booking."}
        adults_count = sum(1 for t in traveler_objects if t.traveler_type == "ADULT")
        children_count = sum(1 for t in traveler_objects if t.traveler_type == "CHILD")
        infants_count = sum(1 for t in traveler_objects if t.traveler_type == "HELD_INFANT")
        seated_infants = sum(1 for t in traveler_objects if t.traveler_type == "SEATED_INFANT")
        if infants_count > adults_count:
            return {"error": "Number of infants must not exceed the number of adults"}
        if adults_count + children_count + seated_infants > 9:
            return {"error": "Total seated passengers (adults + children + seated infants) must not exceed 9"}
        doc_error = self._validate_documents_for_itinerary(traveler_objects, offer)
        if doc_error:
            return {"error": doc_error}
        pay = Payment(**payment)
        route_key = self._get_route_key_from_offer(offer)
        airline_code = self._get_airline_for_route(route_key) if route_key else ""
        if airline_code and airline_code in self.config.payment_brand_acceptance:
            accepted_brands = self.config.payment_brand_acceptance[airline_code]
            if pay.brand not in accepted_brands:
                return {"error": f"PAYMENT_FAILED: Brand {pay.brand} is not accepted by {airline_code}. Accepted: {', '.join(accepted_brands)}"}
        if len(pay.number) < 13 or len(pay.number) > 19:
            return {"error": "PAYMENT_FAILED: Invalid card number length"}
        try:
            exp_year = int(pay.expiration_year)
            exp_month = int(pay.expiration_month)
            if exp_year < now.year or (exp_year == now.year and exp_month < now.month):
                return {"error": "PAYMENT_FAILED: Card is expired"}
        except ValueError:
            return {"error": "PAYMENT_FAILED: Invalid expiration date"}
        order_id = self._gen_order_id()
        record_locator = self._gen_record_locator()
        offer.status = "BOOKED"
        order = FlightOrder(
            id=order_id, record_locator=record_locator, status="CONFIRMED",
            flight_offers=[offer.model_copy(deep=True)], travelers=traveler_objects,
            payments=[pay], queued_for_ticketing=False, ticket_numbers=[],
            creation_date_time=self.config.current_time, cancellation_info=None)
        self.config.flight_orders[order_id] = order
        if affiliate_reference_id:
            self.config.affiliate_references[affiliate_reference_id] = order_id
        return {
            "data": {
                "id": order_id, "record_locator": record_locator, "status": "CONFIRMED",
                "flight_offers": [offer.model_dump()],
                "travelers": [t.model_dump() for t in traveler_objects],
                "payments": [pay.model_dump()], "queued_for_ticketing": False,
                "creation_date_time": self.config.current_time
            }
        }

    @tool
    def get_order(self, order_id: str) -> dict:
        """Retrieves the current state of a flight order.

        Args:
            order_id: Flight order ID.

        Returns:
            Dictionary with order data or error string.
        """
        if order_id not in self.config.flight_orders:
            return {"error": f"Unknown order: {order_id}"}
        return {"data": self.config.flight_orders[order_id].model_dump()}

    @tool
    def list_orders(
        self,
        status: Optional[str] = None,
        traveler_email: Optional[str] = None,
        page: int = 1,
        per_page: int = 20
    ) -> dict:
        """Lists flight orders with optional filtering by status or traveler email.

        Args:
            status: Filter by order status (e.g., 'CONFIRMED', 'TICKETED', 'CANCELLED').
            traveler_email: Filter by traveler email address.
            page: Page number for pagination.
            per_page: Number of results per page (max 100).

        Returns:
            Dictionary with orders list and pagination info.
        """
        per_page = min(per_page, 100)
        orders = list(self.config.flight_orders.values())
        if status:
            orders = [o for o in orders if o.status == status]
        if traveler_email:
            orders = [o for o in orders if any(
                t.email_address == traveler_email for t in o.travelers)]
        total = len(orders)
        start_idx = (page - 1) * per_page
        end_idx = start_idx + per_page
        return {
            "data": [o.model_dump() for o in orders[start_idx:end_idx]],
            "meta": {
                "total": total, "page": page, "per_page": per_page,
                "total_pages": (total + per_page - 1) // per_page if per_page > 0 else 0
            }
        }

    @tool
    def cancel_order(self, order_id: str, reason: Optional[str] = None) -> dict:
        """Cancels a flight order and calculates refund based on cancellation policy.

        For ticketed orders, additional airline change/cancel fees apply (a fixed
        reissue fee of $150 per traveler) on top of the standard cancellation penalty.

        Args:
            order_id: Flight order ID.
            reason: Optional cancellation reason.

        Returns:
            Dictionary with cancellation details or error string.
        """
        if order_id not in self.config.flight_orders:
            return {"error": f"Unknown order: {order_id}"}
        order = self.config.flight_orders[order_id]
        if order.status in ("CANCELLED", "REFUNDED"):
            return {"error": f"Order is already in {order.status} status"}
        was_ticketed = order.status == "TICKETED"
        if order.flight_offers:
            offer = order.flight_offers[0]
            cancel_info_data = self._calculate_cancellation_refund(offer, self._now())
        else:
            cancel_info_data = {"refund_amount": "0.00", "penalty_amount": "0.00", "refund_currency": "USD"}
        additional_ticketed_penalty = 0.0
        if was_ticketed:
            per_traveler_fee = 150.0
            additional_ticketed_penalty = per_traveler_fee * len(order.travelers)
            current_penalty = float(cancel_info_data["penalty_amount"])
            current_refund = float(cancel_info_data["refund_amount"])
            new_penalty = round(current_penalty + additional_ticketed_penalty, 2)
            new_refund = round(max(0, current_refund - additional_ticketed_penalty), 2)
            cancel_info_data["penalty_amount"] = f"{new_penalty:.2f}"
            cancel_info_data["refund_amount"] = f"{new_refund:.2f}"
        cancel_info = CancellationInfo(
            cancelled_at=self.config.current_time, reason=reason or "",
            refund_amount=cancel_info_data["refund_amount"],
            refund_currency=cancel_info_data["refund_currency"],
            penalty_amount=cancel_info_data["penalty_amount"])
        order.status = "CANCELLED"
        order.cancellation_info = cancel_info
        result = {
            "data": {
                "id": order_id,
                "status": "CANCELLED",
                "cancellation_info": cancel_info.model_dump()
            }
        }
        if was_ticketed:
            result["data"]["workflow"] = "ticketed_order_cancellation"
            result["data"]["additional_penalty"] = f"{additional_ticketed_penalty:.2f}"
        return result

    @tool
    def ticket_order(self, order_id: str) -> dict:
        """Issues e-tickets for a confirmed booking.

        Validates that the order is in CONFIRMED status, not already ticketed, and that
        the ticketing deadline has not passed. Generates ticket numbers and updates
        status to TICKETED.

        Args:
            order_id: Flight order ID.

        Returns:
            Dictionary with ticket information or error string.
        """
        if order_id not in self.config.flight_orders:
            return {"error": f"Unknown order: {order_id}"}
        order = self.config.flight_orders[order_id]
        if order.status != "CONFIRMED":
            if order.status == "TICKETED":
                return {"error": "Order is already ticketed"}
            elif order.status == "CANCELLED":
                return {"error": "Cannot ticket a cancelled order"}
            elif order.status == "CREATED":
                return {"error": "Order is not yet confirmed"}
            else:
                return {"error": f"Cannot ticket order in {order.status} status"}
        if order.queued_for_ticketing or order.ticket_numbers:
            return {"error": "Order has already been queued for ticketing"}
        if order.flight_offers:
            offer = order.flight_offers[0]
            last_ticketing = self._parse_dt(offer.last_ticketing_date_time)
            now = self._now()
            if now > last_ticketing:
                return {"error": "TICKETING_DEADLINE_PASSED: The last ticketing date/time has passed."}
        ticket_numbers = []
        for traveler in order.travelers:
            tn = f"{random.randint(100, 999)}-{random.randint(10000000, 99999999)}"
            ticket_numbers.append(tn)
        order.queued_for_ticketing = True
        order.ticket_numbers = ticket_numbers
        order.status = "TICKETED"
        return {
            "data": {
                "id": order_id,
                "status": "TICKETED",
                "ticket_numbers": ticket_numbers,
                "queued_for_ticketing": True
            }
        }

    @tool
    def modify_ancillaries(
        self,
        order_id: str,
        traveler_id: str,
        additional_services: dict
    ) -> dict:
        """Modifies ancillary services for a traveler on an existing order.

        Validates checked bag limits (max 3), seat availability, and detects if
        re-issue is required for ticketed orders. Calculates price adjustments
        for bag count changes.

        Args:
            order_id: Flight order ID.
            traveler_id: ID of the traveler to modify ancillaries for.
            additional_services: New ancillary selections: {'chargeable_checked_bags': 2, 'chargeable_seat_number': '12A'}.

        Returns:
            Dictionary with updated ancillary info or error string.
        """
        if order_id not in self.config.flight_orders:
            return {"error": f"Unknown order: {order_id}"}
        order = self.config.flight_orders[order_id]
        traveler = None
        for t in order.travelers:
            if t.id == traveler_id:
                traveler = t
                break
        if traveler is None:
            return {"error": f"Traveler {traveler_id} not found in order {order_id}"}
        checked_bags = additional_services.get("chargeable_checked_bags", 0)
        seat_number = additional_services.get("chargeable_seat_number")
        if checked_bags > 3:
            return {"error": "Maximum 3 checked bags per traveler"}
        if checked_bags < 0:
            return {"error": "Checked bags cannot be negative"}
        if seat_number and order.flight_offers:
            offer = order.flight_offers[0]
            route_key = self._get_route_key_from_offer(offer)
            if route_key:
                if not self._check_seat_availability(route_key, seat_number):
                    return {"error": f"Seat {seat_number} is not available on this flight"}
                self._allocate_seat(route_key, seat_number)
        reissue_required = order.status == "TICKETED"
        price_adjustment = 0.0
        old_bags = 0
        if order.flight_offers:
            offer = order.flight_offers[0]
            for tp in offer.traveler_pricings:
                if tp.traveler_id == traveler_id and tp.additional_services:
                    old_bags = tp.additional_services.chargeable_checked_bags
                    break
        bag_diff = checked_bags - old_bags
        price_adjustment = bag_diff * 50.0
        if order.flight_offers:
            offer = order.flight_offers[0]
            if offer.price.currency != "USD":
                return {"error": "MIXED_CURRENCY: Ancillary pricing currency does not match offer currency."}
        if order.flight_offers:
            offer = order.flight_offers[0]
            for tp in offer.traveler_pricings:
                if tp.traveler_id == traveler_id:
                    if tp.additional_services is None:
                        tp.additional_services = AdditionalServices()
                    tp.additional_services.chargeable_checked_bags = checked_bags
                    if seat_number:
                        tp.additional_services.chargeable_seat_number = seat_number
        return {
            "data": {
                "order_id": order_id,
                "traveler_id": traveler_id,
                "additional_services": {
                    "chargeable_checked_bags": checked_bags,
                    "chargeable_seat_number": seat_number
                },
                "reissue_required": reissue_required,
                "price_adjustment": f"{price_adjustment:.2f}",
                "currency": "USD"
            }
        }


TOOL_CLASS = FlightHub
