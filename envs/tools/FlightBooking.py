"""
FlightBooking Environment — Amadeus-Inspired Flight Booking API

Manages the full lifecycle of flight reservations: searching for available flight offers,
confirming live pricing, creating bookings (flight orders) with traveler details,
retrieving existing orders, and canceling unticketed orders.
"""

import random
import re
import string
import base64
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field, model_validator
from src.utils.decorator import tool


# =============================================================================
#  Nested Sub-Objects
# =============================================================================

class Fee(BaseModel):
    """A single fee component of the total price."""
    amount: str = Field(..., description="Fee amount as a decimal string")
    type: str = Field(..., description="Fee type (e.g., 'TICKETING', 'SUPPLIER')")


class Phone(BaseModel):
    """Phone contact detail."""
    device_type: str = Field(default="MOBILE", description="Type of device (e.g., 'MOBILE', 'LANDLINE')")
    country_calling_code: str = Field(..., description="Country calling code (e.g., '34')")
    number: str = Field(..., description="Phone number")


class Contact(BaseModel):
    """Contact information for a traveler or agency."""
    email_address: str = Field(..., description="Email address")
    phones: List[Phone] = Field(default=[], description="List of phone numbers")


class Document(BaseModel):
    """Travel document (e.g., passport)."""
    document_type: str = Field(default="PASSPORT", description="Document type")
    number: str = Field(..., description="Document number")
    issuance_date: str = Field(..., description="ISO 8601 date of issuance")
    expiry_date: str = Field(..., description="ISO 8601 date of expiry")
    issuance_country: str = Field(..., description="ISO 3166-1 alpha-2 country code")
    nationality: str = Field(..., description="Nationality country code")
    holder: bool = Field(default=True, description="Whether the traveler is the document holder")


class TravelerName(BaseModel):
    """Traveler name sub-object."""
    first_name: str = Field(..., description="Given name")
    last_name: str = Field(..., description="Family name")


class DepartureArrival(BaseModel):
    """Departure or arrival location/time info."""
    iata_code: str = Field(..., pattern=r"^[A-Z]{3}$", description="IATA airport code")
    terminal: Optional[str] = Field(default=None, description="Terminal identifier")
    at: str = Field(..., description="ISO 8601 datetime")


class Segment(BaseModel):
    """A single flight segment within an itinerary."""
    id: str = Field(..., description="Segment identifier")
    departure: DepartureArrival = Field(..., description="Departure information")
    arrival: DepartureArrival = Field(..., description="Arrival information")
    carrier_code: str = Field(..., pattern=r"^[A-Z0-9]{2}$", description="Marketing carrier IATA code")
    number: str = Field(..., description="Flight number")
    aircraft_code: str = Field(..., description="IATA aircraft type code (e.g., '320')")
    operating_carrier_code: str = Field(..., pattern=r"^[A-Z0-9]{2}$", description="Operating carrier IATA code")
    duration: str = Field(..., description="ISO 8601 duration (e.g., 'PT2H30M')")
    number_of_stops: int = Field(default=0, ge=0, description="Number of intermediate stops")
    blacklisted_in_eu: bool = Field(default=False, description="EU safety blacklist flag")


class Itinerary(BaseModel):
    """An itinerary made up of one or more flight segments."""
    duration: str = Field(..., description="ISO 8601 duration (e.g., 'PT3H35M')")
    segments: List[Segment] = Field(..., min_length=1, description="Individual flight segments")


class Price(BaseModel):
    """Price breakdown with base, fees, and total."""
    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$", description="ISO 4217 currency code")
    total: str = Field(..., description="Total price including all taxes and fees (decimal string)")
    base: str = Field(..., description="Base fare before taxes/fees (decimal string)")
    fees: List[Fee] = Field(default=[], description="Breakdown of additional fees")
    grand_total: Optional[str] = Field(default=None, description="Grand total amount (decimal string)")


class FareDetailsBySegment(BaseModel):
    model_config = {"populate_by_name": True}
    # Per-segment fare details for a traveler pricing.
    segment_id: str = Field(..., description="References the segment ID")
    cabin: str = Field(default="ECONOMY", description="Cabin class (e.g., 'ECONOMY', 'BUSINESS')")
    fare_basis: str = Field(..., description="Fare basis code")
    branded_fare: Optional[str] = Field(default=None, description="Branded fare label")
    class_: str = Field(..., alias="class", description="Booking class code (e.g., 'M', 'Y')")
    included_checked_bags: Optional[int] = Field(default=None, ge=0, description="Number of included checked bags")


class TravelerPricing(BaseModel):
    """Per-traveler pricing breakdown."""
    traveler_id: str = Field(..., description="References a traveler (e.g., '1', '2')")
    fare_option: str = Field(default="STANDARD", description="Fare option selected")
    traveler_type: str = Field(default="ADULT", description="Passenger type (ADULT, CHILD, etc.)")
    price: Price = Field(..., description="Per-traveler price")
    fare_details_by_segment: List[FareDetailsBySegment] = Field(..., description="Per-segment fare details")


class AssociatedRecord(BaseModel):
    """Booking reference (PNR) from the GDS/airline."""
    reference: str = Field(..., pattern=r"^[A-Z0-9]{6}$", description="6-char alphanumeric PNR/reference")
    creation_date: str = Field(..., description="ISO 8601 datetime when the PNR was created")
    origin_system_code: str = Field(default="GDS", description="System that created the reference")
    flight_offer_id: str = Field(..., description="References the flight offer within the order")


# =============================================================================
#  Core Entities
# =============================================================================

class Airport(BaseModel):
    """Reference data for an airport."""
    iata_code: str = Field(..., pattern=r"^[A-Z0-9]{3}$", description="IATA airport code (3 uppercase alphanumeric)")
    name: str = Field(..., min_length=1, max_length=100, description="Full airport name")
    city_name: str = Field(..., min_length=1, max_length=100, description="City where airport is located")
    country_code: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country code")
    latitude: float = Field(..., ge=-90.0, le=90.0, description="Latitude in decimal degrees")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="Longitude in decimal degrees")
    timezone_offset: str = Field(..., pattern=r"^[+-]\d{2}:\d{2}$", description="UTC offset string (e.g., '+01:00')")


class Airline(BaseModel):
    """Reference data for an airline."""
    iata_code: str = Field(..., pattern=r"^[A-Z0-9]{2}$", description="IATA airline designator (2 uppercase alphanumeric)")
    name: str = Field(..., min_length=1, max_length=200, description="Full airline name")
    icao_code: Optional[str] = Field(default=None, pattern=r"^[A-Z0-9]{3}$", description="ICAO three-letter code")


class Location(BaseModel):
    """Result from airport/city search for autocomplete lookup."""
    id: str = Field(..., description="Identifier (prefix 'A' or 'C' + IATA code, e.g., 'ALHR')")
    iata_code: str = Field(..., pattern=r"^[A-Z0-9]{3}$", description="3-letter IATA location code")
    name: str = Field(..., description="Location name")
    subtype: str = Field(..., description="Location type ('AIRPORT' or 'CITY')")
    detailed_name: str = Field(..., description="Detailed name string")


class FlightOffer(BaseModel):
    """A search result representing a bookable flight itinerary."""
    type: str = Field(default="flight-offer", description="Resource type discriminator")
    id: str = Field(..., description="Unique offer identifier (pattern: off_ + alphanumeric)")
    source: str = Field(default="GDS", description="Source system ('GDS' or 'DIRECT')")
    instant_ticketing_required: bool = Field(default=False, description="If true, must be ticketed immediately upon booking")
    one_way: bool = Field(default=False, description="Whether the itinerary is one-way or round-trip")
    last_ticketing_date: str = Field(..., description="ISO 8601 date (YYYY-MM-DD) deadline for ticketing")
    number_of_bookable_seats: int = Field(..., ge=0, le=9, description="Remaining bookable seats (0-9)")
    itineraries: List[Itinerary] = Field(..., min_length=1, max_length=2, description="1-2 itineraries")
    price: Price = Field(..., description="Total price including base fare, taxes, and fees")
    validating_airline_codes: List[str] = Field(..., min_length=1, max_length=5, description="Airline IATA codes that can validate this offer")
    traveler_pricings: List[TravelerPricing] = Field(..., min_length=1, max_length=9, description="Per-traveler pricing breakdown")


class Traveler(BaseModel):
    """Personal and document information for a passenger on a booking."""
    id: str = Field(..., description="Traveler index within the order (e.g., '1', '2')")
    date_of_birth: str = Field(..., description="ISO 8601 date (YYYY-MM-DD) of birth")
    name: TravelerName = Field(..., description="Traveler name")
    gender: str = Field(..., pattern=r"^(MALE|FEMALE)$", description="Gender")
    contact: Contact = Field(..., description="Contact information")
    documents: List[Document] = Field(default=[], description="Travel documents (passport, etc.)")


class TicketingAgreement(BaseModel):
    """Ticketing agreement configuration for an order."""
    option: str = Field(..., pattern=r"^(DELAY_TO_CANCEL|TICKET_IMMEDIATELY)$", description="Ticketing option")
    delay: Optional[str] = Field(default=None, description="Delay duration (e.g., '6D')")


class FlightOrder(BaseModel):
    """A confirmed booking record after pricing and submitting traveler information."""
    id: str = Field(..., description="Unique flight order ID (URL-safe base64)")
    type: str = Field(default="flight-order", description="Resource type discriminator")
    flight_offers: List[FlightOffer] = Field(..., min_length=1, description="The priced flight offers that were booked")
    travelers: List[Traveler] = Field(..., min_length=1, max_length=9, description="Traveler information")
    associated_records: List[AssociatedRecord] = Field(default=[], description="Booking references from GDS/airline")
    state: str = Field(default="CREATED", description="Current state: CREATED, CONFIRMED, TICKETED, or CANCELLED")
    ticketing_agreement: Optional[TicketingAgreement] = Field(default=None, description="Ticketing agreement configuration")
    queuing_office_id: Optional[str] = Field(default=None, description="Amadeus office ID for queue management")
    created_at: str = Field(..., description="ISO 8601 datetime of order creation")
    updated_at: str = Field(..., description="ISO 8601 datetime of last modification")
    cancelled_at: Optional[str] = Field(default=None, description="ISO 8601 datetime of cancellation")


# =============================================================================
#  Reference Data — Airports (pre-seeded)
# =============================================================================

AIRPORTS_DATA = {
    "MAD": {"iata_code": "MAD", "name": "Adolfo Suárez Madrid–Barajas Airport", "city_name": "Madrid", "country_code": "ES", "latitude": 40.4936, "longitude": -3.5668, "timezone_offset": "+01:00"},
    "BCN": {"iata_code": "BCN", "name": "Barcelona–El Prat Airport", "city_name": "Barcelona", "country_code": "ES", "latitude": 41.2971, "longitude": 2.0785, "timezone_offset": "+01:00"},
    "LHR": {"iata_code": "LHR", "name": "London Heathrow Airport", "city_name": "London", "country_code": "GB", "latitude": 51.4700, "longitude": -0.4543, "timezone_offset": "+00:00"},
    "CDG": {"iata_code": "CDG", "name": "Charles de Gaulle International Airport", "city_name": "Paris", "country_code": "FR", "latitude": 49.0097, "longitude": 2.5479, "timezone_offset": "+01:00"},
    "FRA": {"iata_code": "FRA", "name": "Frankfurt am Main Airport", "city_name": "Frankfurt", "country_code": "DE", "latitude": 50.0333, "longitude": 8.5706, "timezone_offset": "+01:00"},
    "AMS": {"iata_code": "AMS", "name": "Amsterdam Airport Schiphol", "city_name": "Amsterdam", "country_code": "NL", "latitude": 52.3086, "longitude": 4.7639, "timezone_offset": "+01:00"},
    "FCO": {"iata_code": "FCO", "name": "Leonardo da Vinci–Fiumicino Airport", "city_name": "Rome", "country_code": "IT", "latitude": 41.8003, "longitude": 12.2389, "timezone_offset": "+01:00"},
    "JFK": {"iata_code": "JFK", "name": "John F. Kennedy International Airport", "city_name": "New York", "country_code": "US", "latitude": 40.6413, "longitude": -73.7781, "timezone_offset": "-05:00"},
    "LAX": {"iata_code": "LAX", "name": "Los Angeles International Airport", "city_name": "Los Angeles", "country_code": "US", "latitude": 33.9416, "longitude": -118.4085, "timezone_offset": "-08:00"},
    "ORD": {"iata_code": "ORD", "name": "O'Hare International Airport", "city_name": "Chicago", "country_code": "US", "latitude": 41.9742, "longitude": -87.9073, "timezone_offset": "-06:00"},
    "ATL": {"iata_code": "ATL", "name": "Hartsfield–Jackson Atlanta International Airport", "city_name": "Atlanta", "country_code": "US", "latitude": 33.6407, "longitude": -84.4277, "timezone_offset": "-05:00"},
    "HND": {"iata_code": "HND", "name": "Tokyo Haneda Airport", "city_name": "Tokyo", "country_code": "JP", "latitude": 35.5494, "longitude": 139.7798, "timezone_offset": "+09:00"},
    "SIN": {"iata_code": "SIN", "name": "Singapore Changi Airport", "city_name": "Singapore", "country_code": "SG", "latitude": 1.3502, "longitude": 103.9940, "timezone_offset": "+08:00"},
    "DXB": {"iata_code": "DXB", "name": "Dubai International Airport", "city_name": "Dubai", "country_code": "AE", "latitude": 25.2532, "longitude": 55.3657, "timezone_offset": "+04:00"},
    "GRU": {"iata_code": "GRU", "name": "São Paulo/Guarulhos International Airport", "city_name": "São Paulo", "country_code": "BR", "latitude": -23.4255, "longitude": -46.4819, "timezone_offset": "-03:00"},
    "SYD": {"iata_code": "SYD", "name": "Sydney Kingsford Smith Airport", "city_name": "Sydney", "country_code": "AU", "latitude": -33.9399, "longitude": 151.1753, "timezone_offset": "+10:00"},
    "NRT": {"iata_code": "NRT", "name": "Narita International Airport", "city_name": "Tokyo", "country_code": "JP", "latitude": 35.7647, "longitude": 140.3864, "timezone_offset": "+09:00"},
    "MUC": {"iata_code": "MUC", "name": "Munich Airport", "city_name": "Munich", "country_code": "DE", "latitude": 48.3538, "longitude": 11.7861, "timezone_offset": "+01:00"},
    "MIA": {"iata_code": "MIA", "name": "Miami International Airport", "city_name": "Miami", "country_code": "US", "latitude": 25.7932, "longitude": -80.2906, "timezone_offset": "-05:00"},
    "DEL": {"iata_code": "DEL", "name": "Indira Gandhi International Airport", "city_name": "Delhi", "country_code": "IN", "latitude": 28.5562, "longitude": 77.1000, "timezone_offset": "+05:30"},
}

# =============================================================================
#  Reference Data — Airlines (pre-seeded)
# =============================================================================

AIRLINES_DATA = {
    "IB": {"iata_code": "IB", "name": "Iberia", "icao_code": "IBE"},
    "BA": {"iata_code": "BA", "name": "British Airways", "icao_code": "BAW"},
    "AF": {"iata_code": "AF", "name": "Air France", "icao_code": "AFR"},
    "LH": {"iata_code": "LH", "name": "Lufthansa", "icao_code": "DLH"},
    "KL": {"iata_code": "KL", "name": "KLM Royal Dutch Airlines", "icao_code": "KLM"},
    "AA": {"iata_code": "AA", "name": "American Airlines", "icao_code": "AAL"},
    "DL": {"iata_code": "DL", "name": "Delta Air Lines", "icao_code": "DAL"},
    "UA": {"iata_code": "UA", "name": "United Airlines", "icao_code": "UAL"},
    "EK": {"iata_code": "EK", "name": "Emirates", "icao_code": "UAE"},
    "QR": {"iata_code": "QR", "name": "Qatar Airways", "icao_code": "QTR"},
    "SQ": {"iata_code": "SQ", "name": "Singapore Airlines", "icao_code": "SIA"},
    "NH": {"iata_code": "NH", "name": "All Nippon Airways", "icao_code": "ANA"},
    "AZ": {"iata_code": "AZ", "name": "ITA Airways", "icao_code": "ITY"},
    "TK": {"iata_code": "TK", "name": "Turkish Airlines", "icao_code": "THY"},
    "VY": {"iata_code": "VY", "name": "Vueling Airlines", "icao_code": "VLG"},
}

# =============================================================================
#  Simulated Flight Schedules
# =============================================================================
# Route: (origin, destination, carrier, flight_number, dep_time, arr_time, duration, base_price)
FLIGHT_SCHEDULES = [
    ("MAD", "BCN", "IB", "3001", "07:00", "08:05", "PT1H05M", 45),
    ("MAD", "BCN", "VY", "1005", "14:30", "15:35", "PT1H05M", 38),
    ("BCN", "MAD", "IB", "3002", "09:00", "10:05", "PT1H05M", 45),
    ("MAD", "LHR", "IB", "3160", "09:30", "11:00", "PT2H30M", 85),
    ("MAD", "LHR", "BA", "458", "16:45", "18:15", "PT2H30M", 95),
    ("LHR", "MAD", "BA", "459", "07:15", "10:45", "PT2H30M", 95),
    ("MAD", "CDG", "IB", "3400", "06:50", "09:00", "PT2H10M", 75),
    ("CDG", "MAD", "AF", "1300", "10:30", "12:40", "PT2H10M", 80),
    ("LHR", "CDG", "BA", "306", "06:25", "08:45", "PT1H20M", 60),
    ("CDG", "LHR", "AF", "1180", "18:00", "18:20", "PT1H20M", 65),
    ("LHR", "JFK", "BA", "177", "18:30", "21:00", "PT7H30M", 350),
    ("JFK", "LHR", "BA", "178", "22:00", "10:00", "PT7H00M", 370),
    ("MAD", "JFK", "IB", "6251", "12:25", "15:45", "PT8H20M", 420),
    ("JFK", "MAD", "IB", "6250", "17:30", "06:45", "PT8H15M", 440),
    ("AMS", "FRA", "KL", "1777", "09:00", "10:05", "PT1H05M", 55),
    ("FRA", "AMS", "LH", "1002", "14:00", "15:05", "PT1H05M", 55),
    ("SIN", "NRT", "SQ", "12", "09:00", "17:30", "PT7H30M", 520),
    ("NRT", "SIN", "SQ", "11", "10:30", "17:30", "PT7H00M", 500),
    ("DXB", "LHR", "EK", "29", "09:55", "14:15", "PT7H20M", 380),
    ("LHR", "DXB", "EK", "30", "21:00", "07:00", "PT7H00M", 390),
    ("ATL", "LAX", "DL", "410", "08:00", "10:10", "PT4H10M", 180),
    ("LAX", "ATL", "DL", "411", "12:00", "19:25", "PT4H25M", 195),
]

# Aircraft code mapping for schedules
AIRCRAFT_CODES = {
    "IB": {"3001": "320", "3002": "320", "3160": "320", "3400": "320", "6251": "330", "6250": "330"},
    "VY": {"1005": "320"},
    "BA": {"458": "320", "459": "320", "306": "320", "177": "777", "178": "777"},
    "AF": {"1300": "320", "1180": "320"},
    "KL": {"1777": "737"},
    "LH": {"1002": "320"},
    "SQ": {"12": "350", "11": "350"},
    "EK": {"29": "380", "30": "380"},
    "DL": {"410": "737", "411": "737"},
}


# =============================================================================
#  Main State Model
# =============================================================================

class FlightBookingState(BaseModel):
    """Top-level state holding all environment data."""
    current_time: str = Field(
        default="2024-06-01T00:00:00Z",
        description="Current simulated time as an ISO 8601 datetime string"
    )
    current_date: str = Field(
        default="2024-06-01",
        description="Current simulated date as YYYY-MM-DD"
    )
    next_offer_counter: int = Field(
        default=0,
        ge=0,
        description="Auto-incrementing counter for generating FlightOffer IDs"
    )
    next_order_counter: int = Field(
        default=0,
        ge=0,
        description="Auto-incrementing counter for generating FlightOrder IDs"
    )
    tool_call_counter: int = Field(
        default=0,
        ge=0,
        description="Counter for total tool calls made (used for auto-transitions)"
    )
    order_creation_calls: Dict[str, int] = Field(
        default={},
        description="Maps order ID to the tool_call_counter value at creation time"
    )
    order_confirm_calls: Dict[str, int] = Field(
        default={},
        description="Maps order ID to the tool_call_counter value when confirmed"
    )
    airports: Dict[str, Airport] = Field(
        default={},
        description="Reference airports data, keyed by IATA code"
    )
    airlines: Dict[str, Airline] = Field(
        default={},
        description="Reference airlines data, keyed by IATA code"
    )
    orders: Dict[str, FlightOrder] = Field(
        default={},
        description="Flight orders, keyed by order ID"
    )
    # Track which offers have been priced (set of offer IDs that went through price_flight_offer)
    priced_offers: Dict[str, bool] = Field(
        default={},
        description="Set of FlightOffer IDs that have been priced via price_flight_offer"
    )
    remaining_seats: Dict[str, int] = Field(
        default={},
        description="Global seat inventory keyed by FlightOffer ID, decremented on booking"
    )

    @model_validator(mode="before")
    @classmethod
    def load_reference_data(cls, data: dict) -> dict:
        """Pre-seed airports and airlines if not provided."""
        if "airports" not in data or not data.get("airports"):
            data["airports"] = dict(AIRPORTS_DATA)
        if "airlines" not in data or not data.get("airlines"):
            data["airlines"] = dict(AIRLINES_DATA)
        if "current_time" not in data:
            data["current_time"] = "2024-06-01T00:00:00Z"
        if "current_date" not in data:
            data["current_date"] = "2024-06-01"
        return data


DATABASE_SCHEMA = [
    Fee, Phone, Contact, Document, TravelerName, DepartureArrival,
    Segment, Itinerary, Price, FareDetailsBySegment, TravelerPricing,
    AssociatedRecord, Airport, Airline, Location, FlightOffer, Traveler,
    TicketingAgreement, FlightOrder, FlightBookingState
]


# =============================================================================
#  Environment Class
# =============================================================================

class FlightBooking:
    """A flight booking environment inspired by the Amadeus Self-Service flight booking API."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = FlightBookingState(**config)

    # -------------------------------------------------------------------------
    #  Helpers
    # -------------------------------------------------------------------------

    def _get_current_datetime(self) -> datetime:
        """Parse current_time into a datetime object."""
        return datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))

    def _set_current_datetime(self, dt: datetime) -> None:
        """Set current_time from a datetime, keeping Z suffix."""
        self.config.current_time = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.config.current_date = dt.strftime("%Y-%m-%d")

    def _advance_time(self) -> None:
        """Advance current time by a small increment (for determinism)."""
        dt = self._get_current_datetime()
        dt += timedelta(minutes=1)
        self._set_current_datetime(dt)

    @tool
    def advance_time(self, days: int = 0, hours: int = 0, minutes: int = 0) -> dict:
        """Advance the simulated clock by a specified amount.

        This is a simulation-only helper; the real Amadeus API does not expose
        a time-advance endpoint. It exists here to test time-dependent branches
        such as offer expiry and auto-transition deadlines.

        Args:
            days: Number of days to advance (default 0).
            hours: Number of hours to advance (default 0).
            minutes: Number of minutes to advance (default 0).

        Returns:
            Dictionary with the new current_time and current_date.
        """
        dt = self._get_current_datetime()
        dt += timedelta(days=days, hours=hours, minutes=minutes)
        self._set_current_datetime(dt)
        self._increment_tool_counter()
        return {
            "current_time": self.config.current_time,
            "current_date": self.config.current_date,
        }

    def _generate_offer_id(self) -> str:
        """Generate a unique flight offer ID deterministically."""
        c = self.config.next_offer_counter
        self.config.next_offer_counter += 1
        return f"off_{c}"

    def _generate_order_id(self) -> str:
        """Generate a unique flight order ID deterministically."""
        c = self.config.next_order_counter
        self.config.next_order_counter += 1
        # URL-safe base64-like encoding using alphanumerics
        chars = string.ascii_uppercase + string.digits
        random_gen = random.Random(f"order_id_{c}")
        suffix = "".join(random_gen.choices(chars, k=10))
        return f"order_{suffix}"

    def _generate_pnr(self, seed: str) -> str:
        """Generate a 6-char alphanumeric PNR deterministically."""
        chars = string.ascii_uppercase + string.digits
        random_gen = random.Random(f"pnr_{seed}")
        return "".join(random_gen.choices(chars, k=6))

    def _generate_offer(
        self,
        route_idx: int,
        dep_date: str,
        ret_date: Optional[str],
        adults: int,
        children: int,
        currency: str,
        offer_index: int,
    ) -> FlightOffer:
        """Generate a FlightOffer from the schedule data."""
        sched = FLIGHT_SCHEDULES[route_idx]
        origin, dest, carrier, flight_num, dep_time, arr_time, duration, base_price = sched

        # Determine if this is a one-way or round-trip
        one_way = ret_date is None

        # Build departure/arrival datetimes
        dep_dt_str = f"{dep_date}T{dep_time}:00"
        dep_arr_dt_str = f"{dep_date}T{arr_time}:00"

        # Handle next-day arrival (simple heuristic: if arr_time < dep_time, add a day)
        # For simplicity, we handle the known cases from the schedule
        # JFK→LHR: dep 22:00, arr 10:00 -> next day
        # JFK→MAD: dep 17:30, arr 06:45 -> next day
        # LHR→DXB: dep 21:00, arr 07:00 -> next day
        # NRT→SIN: dep 10:30, arr 17:30 -> same day
        # We find the correct arrival date by checking if the "next day" pattern is in the schedule

        # Build segment 1 (outbound)
        seg_id_1 = f"seg_{offer_index}_1"
        seg_dep = DepartureArrival(iata_code=origin, at=dep_dt_str)
        seg_arr = DepartureArrival(iata_code=dest, at=dep_arr_dt_str)

        # Determine aircraft code
        ac_map = AIRCRAFT_CODES.get(carrier, {})
        aircraft = ac_map.get(flight_num, "320")

        segment1 = Segment(
            id=seg_id_1,
            departure=seg_dep,
            arrival=seg_arr,
            carrier_code=carrier,
            number=flight_num,
            aircraft_code=aircraft,
            operating_carrier_code=carrier,
            duration=duration,
            number_of_stops=0,
            blacklisted_in_eu=False,
        )

        # Build outbound itinerary
        outbound_itinerary = Itinerary(duration=duration, segments=[segment1])

        # For the second itinerary in round-trip, we need to find the reverse route
        inbound_itinerary = None
        if not one_way and ret_date:
            # Find reverse route: search for (dest, origin, ...) in schedules
            rev_sched = None
            for rs in FLIGHT_SCHEDULES:
                if rs[0] == dest and rs[1] == origin:
                    rev_sched = rs
                    break

            if rev_sched:
                rev_origin, rev_dest, rev_carrier, rev_flight, rev_dep, rev_arr, rev_dur, rev_price = rev_sched
                rev_dep_dt = f"{ret_date}T{rev_dep}:00"
                rev_arr_dt = f"{ret_date}T{rev_arr}:00"

                seg_id_2 = f"seg_{offer_index}_2"
                rev_seg_dep = DepartureArrival(iata_code=rev_origin, at=rev_dep_dt)
                rev_seg_arr = DepartureArrival(iata_code=rev_dest, at=rev_arr_dt)

                rev_ac_map = AIRCRAFT_CODES.get(rev_carrier, {})
                rev_aircraft = rev_ac_map.get(rev_flight, "320")

                segment2 = Segment(
                    id=seg_id_2,
                    departure=rev_seg_dep,
                    arrival=rev_seg_arr,
                    carrier_code=rev_carrier,
                    number=rev_flight,
                    aircraft_code=rev_aircraft,
                    operating_carrier_code=rev_carrier,
                    duration=rev_dur,
                    number_of_stops=0,
                    blacklisted_in_eu=False,
                )
                inbound_itinerary = Itinerary(duration=rev_dur, segments=[segment2])
                # For round-trip, total duration is sum (rough)
                total_base = base_price + rev_price
            else:
                inbound_itinerary = None
                total_base = base_price
        else:
            total_base = base_price

        # Build itineraries list
        itineraries = [outbound_itinerary]
        if inbound_itinerary:
            itineraries.append(inbound_itinerary)

        # Build price
        base_str = f"{total_base:.2f}"
        # Add taxes approx 10-15% of base
        random_gen = random.Random(f"price_{offer_index}_{dep_date}_{origin}_{dest}")
        tax_pct = 0.10 + random_gen.random() * 0.05
        tax_amount = round(total_base * tax_pct, 2)
        total_amount = round(total_base + tax_amount, 2)
        total_str = f"{total_amount:.2f}"
        grand_total_str = f"{total_amount:.2f}"

        fees = [
            Fee(amount=f"{tax_amount:.2f}", type="TICKETING"),
        ]

        price = Price(
            currency=currency,
            total=total_str,
            base=base_str,
            fees=fees,
            grand_total=grand_total_str,
        )

        # Build traveler pricings
        traveler_pricings = []
        total_travelers = adults + children
        for t_idx in range(total_travelers):
            t_id = str(t_idx + 1)
            t_type = "ADULT" if t_idx < adults else "CHILD"
            # Per-traveler price is total / total_travelers (approx)
            per_traveler_base = round(total_base / total_travelers, 2)
            per_traveler_total = round(total_amount / total_travelers, 2)
            per_traveler_grand = round(total_amount / total_travelers, 2)

            # For children, price is ~70% of adult
            if t_type == "CHILD":
                per_traveler_base = round(per_traveler_base * 0.7, 2)
                per_traveler_total = round(per_traveler_total * 0.7, 2)
                per_traveler_grand = round(per_traveler_grand * 0.7, 2)

            tp_fees = [Fee(amount=f"{round(per_traveler_total - per_traveler_base, 2):.2f}", type="TICKETING")]
            tp_price = Price(
                currency=currency,
                total=f"{per_traveler_total:.2f}",
                base=f"{per_traveler_base:.2f}",
                fees=tp_fees,
                grand_total=f"{per_traveler_grand:.2f}",
            )

            fare_details = []
            # Outbound segment
            fds1 = FareDetailsBySegment(
                segment_id=seg_id_1,
                cabin="ECONOMY",
                fare_basis="YOW",
                class_="Y",
                included_checked_bags=1,
            )
            fare_details.append(fds1)
            if inbound_itinerary:
                fds2 = FareDetailsBySegment(
                    segment_id=f"seg_{offer_index}_2",
                    cabin="ECONOMY",
                    fare_basis="YOW",
                    class_="Y",
                    included_checked_bags=1,
                )
                fare_details.append(fds2)

            tp = TravelerPricing(
                traveler_id=t_id,
                fare_option="STANDARD",
                traveler_type=t_type,
                price=tp_price,
                fare_details_by_segment=fare_details,
            )
            traveler_pricings.append(tp)

        # Build validating airline codes
        validating_codes = [carrier]

        # Offer id
        offer_id = self._generate_offer_id()

        # Last ticketing date: 7 days from departure date
        random_gen2 = random.Random(f"lt_{offer_id}")
        lt_days = random_gen2.randint(1, 7)
        dep_dt = datetime.strptime(dep_date, "%Y-%m-%d")
        lt_dt = dep_dt - timedelta(days=lt_days)
        last_ticketing_date = lt_dt.strftime("%Y-%m-%d")

        # Number of bookable seats: 5-9
        seats_gen = random.Random(f"seats_{offer_id}")
        seats = seats_gen.randint(5, 9)

        offer = FlightOffer(
            id=offer_id,
            source="GDS",
            instant_ticketing_required=False,
            one_way=one_way,
            last_ticketing_date=last_ticketing_date,
            number_of_bookable_seats=seats,
            itineraries=itineraries,
            price=price,
            validating_airline_codes=validating_codes,
            traveler_pricings=traveler_pricings,
        )

        return offer

    def _match_schedule(self, origin: str, dest: str, non_stop: bool) -> List[int]:
        """Find route indices matching origin/dest."""
        results = []
        for i, sched in enumerate(FLIGHT_SCHEDULES):
            if sched[0] == origin and sched[1] == dest:
                if non_stop and sched[6] == "PT0H00M":
                    continue
                results.append(i)
        return results

    def _increment_tool_counter(self) -> None:
        """Increment the tool call counter, advance time, and check for auto-transitions."""
        self.config.tool_call_counter += 1
        self._advance_time()
        self._check_auto_transitions()

    def _check_auto_transitions(self) -> None:
        """Check and apply auto-transitions on orders (state machine)."""
        now = self._get_current_datetime()
        now_str = now.strftime("%Y-%m-%dT%H:%M:%SZ")

        for order_id, order in list(self.config.orders.items()):
            if order.state == "CREATED":
                # DELAY_TO_CANCEL: auto-cancel after 5 subsequent tool calls
                if order.ticketing_agreement and order.ticketing_agreement.option == "DELAY_TO_CANCEL":
                    creation_call = self.config.order_creation_calls.get(order_id, 0)
                    calls_since_creation = self.config.tool_call_counter - creation_call
                    if calls_since_creation >= 5:
                        order.state = "CANCELLED"
                        order.cancelled_at = now_str
                        order.updated_at = now_str
                        continue
                else:
                    # CREATED -> CONFIRMED: auto-transition after 2 tool calls
                    creation_call = self.config.order_creation_calls.get(order_id, 0)
                    calls_since_creation = self.config.tool_call_counter - creation_call
                    if calls_since_creation >= 2:
                        order.state = "CONFIRMED"
                        order.updated_at = now_str
                        self.config.order_confirm_calls[order_id] = self.config.tool_call_counter
                        continue

            if order.state == "CONFIRMED":
                # CONFIRMED -> TICKETED: auto-transition after 2 more tool calls
                confirm_call = self.config.order_confirm_calls.get(order_id, 0)
                calls_since_confirm = self.config.tool_call_counter - confirm_call
                if confirm_call > 0 and calls_since_confirm >= 2:
                    order.state = "TICKETED"
                    order.updated_at = now_str

    # -------------------------------------------------------------------------
    #  Tools
    # -------------------------------------------------------------------------

    @tool
    def search_flight_offers(
        self,
        origin_location_code: str,
        destination_location_code: str,
        departure_date: str,
        return_date: Optional[str] = None,
        adults: int = 1,
        children: int = 0,
        max_results: int = 10,
        currency_code: str = "EUR",
        non_stop: bool = False,
    ) -> dict:
        """Search for flight offers matching the given criteria.

        Args:
            origin_location_code: IATA airport/city code of origin.
            destination_location_code: IATA airport/city code of destination.
            departure_date: Departure date in YYYY-MM-DD format.
            return_date: Return date for round-trip (null for one-way).
            adults: Number of adult passengers (1-9).
            children: Number of children (0-8).
            max_results: Maximum number of flight offers to return (1-50).
            currency_code: ISO 4217 currency code.
            non_stop: If true, only return direct flights.

        Returns:
            Dictionary with 'data' (list of FlightOffer dicts) and 'meta' (count).

        Raises:
            ValueError: If origin or destination codes are invalid, dates are invalid,
                        or passenger count exceeds 9.
        """
        # Validate dates format
        date_pattern = re.compile(r"^\d{4}-\d{2}-\d{2}$")
        if not date_pattern.match(departure_date):
            return {"error": {"status": 400, "code": "INVALID_DATE_FORMAT", "title": "Invalid departure date format"}}

        if return_date is not None and not date_pattern.match(return_date):
            return {"error": {"status": 400, "code": "INVALID_DATE_FORMAT", "title": "Invalid return date format"}}

        # Validate IATA codes exist
        origin_code = origin_location_code.upper()
        dest_code = destination_location_code.upper()

        airports = self.config.airports
        if origin_code not in airports:
            return {"error": {"status": 400, "code": "INVALID_ORIGIN", "title": f"Origin code '{origin_code}' not found"}}
        if dest_code not in airports:
            return {"error": {"status": 400, "code": "INVALID_DESTINATION", "title": f"Destination code '{dest_code}' not found"}}

        # Validate passenger count
        total_passengers = adults + children
        if total_passengers > 9:
            return {"error": {"status": 400, "code": "TOO_MANY_PASSENGERS", "title": "adults + children must not exceed 9"}}

        if adults < 1:
            return {"error": {"status": 400, "code": "INVALID_ADULTS", "title": "At least 1 adult required"}}

        if children < 0:
            return {"error": {"status": 400, "code": "INVALID_CHILDREN", "title": "Children must be non-negative"}}

        # Clamp max_results
        max_results = max(1, min(50, max_results))

        # Find matching routes
        route_indices = self._match_schedule(origin_code, dest_code, non_stop)

        if not route_indices:
            # No matching routes
            self._increment_tool_counter()
            return {"data": [], "meta": {"count": 0}}

        # Generate flight offers from matching routes
        offers = []
        for idx, route_i in enumerate(route_indices):
            if len(offers) >= max_results:
                break
            offer = self._generate_offer(
                route_idx=route_i,
                dep_date=departure_date,
                ret_date=return_date,
                adults=adults,
                children=children,
                currency=currency_code,
                offer_index=idx,
            )
            offers.append(offer)

        self._increment_tool_counter()

        return {
            "data": [o.model_dump() for o in offers],
            "meta": {"count": len(offers)},
        }

    @tool
    def price_flight_offer(
        self,
        flight_offer: dict,
        include: Optional[str] = None,
    ) -> dict:
        """Revalidate a flight offer against live inventory to confirm pricing.

        Args:
            flight_offer: The complete FlightOffer object (as returned by search_flight_offers).
            include: Optional: 'detailed-fare-rules' to include fare rules.

        Returns:
            Dictionary with the revalidated FlightOffer and booking requirements.

        Raises:
            ValueError: If the offer is missing required fields.
        """
        # Validate offer has required fields
        if not isinstance(flight_offer, dict):
            return {"error": {"status": 400, "code": "INVALID_OFFER", "title": "flight_offer must be a dictionary"}}

        if "type" not in flight_offer:
            return {"error": {"status": 400, "code": "MISSING_TYPE", "title": "flight_offer must contain a 'type' field"}}

        if flight_offer.get("type") != "flight-offer":
            return {"error": {"status": 400, "code": "INVALID_TYPE", "title": "flight_offer type must be 'flight-offer'"}}

        # Validate it has required pricing fields
        if "price" not in flight_offer:
            return {"error": {"status": 400, "code": "MISSING_PRICE", "title": "flight_offer must contain a 'price' field"}}

        try:
            offer = FlightOffer(**flight_offer)
        except Exception as e:
            return {"error": {"status": 400, "code": "INVALID_OFFER_STRUCTURE", "title": f"Invalid flight offer structure: {str(e)}"}}

        # Simulate price change (deterministic based on offer id + price total)
        price_total = float(offer.price.total) if offer.price.total else 0.0
        rng = random.Random(f"price_change_{offer.id}_{price_total}")

        # 10% chance: price increases by 5-15% (check first, more common)
        if rng.random() < 0.10:
            increase_pct = 0.05 + rng.random() * 0.10
            current_total = float(offer.price.total)
            new_total = round(current_total * (1 + increase_pct), 2)
            current_base = float(offer.price.base)
            new_base = round(current_base * (1 + increase_pct), 2)
            new_fees = []
            for fee in offer.price.fees:
                fee_amount = round(float(fee.amount) * (1 + increase_pct), 2)
                new_fees.append(Fee(amount=f"{fee_amount:.2f}", type=fee.type))
            offer.price.total = f"{new_total:.2f}"
            offer.price.base = f"{new_base:.2f}"
            offer.price.fees = new_fees
            offer.price.grand_total = f"{new_total:.2f}"
            for tp in offer.traveler_pricings:
                current_tp_total = float(tp.price.total)
                new_tp_total = round(current_tp_total * (1 + increase_pct), 2)
                current_tp_base = float(tp.price.base)
                new_tp_base = round(current_tp_base * (1 + increase_pct), 2)
                tp.price.total = f"{new_tp_total:.2f}"
                tp.price.base = f"{new_tp_base:.2f}"
                tp.price.grand_total = f"{new_tp_total:.2f}"
                for fee in tp.price.fees:
                    fee.amount = f"{round(float(fee.amount) * (1 + increase_pct), 2):.2f}"

        # 5% chance: offer becomes no longer bookable
        elif rng.random() < 0.05:
            offer.number_of_bookable_seats = 0
            # Keep grand_total intact so create_flight_order reports
            # OFFER_SOLD_OUT rather than misleading OFFER_NOT_PRICED

        else:
            # No change - price stays as-is
            pass

        # Mark this offer as priced
        self.config.priced_offers[offer.id] = True

        # Build booking requirements
        booking_reqs = {
            "required_documents": ["PASSPORT", "DATE_OF_BIRTH"],
        }
        if include == "detailed-fare-rules":
            booking_reqs["fare_rules"] = {"change_allowed": True, "refund_allowed": False}

        self._increment_tool_counter()

        return {
            "data": {
                "type": "flight-offers-pricing",
                "flight_offers": [offer.model_dump()],
                "booking_requirements": booking_reqs,
            }
        }

    @tool
    def create_flight_order(
        self,
        flight_offers: list,
        travelers: list,
        ticketing_agreement: Optional[dict] = None,
        contacts: Optional[list] = None,
    ) -> dict:
        """Create a flight order (booking) from priced flight offers and traveler information.

        Upon successful creation, the `number_of_bookable_seats` on each FlightOffer
        used is decremented by the number of travelers. Subsequent bookings using the
        same offer may fail if seats reach zero.

        Args:
            flight_offers: List of priced FlightOffer objects.
            travelers: List of Traveler objects with required fields.
            ticketing_agreement: Optional ticketing agreement config.
            contacts: Optional agency contact info.

        Returns:
            FlightOrder object with state CREATED.

        Raises:
            ValueError: If preconditions are not met (not priced, sold out, expired, missing fields).
        """
        # Validate flight_offers is a non-empty list
        if not flight_offers or not isinstance(flight_offers, list):
            return {"error": {"status": 400, "code": "INVALID_FLIGHT_OFFERS", "title": "flight_offers must be a non-empty list"}}

        if not travelers or not isinstance(travelers, list):
            return {"error": {"status": 400, "code": "INVALID_TRAVELERS", "title": "travelers must be a non-empty list"}}

        if len(travelers) < 1:
            return {"error": {"status": 400, "code": "NO_TRAVELERS", "title": "At least one traveler is required"}}

        if len(travelers) > 9:
            return {"error": {"status": 400, "code": "TOO_MANY_TRAVELERS", "title": "Maximum 9 travelers allowed"}}

        # Parse flight offers
        parsed_offers = []
        for fo_dict in flight_offers:
            try:
                offer = FlightOffer(**fo_dict)
            except Exception as e:
                return {"error": {"status": 400, "code": "INVALID_OFFER", "title": f"Invalid flight offer: {str(e)}"}}

            # Check if offer was priced (has grand_total)
            if not offer.price.grand_total:
                return {
                    "error": {
                        "status": 400,
                        "code": "OFFER_NOT_PRICED",
                        "title": "Offer must be priced before booking",
                    }
                }

            # Check if offer is booked through our system (must be in priced_offers or have grand_total)
            if offer.id not in self.config.priced_offers:
                return {
                    "error": {
                        "status": 400,
                        "code": "OFFER_NOT_PRICED",
                        "title": "Offer must be priced before booking",
                    }
                }

            # Check if sold out (check global seat inventory first, fall back to offer's own)
            remaining = self.config.remaining_seats.get(offer.id, offer.number_of_bookable_seats)
            if remaining <= 0:
                return {
                    "error": {
                        "status": 400,
                        "code": "OFFER_SOLD_OUT",
                        "title": "Offer has no bookable seats remaining",
                    }
                }

            # Check expiration
            current_date = self.config.current_date
            if offer.last_ticketing_date < current_date:
                return {
                    "error": {
                        "status": 400,
                        "code": "OFFER_EXPIRED",
                        "title": f"Offer expired on {offer.last_ticketing_date}, current date is {current_date}",
                    }
                }

            parsed_offers.append(offer)

        # Validate travelers
        parsed_travelers = []
        for idx, t_dict in enumerate(travelers):
            if not isinstance(t_dict, dict):
                return {"error": {"status": 422, "code": "INVALID_TRAVELER", "title": f"Traveler at index {idx} must be a dictionary"}}

            # Validate required fields
            required_traveler_fields = ["id", "date_of_birth", "name", "gender", "contact"]
            for field in required_traveler_fields:
                if field not in t_dict:
                    return {
                        "error": {
                            "status": 422,
                            "code": "MISSING_FIELD",
                            "title": f"Traveler missing required field: {field}",
                        }
                    }

            name = t_dict.get("name", {})
            if not isinstance(name, dict):
                return {"error": {"status": 422, "code": "INVALID_NAME", "title": "Traveler name must be an object"}}
            if "first_name" not in name or "last_name" not in name:
                return {
                    "error": {
                        "status": 422,
                        "code": "MISSING_NAME_FIELDS",
                        "title": "Traveler name must contain first_name and last_name",
                    }
                }

            contact = t_dict.get("contact", {})
            if not isinstance(contact, dict):
                return {"error": {"status": 422, "code": "INVALID_CONTACT", "title": "Traveler contact must be an object"}}
            if "email_address" not in contact:
                return {
                    "error": {
                        "status": 422,
                        "code": "MISSING_EMAIL",
                        "title": "Traveler contact must contain email_address",
                    }
                }
            if "phones" not in contact:
                return {
                    "error": {
                        "status": 422,
                        "code": "MISSING_PHONES",
                        "title": "Traveler contact must contain phones",
                    }
                }

            try:
                traveler = Traveler(**t_dict)
            except Exception as e:
                return {"error": {"status": 422, "code": "INVALID_TRAVELER_DATA", "title": f"Invalid traveler data: {str(e)}"}}

            parsed_travelers.append(traveler)

        # Parse ticketing agreement
        parsed_agreement = None
        if ticketing_agreement:
            try:
                parsed_agreement = TicketingAgreement(**ticketing_agreement)
            except Exception as e:
                return {"error": {"status": 400, "code": "INVALID_TICKETING_AGREEMENT", "title": f"Invalid ticketing agreement: {str(e)}"}}

        # Create the flight order
        order_id = self._generate_order_id()
        now = self._get_current_datetime()
        now_str = now.strftime("%Y-%m-%dT%H:%M:%SZ")

        # Generate associated records (PNRs)
        associated_records = []
        for fo_idx, offer in enumerate(parsed_offers):
            pnr = self._generate_pnr(f"{order_id}_{fo_idx}")
            record = AssociatedRecord(
                reference=pnr,
                creation_date=now_str,
                origin_system_code="GDS",
                flight_offer_id=offer.id,
            )
            associated_records.append(record)

        # Build the order
        order = FlightOrder(
            id=order_id,
            type="flight-order",
            flight_offers=parsed_offers,
            travelers=parsed_travelers,
            associated_records=associated_records,
            state="CREATED",
            ticketing_agreement=parsed_agreement,
            created_at=now_str,
            updated_at=now_str,
        )

        # Decrement number_of_bookable_seats globally by number of travelers
        num_travelers = len(parsed_travelers)
        for offer in parsed_offers:
            old_remaining = self.config.remaining_seats.get(offer.id, offer.number_of_bookable_seats)
            new_remaining = max(0, old_remaining - num_travelers)
            self.config.remaining_seats[offer.id] = new_remaining
            offer.number_of_bookable_seats = new_remaining

        # Store the order
        self.config.orders[order_id] = order

        # Store creation call count BEFORE increment so auto-transition
        # sees the correct baseline (calls_since_creation = 1, not 0).
        self.config.order_creation_calls[order_id] = self.config.tool_call_counter

        self._increment_tool_counter()

        return order.model_dump()

    @tool
    def get_flight_order(self, flight_order_id: str) -> dict:
        """Retrieve a flight order by its ID.

        Args:
            flight_order_id: The ID of the flight order to retrieve.

        Returns:
            FlightOrder object.

        Raises:
            ValueError: If the order is not found.
        """
        if flight_order_id not in self.config.orders:
            return {"error": {"status": 404, "code": "ORDER_NOT_FOUND", "title": f"Flight order '{flight_order_id}' not found"}}

        order = self.config.orders[flight_order_id]
        self._increment_tool_counter()
        return order.model_dump()

    @tool
    def cancel_flight_order(self, flight_order_id: str) -> dict:
        """Cancel an unticketed flight order.

        Args:
            flight_order_id: The ID of the flight order to cancel.

        Returns:
            Dictionary with status and flight_order_id.

        Raises:
            ValueError: If the order cannot be cancelled (ticketed, already cancelled, or not found).
        """
        if flight_order_id not in self.config.orders:
            return {"error": {"status": 404, "code": "ORDER_NOT_FOUND", "title": f"Flight order '{flight_order_id}' not found"}}

        order = self.config.orders[flight_order_id]

        if order.state == "TICKETED":
            return {
                "error": {
                    "status": 400,
                    "code": "CANNOT_CANCEL_TICKETED",
                    "title": "Cannot cancel a ticketed order. Ticket refunds are not supported.",
                }
            }

        if order.state == "CANCELLED":
            return {
                "error": {
                    "status": 400,
                    "code": "ALREADY_CANCELLED",
                    "title": "Order is already cancelled.",
                }
            }

        if order.state not in ("CREATED", "CONFIRMED"):
            return {
                "error": {
                    "status": 400,
                    "code": "INVALID_STATE",
                    "title": f"Cannot cancel order in state '{order.state}'",
                }
            }

        # Cancel the order
        now = self._get_current_datetime()
        now_str = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        order.state = "CANCELLED"
        order.cancelled_at = now_str
        order.updated_at = now_str

        self._increment_tool_counter()

        return {
            "status": "CANCELLED",
            "flight_order_id": flight_order_id,
        }

    @tool
    def search_airports(self, keyword: str, max_results: int = 10) -> dict:
        """Search airports reference data by keyword.

        Args:
            keyword: Search keyword (min 2 chars). Matches IATA code, city name, or airport name.
            max_results: Maximum results to return (1-20).

        Returns:
            Dictionary with 'data' containing Location objects.

        Raises:
            ValueError: If keyword is too short.
        """
        if len(keyword) < 2:
            return {"error": {"status": 400, "code": "KEYWORD_TOO_SHORT", "title": "Keyword must be at least 2 characters"}}

        max_results = max(1, min(20, max_results))

        keyword_upper = keyword.upper()
        keyword_lower = keyword.lower()

        results = []
        for ap in self.config.airports.values():
            # Case-insensitive prefix match on code, city_name, or name
            if (ap.iata_code.startswith(keyword_upper) or
                ap.city_name.lower().startswith(keyword_lower) or
                ap.name.lower().startswith(keyword_lower)):
                location = Location(
                    id=f"A{ap.iata_code}",
                    iata_code=ap.iata_code,
                    name=ap.name,
                    subtype="AIRPORT",
                    detailed_name=f"{ap.name.upper()} ({ap.iata_code}) {ap.country_code}",
                )
                results.append(location)

            if len(results) >= max_results:
                break

        # Sort for determinism
        results.sort(key=lambda x: x.iata_code)

        self._increment_tool_counter()

        return {"data": [r.model_dump() for r in results[:max_results]]}

    @tool
    def lookup_airline(self, airline_codes: str) -> dict:
        """Look up airline information by IATA codes.

        Args:
            airline_codes: Comma-separated IATA airline codes (e.g., 'BA,AA,IB').

        Returns:
            Dictionary with 'data' containing Airline objects.

        Raises:
            ValueError: If any code is in invalid format.
        """
        if not airline_codes or not isinstance(airline_codes, str):
            return {"error": {"status": 400, "code": "INVALID_CODES", "title": "airline_codes must be a comma-separated string"}}

        codes = [c.strip().upper() for c in airline_codes.split(",")]
        codes = [c for c in codes if c]

        if not codes:
            return {"error": {"status": 400, "code": "NO_CODES", "title": "At least one airline code is required"}}

        # Validate each code is exactly 2 uppercase alphanumeric
        code_pattern = re.compile(r"^[A-Z0-9]{2}$")
        for code in codes:
            if not code_pattern.match(code):
                return {
                    "error": {
                        "status": 400,
                        "code": "INVALID_CODE_FORMAT",
                        "title": f"Airline code '{code}' is not valid. Must be exactly 2 uppercase alphanumeric characters.",
                    }
                }

        results = []
        for code in codes:
            if code in self.config.airlines:
                airline = self.config.airlines[code]
                results.append(airline.model_dump())
            else:
                # Unknown airline - still return partial data
                results.append({
                    "iata_code": code,
                    "name": f"Unknown Airline ({code})",
                    "icao_code": None,
                })

        self._increment_tool_counter()

        return {"data": results}


TOOL_CLASS = FlightBooking
