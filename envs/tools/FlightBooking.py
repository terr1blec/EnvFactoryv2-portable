"""
FlightBooking — Amadeus-Inspired Flight Booking Environment

Manages the full lifecycle of flight reservations: searching flights,
confirming pricing, creating bookings, retrieving orders, and canceling
unticketed orders.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# =============================================================================
# Database Schema — Pydantic v2 models
# =============================================================================

class Airport(BaseModel):
    """Reference data for an airport used as origin/destination."""
    iata_code: str = Field(..., description="IATA airport code (exactly 3 uppercase alphanumeric). Unique.")
    name: str = Field(..., description="Full airport name, 1–100 characters.")
    city_name: str = Field(..., description="City where airport is located.")
    country_code: str = Field(..., description="ISO 3166-1 alpha-2 country code, e.g., 'GB'.")
    latitude: float = Field(..., ge=-90.0, le=90.0, description="Latitude in decimal degrees.")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="Longitude in decimal degrees.")
    timezone_offset: str = Field(..., pattern=r'^[+-]\d{2}:\d{2}$', description="UTC offset string, e.g., '+01:00'.")


class Airline(BaseModel):
    """Reference data for an airline operating flights."""
    iata_code: str = Field(..., description="IATA airline designator (exactly 2 uppercase alphanumeric). Unique.")
    name: str = Field(..., description="Full airline name, e.g., 'British Airways'.")
    icao_code: Optional[str] = Field(default=None, description="ICAO three-letter code, nullable.")


class Fee(BaseModel):
    """A single fee component in a price breakdown."""
    amount: str = Field(..., description="Fee amount as decimal string.")
    type: str = Field(..., description="Fee type, e.g., 'TICKETING', 'SUPPLIER'.")


class Price(BaseModel):
    """Price object with currency, base, fees, and total amounts."""
    currency: str = Field(default="EUR", description="ISO 4217 currency code, 3 chars.")
    total: str = Field(..., description="Total price including all taxes and fees as decimal string.")
    base: str = Field(..., description="Base fare before taxes/fees as decimal string.")
    fees: List[Fee] = Field(default_factory=list, description="Breakdown of additional fees.")
    grand_total: str = Field(..., description="Grand total amount as decimal string.")


class SegmentEndpoint(BaseModel):
    """Departure or arrival endpoint with IATA code, terminal, and timestamp."""
    iata_code: str = Field(..., description="IATA airport code.")
    terminal: Optional[str] = Field(default=None, description="Terminal identifier, nullable.")
    at: str = Field(..., description="ISO 8601 datetime for the departure/arrival time.")


class Segment(BaseModel):
    """A single flight segment within an itinerary."""
    id: str = Field(..., description="Segment identifier.")
    departure: SegmentEndpoint = Field(..., description="Departure endpoint.")
    arrival: SegmentEndpoint = Field(..., description="Arrival endpoint.")
    carrier_code: str = Field(..., description="Marketing carrier IATA 2-letter code.")
    number: str = Field(..., description="Flight number, e.g., '3150'.")
    aircraft_code: str = Field(..., description="IATA aircraft type code, e.g., '320' for A320.")
    operating_carrier_code: str = Field(..., description="Operating carrier IATA 2-letter code.")
    duration: str = Field(..., description="ISO 8601 duration string, e.g., 'PT2H30M'.")
    number_of_stops: int = Field(default=0, ge=0, description="Number of intermediate stops.")
    blacklisted_in_eu: bool = Field(default=False, description="EU safety blacklist flag.")


class Itinerary(BaseModel):
    """An itinerary containing one or more segments for a direction of travel."""
    duration: str = Field(..., description="Total journey duration, ISO 8601.")
    segments: List[Segment] = Field(..., min_length=1, description="Individual flight segments.")


class FareDetailsBySegment(BaseModel):
    """Per-segment fare details for a traveler pricing."""
    segment_id: str = Field(..., description="Segment identifier this detail applies to.")
    cabin: str = Field(..., description="Cabin class, e.g., 'ECONOMY', 'BUSINESS'.")
    fare_basis: str = Field(..., description="Fare basis code, e.g., 'FLEX'.")
    branded_fare: str = Field(default="", description="Branded fare label.")
    class_value: str = Field(..., description="Booking class code, e.g., 'M'.")
    included_checked_bags: int = Field(default=0, ge=0, description="Number of included checked bags.")


class TravelerPricing(BaseModel):
    """Per-traveler pricing breakdown with fare details by segment."""
    traveler_id: str = Field(..., description="Traveler ID, e.g., '1', '2'.")
    fare_option: str = Field(default="STANDARD", description="Fare option selected.")
    traveler_type: str = Field(default="ADULT", description="Passenger type: 'ADULT', 'CHILD', etc.")
    price: Price = Field(..., description="Per-traveler price structure.")
    fare_details_by_segment: List[FareDetailsBySegment] = Field(
        ..., min_length=1, description="Per-segment fare details."
    )


class FlightOffer(BaseModel):
    """A search result representing a bookable flight itinerary with pricing."""
    type: str = Field(default="flight-offer", description="Resource type discriminator.")
    id: str = Field(..., description="Unique offer identifier, pattern 'off_' + alphanumeric.")
    source: str = Field(default="GDS", description="Source system, 'GDS' or 'DIRECT'.")
    instant_ticketing_required: bool = Field(default=False, description="Must be ticketed immediately upon booking.")
    one_way: bool = Field(default=False, description="True for one-way, false for round-trip.")
    last_ticketing_date: str = Field(..., description="ISO 8601 date deadline for ticketing.")
    number_of_bookable_seats: int = Field(..., ge=0, le=9, description="Remaining bookable seats, 0–9.")
    itineraries: List[Itinerary] = Field(
        ..., min_length=1, max_length=2, description="1 itinerary for one-way, 2 for round-trip."
    )
    price: Price = Field(..., description="Total price including base fare, taxes, and fees.")
    validating_airline_codes: List[str] = Field(
        ..., min_length=1, max_length=5, description="Airline IATA codes that can validate this offer."
    )
    traveler_pricings: List[TravelerPricing] = Field(
        ..., min_length=1, max_length=9, description="Per-traveler pricing breakdown."
    )


class AssociatedRecord(BaseModel):
    """Booking reference from the GDS/airline system."""
    reference: str = Field(
        ..., pattern=r'^[A-Z0-9]{6}$', description="6-char alphanumeric PNR/booking reference."
    )
    creation_date: str = Field(..., description="ISO 8601 datetime when the PNR was created.")
    origin_system_code: str = Field(default="GDS", description="System that created the reference.")
    flight_offer_id: str = Field(..., description="References the flight offer within the order.")


class Traveler(BaseModel):
    """Personal and document information for a passenger on a booking."""
    id: str = Field(..., description="Traveler index within the order, e.g., '1', '2'.")
    date_of_birth: str = Field(..., pattern=r'^\d{4}-\d{2}-\d{2}$', description="ISO 8601 date (YYYY-MM-DD).")
    name: dict = Field(..., description="Object with 'first_name' and 'last_name' strings.")
    gender: str = Field(..., pattern=r'^(MALE|FEMALE)$', description="Gender: 'MALE' or 'FEMALE'.")
    contact: dict = Field(
        ..., description="Object with 'email_address' (string) and 'phones' (list of {device_type, country_calling_code, number})."
    )
    documents: List[dict] = Field(default_factory=list, description="List of travel documents (passport, etc.).")


class FlightOrder(BaseModel):
    """A confirmed booking record created after pricing and submitting traveler information."""
    id: str = Field(..., description="Unique flight order ID.")
    type: str = Field(default="flight-order", description="Resource type discriminator.")
    flight_offers: List[FlightOffer] = Field(
        ..., min_length=1, description="The priced flight offers that were booked."
    )
    travelers: List[Traveler] = Field(
        ..., min_length=1, max_length=9, description="Traveler information submitted at booking."
    )
    associated_records: List[AssociatedRecord] = Field(
        default_factory=list, description="Booking references from the GDS/airline."
    )
    state: str = Field(
        default="CREATED",
        pattern=r'^(CREATED|CONFIRMED|TICKETED|CANCELLED)$',
        description="Current state of the order."
    )
    ticketing_agreement: Optional[dict] = Field(
        default=None, description="Optional agreement: {option: 'DELAY_TO_CANCEL'|'TICKET_IMMEDIATELY', delay: str}."
    )
    queuing_office_id: Optional[str] = Field(default=None, description="Amadeus office ID for queue management.")
    created_at: str = Field(..., description="ISO 8601 datetime of order creation.")
    updated_at: str = Field(..., description="ISO 8601 datetime of last modification.")
    cancelled_at: Optional[str] = Field(default=None, description="ISO 8601 datetime of cancellation.")


class Location(BaseModel):
    """Result from airport/city search for autocomplete lookup."""
    id: str = Field(..., description="Identifier: 'A' (airport) or 'C' (city) + IATA code.")
    iata_code: str = Field(..., pattern=r'^[A-Z]{3}$', description="IATA location code, 3 uppercase chars.")
    name: str = Field(..., description="Location name.")
    subtype: str = Field(..., pattern=r'^(AIRPORT|CITY)$', description="Location type: 'AIRPORT' or 'CITY'.")
    detailed_name: str = Field(..., description="Formatted name, e.g., 'LONDON HEATHROW (LHR) United Kingdom'.")


# =============================================================================
# Pre-seeded Reference Data
# =============================================================================

def _default_airports() -> Dict[str, Airport]:
    """Return the pre-seeded airports table keyed by IATA code."""
    raw = [
        ("MAD", "Adolfo Suárez Madrid–Barajas Airport", "Madrid", "ES", 40.4936, -3.5668, "+01:00"),
        ("BCN", "Barcelona–El Prat Airport", "Barcelona", "ES", 41.2971, 2.0785, "+01:00"),
        ("LHR", "London Heathrow Airport", "London", "GB", 51.4700, -0.4543, "+00:00"),
        ("CDG", "Charles de Gaulle International Airport", "Paris", "FR", 49.0097, 2.5479, "+01:00"),
        ("FRA", "Frankfurt am Main Airport", "Frankfurt", "DE", 50.0333, 8.5706, "+01:00"),
        ("AMS", "Amsterdam Airport Schiphol", "Amsterdam", "NL", 52.3086, 4.7639, "+01:00"),
        ("FCO", "Leonardo da Vinci–Fiumicino Airport", "Rome", "IT", 41.8003, 12.2389, "+01:00"),
        ("JFK", "John F. Kennedy International Airport", "New York", "US", 40.6413, -73.7781, "-05:00"),
        ("LAX", "Los Angeles International Airport", "Los Angeles", "US", 33.9416, -118.4085, "-08:00"),
        ("ORD", "O'Hare International Airport", "Chicago", "US", 41.9742, -87.9073, "-06:00"),
        ("ATL", "Hartsfield–Jackson Atlanta International Airport", "Atlanta", "US", 33.6407, -84.4277, "-05:00"),
        ("HND", "Tokyo Haneda Airport", "Tokyo", "JP", 35.5494, 139.7798, "+09:00"),
        ("SIN", "Singapore Changi Airport", "Singapore", "SG", 1.3502, 103.9940, "+08:00"),
        ("DXB", "Dubai International Airport", "Dubai", "AE", 25.2532, 55.3657, "+04:00"),
        ("GRU", "São Paulo/Guarulhos International Airport", "São Paulo", "BR", -23.4255, -46.4819, "-03:00"),
        ("SYD", "Sydney Kingsford Smith Airport", "Sydney", "AU", -33.9399, 151.1753, "+10:00"),
        ("NRT", "Narita International Airport", "Tokyo", "JP", 35.7647, 140.3864, "+09:00"),
        ("MUC", "Munich Airport", "Munich", "DE", 48.3538, 11.7861, "+01:00"),
        ("MIA", "Miami International Airport", "Miami", "US", 25.7932, -80.2906, "-05:00"),
        ("DEL", "Indira Gandhi International Airport", "Delhi", "IN", 28.5562, 77.1000, "+05:30"),
    ]
    return {
        code: Airport(
            iata_code=code, name=name, city_name=city, country_code=cc,
            latitude=lat, longitude=lon, timezone_offset=tz
        )
        for code, name, city, cc, lat, lon, tz in raw
    }


def _default_airlines() -> Dict[str, Airline]:
    """Return the pre-seeded airlines table keyed by IATA code."""
    raw = [
        ("IB", "Iberia", "IBE"),
        ("BA", "British Airways", "BAW"),
        ("AF", "Air France", "AFR"),
        ("LH", "Lufthansa", "DLH"),
        ("KL", "KLM Royal Dutch Airlines", "KLM"),
        ("AA", "American Airlines", "AAL"),
        ("DL", "Delta Air Lines", "DAL"),
        ("UA", "United Airlines", "UAL"),
        ("EK", "Emirates", "UAE"),
        ("QR", "Qatar Airways", "QTR"),
        ("SQ", "Singapore Airlines", "SIA"),
        ("NH", "All Nippon Airways", "ANA"),
        ("AZ", "ITA Airways", "ITY"),
        ("TK", "Turkish Airlines", "THY"),
        ("VY", "Vueling Airlines", "VLG"),
    ]
    return {
        code: Airline(iata_code=code, name=name, icao_code=icao)
        for code, name, icao in raw
    }


# Each schedule entry: (origin, destination, carrier, flight_number, dep_time, arr_time,
#                       duration_iso, base_price_cents, aircraft_code)
_SCHEDULES_DATA = [
    ("MAD", "BCN", "IB", "3001", "07:00", "08:05", "PT1H05M", 4500, "320"),
    ("MAD", "BCN", "VY", "1005", "14:30", "15:35", "PT1H05M", 3800, "320"),
    ("BCN", "MAD", "IB", "3002", "09:00", "10:05", "PT1H05M", 4500, "320"),
    ("MAD", "LHR", "IB", "3160", "09:30", "11:00", "PT2H30M", 8500, "321"),
    ("MAD", "LHR", "BA", "458", "16:45", "18:15", "PT2H30M", 9500, "320"),
    ("LHR", "MAD", "BA", "459", "07:15", "10:45", "PT2H30M", 9500, "320"),
    ("MAD", "CDG", "IB", "3400", "06:50", "09:00", "PT2H10M", 7500, "319"),
    ("CDG", "MAD", "AF", "1300", "10:30", "12:40", "PT2H10M", 8000, "320"),
    ("LHR", "CDG", "BA", "306", "06:25", "08:45", "PT1H20M", 6000, "319"),
    ("CDG", "LHR", "AF", "1180", "18:00", "18:20", "PT1H20M", 6500, "318"),
    ("LHR", "JFK", "BA", "177", "18:30", "21:00", "PT7H30M", 35000, "777"),
    ("JFK", "LHR", "BA", "178", "22:00", "10:00+1", "PT7H00M", 37000, "777"),
    ("MAD", "JFK", "IB", "6251", "12:25", "15:45", "PT8H20M", 42000, "330"),
    ("JFK", "MAD", "IB", "6250", "17:30", "06:45+1", "PT8H15M", 44000, "330"),
    ("AMS", "FRA", "KL", "1777", "09:00", "10:05", "PT1H05M", 5500, "737"),
    ("FRA", "AMS", "LH", "1002", "14:00", "15:05", "PT1H05M", 5500, "320"),
    ("SIN", "NRT", "SQ", "12", "09:00", "17:30", "PT7H30M", 52000, "359"),
    ("NRT", "SIN", "SQ", "11", "10:30", "17:30", "PT7H00M", 50000, "359"),
    ("DXB", "LHR", "EK", "29", "09:55", "14:15", "PT7H20M", 38000, "388"),
    ("LHR", "DXB", "EK", "30", "21:00", "07:00+1", "PT7H00M", 39000, "388"),
    ("ATL", "LAX", "DL", "410", "08:00", "10:10", "PT4H10M", 18000, "739"),
    ("LAX", "ATL", "DL", "411", "12:00", "19:25", "PT4H25M", 19500, "739"),
]

# Aircraft code → type mapping for display
_AIRCRAFT_MAP = {
    "320": "A320",
    "321": "A321",
    "319": "A319",
    "318": "A318",
    "777": "777",
    "330": "A330",
    "737": "737",
    "359": "A350",
    "388": "A380",
    "739": "737-900",
}


def _deterministic_seed(value: str) -> int:
    """Return a deterministic integer from a string (no builtin hash)."""
    return sum(ord(c) for c in value)


def _encode_counter_base36(counter: int, length: int = 6) -> str:
    """Encode a counter as a base-36 uppercase alphanumeric string padded to length."""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    n = counter
    result = []
    while n > 0:
        result.append(chars[n % 36])
        n //= 36
    while len(result) < length:
        result.append("0")
    return "".join(result[::-1])[:length]


def _format_price_cents(cents: int) -> str:
    """Convert cents to a decimal string with two decimal places."""
    euros = cents / 100.0
    return f"{euros:.2f}"


def _add_days_to_date(date_str: str, days: int) -> str:
    """Add days to a YYYY-MM-DD date string."""
    year = int(date_str[0:4])
    month = int(date_str[5:7])
    day = int(date_str[8:10])
    # Simple day arithmetic (works within a reasonable range)
    day += days
    # Basic month rollover
    days_in_month = [0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    while day > days_in_month[month]:
        day -= days_in_month[month]
        month += 1
        if month > 12:
            month = 1
            year += 1
    while day < 1:
        month -= 1
        if month < 1:
            month = 12
            year -= 1
        day += days_in_month[month]
    return f"{year:04d}-{month:02d}-{day:02d}"


def _parse_date_to_ymd(date_str: str) -> tuple:
    """Parse YYYY-MM-DD to (year, month, day) integers."""
    return int(date_str[0:4]), int(date_str[5:7]), int(date_str[8:10])


def _date_cmp(date_a: str, date_b: str) -> int:
    """Compare two YYYY-MM-DD dates. Returns -1, 0, or 1."""
    ya, ma, da = _parse_date_to_ymd(date_a)
    yb, mb, db = _parse_date_to_ymd(date_b)
    ta = ya * 10000 + ma * 100 + da
    tb = yb * 10000 + mb * 100 + db
    if ta < tb:
        return -1
    if ta > tb:
        return 1
    return 0


def _apply_time_to_date(date_str: str, time_str: str) -> str:
    """Combine YYYY-MM-DD date with HH:MM time, handling +1 day notation."""
    hour = int(time_str[0:2])
    minute = int(time_str[3:5])
    plus_days = 0
    if "+1" in time_str:
        plus_days = 1
        time_str = time_str.replace("+1", "")
        hour = int(time_str[0:2])
        minute = int(time_str[3:5])
    result_date = date_str
    if plus_days:
        result_date = _add_days_to_date(date_str, plus_days)
    return f"{result_date}T{hour:02d}:{minute:02d}:00"


# =============================================================================
# Main Environment State
# =============================================================================

class FlightBookingState(BaseModel):
    """Top-level state model holding the complete environment state."""
    current_time: str = Field(
        default="2024-06-01T00:00:00Z",
        description="Current simulated time as ISO 8601 string."
    )
    airports: Dict[str, Airport] = Field(
        default_factory=_default_airports,
        description="Airports reference data, keyed by IATA code."
    )
    airlines: Dict[str, Airline] = Field(
        default_factory=_default_airlines,
        description="Airlines reference data, keyed by IATA code."
    )
    orders: Dict[str, FlightOrder] = Field(
        default_factory=dict,
        description="Persisted flight orders, keyed by order ID."
    )
    offer_counter: int = Field(default=0, ge=0, description="Counter for deterministic offer ID generation.")
    order_counter: int = Field(default=0, ge=0, description="Counter for deterministic order ID generation.")
    tool_call_counter: int = Field(default=0, ge=0, description="Counts tool calls for auto-cancellation logic.")
    # Track how many seats have been used per schedule entry key
    schedule_booked_seats: Dict[str, int] = Field(
        default_factory=dict,
        description="Number of seats already booked per schedule (keyed by route_key)."
    )
    # Counter for PNR generation (per order)
    pnr_counter: int = Field(default=1, ge=1, description="Counter for deterministic PNR generation.")
    # Track tool_call_counter at which each DELAY_TO_CANCEL order was created
    delay_cancel_creation_calls: Dict[str, int] = Field(
        default_factory=dict,
        description="Maps order ID to the tool_call_counter value at creation time for DELAY_TO_CANCEL orders."
    )


DATABASE_SCHEMA = [
    Airport, Airline, Fee, Price, SegmentEndpoint, Segment, Itinerary,
    FareDetailsBySegment, TravelerPricing, FlightOffer, AssociatedRecord,
    Traveler, FlightOrder, Location, FlightBookingState,
]


# =============================================================================
# Environment Class
# =============================================================================

class FlightBooking:
    """Flight booking environment inspired by the Amadeus Self-Service API.

    Manages flight reservations: search, price, book, retrieve, cancel.
    ALL state lives in self.config (a FlightBookingState model).
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = FlightBookingState(**config)

    def _current_date_str(self) -> str:
        """Return the current date portion (YYYY-MM-DD) from the simulated time."""
        return self.config.current_time[:10]

    def _next_offer_id(self) -> str:
        """Generate the next deterministic offer ID."""
        self.config.offer_counter += 1
        return f"off_{self.config.offer_counter}"

    def _next_order_id(self) -> str:
        """Generate the next deterministic order ID."""
        self.config.order_counter += 1
        return f"order_{self.config.order_counter}"

    def _next_pnr(self) -> str:
        """Generate a deterministic 6-char uppercase alphanumeric PNR reference."""
        pnr = _encode_counter_base36(self.config.pnr_counter, 6)
        self.config.pnr_counter += 1
        return pnr

    def _increment_tool_call(self) -> None:
        """Increment the tool call counter and run auto-cancellation checks."""
        self.config.tool_call_counter += 1
        self._auto_cancel_delayed_orders()

    def _auto_cancel_delayed_orders(self) -> None:
        """Auto-cancel orders with DELAY_TO_CANCEL that have aged out.

        Orders created with ticketing_agreement option 'DELAY_TO_CANCEL' and
        delay '6D' are auto-cancelled after 5 subsequent tool calls if still
        in CREATED state.
        """
        to_cancel: List[str] = []
        current_call = self.config.tool_call_counter
        for oid, order in self.config.orders.items():
            if order.state != "CREATED":
                continue
            if not order.ticketing_agreement:
                continue
            ta = order.ticketing_agreement
            if ta.get("option") == "DELAY_TO_CANCEL" and ta.get("delay") == "6D":
                creation_call = self.config.delay_cancel_creation_calls.get(oid)
                if creation_call is not None and (current_call - creation_call) >= 5:
                    to_cancel.append(oid)

        now_iso = self.config.current_time
        for oid in to_cancel:
            order = self.config.orders[oid]
            order.state = "CANCELLED"
            order.cancelled_at = now_iso
            order.updated_at = now_iso

    def _build_schedule_key(self, origin: str, destination: str, carrier: str, flight_number: str) -> str:
        """Build a unique key for a schedule entry."""
        return f"{origin}_{destination}_{carrier}_{flight_number}"

    def _get_available_seats(self, schedule_key: str, base_seats: int = 7) -> int:
        """Get remaining available seats for a schedule entry."""
        booked = self.config.schedule_booked_seats.get(schedule_key, 0)
        remaining = base_seats - booked
        return max(0, min(remaining, 9))

    def _book_seats(self, schedule_key: str, count: int) -> None:
        """Decrement available seats for a schedule entry."""
        current = self.config.schedule_booked_seats.get(schedule_key, 0)
        self.config.schedule_booked_seats[schedule_key] = current + count

    def _build_flight_offer(
        self,
        schedule_entry: tuple,
        departure_date: str,
        return_date: Optional[str],
        adults: int,
        children: int,
    ) -> FlightOffer:
        """Build a FlightOffer from a schedule entry and search parameters."""
        origin, destination, carrier, flight_number, dep_time, arr_time, duration_iso, base_price_cents, aircraft_code = schedule_entry

        schedule_key = self._build_schedule_key(origin, destination, carrier, flight_number)
        available_seats = self._get_available_seats(schedule_key)
        available_seats = min(available_seats, 9)

        one_way = (return_date is None)

        # Generate offer ID
        offer_id = self._next_offer_id()

        # Build departure/arrival datetimes
        dep_datetime = _apply_time_to_date(departure_date, dep_time)
        arr_datetime = _apply_time_to_date(departure_date, arr_time)

        # Build segment
        segment_id = f"{offer_id}_seg_0"
        segment = Segment(
            id=segment_id,
            departure=SegmentEndpoint(iata_code=origin, terminal=None, at=dep_datetime),
            arrival=SegmentEndpoint(iata_code=destination, terminal=None, at=arr_datetime),
            carrier_code=carrier,
            number=flight_number,
            aircraft_code=aircraft_code,
            operating_carrier_code=carrier,
            duration=duration_iso,
            number_of_stops=0,
            blacklisted_in_eu=False,
        )

        date_for_ticketing = departure_date

        # If round-trip, build second itinerary
        itineraries_data: List[Itinerary] = []
        itineraries_data.append(Itinerary(duration=duration_iso, segments=[segment]))

        if return_date is not None and not one_way:
            # Find return flight: same route reversed
            return_segments = []
            for sch in _SCHEDULES_DATA:
                r_origin, r_destination, r_carrier, r_flight_num, r_dep, r_arr, r_dur, r_price, r_ac = sch
                if r_origin == destination and r_destination == origin:
                    # Found a return flight
                    r_dep_dt = _apply_time_to_date(return_date, r_dep)
                    r_arr_dt = _apply_time_to_date(return_date, r_arr)
                    r_seg_id = f"{offer_id}_seg_1"
                    r_seg = Segment(
                        id=r_seg_id,
                        departure=SegmentEndpoint(iata_code=r_origin, terminal=None, at=r_dep_dt),
                        arrival=SegmentEndpoint(iata_code=r_destination, terminal=None, at=r_arr_dt),
                        carrier_code=r_carrier,
                        number=r_flight_num,
                        aircraft_code=r_ac,
                        operating_carrier_code=r_carrier,
                        duration=r_dur,
                        number_of_stops=0,
                        blacklisted_in_eu=False,
                    )
                    return_segments.append(r_seg)
                    break
            if return_segments:
                itineraries_data.append(Itinerary(duration=return_segments[0].duration, segments=return_segments))
            else:
                # No return flight found, fall back to one-way
                one_way = True

        # Calculate price
        # Base price is the scheduled base price per traveler. Total price = base + fees.
        total_base_cents = base_price_cents
        fee_cents = 500  # 5.00 EUR ticketing fee
        total_cents = total_base_cents + fee_cents

        base_str = _format_price_cents(total_base_cents)
        fee_str = _format_price_cents(fee_cents)
        total_str = _format_price_cents(total_cents)

        price = Price(
            currency="EUR",
            total=total_str,
            base=base_str,
            fees=[Fee(amount=fee_str, type="TICKETING")],
            grand_total=total_str,
        )

        # Set last_ticketing_date — typically 3 days before departure
        last_ticketing_date = _add_days_to_date(date_for_ticketing, -3)
        if _date_cmp(last_ticketing_date, self._current_date_str()) < 0:
            last_ticketing_date = self._current_date_str()

        # Validating airline codes
        validating_airline_codes = [carrier]

        # Build traveler pricings
        traveler_pricings: List[TravelerPricing] = []
        traveler_idx = 1
        for _ in range(adults):
            tp = TravelerPricing(
                traveler_id=str(traveler_idx),
                fare_option="STANDARD",
                traveler_type="ADULT",
                price=Price(
                    currency="EUR",
                    total=total_str,
                    base=base_str,
                    fees=[Fee(amount=fee_str, type="TICKETING")],
                    grand_total=total_str,
                ),
                fare_details_by_segment=[
                    FareDetailsBySegment(
                        segment_id=segment_id,
                        cabin="ECONOMY",
                        fare_basis="FLEX",
                        class_value="M",
                        included_checked_bags=1,
                    )
                ],
            )
            traveler_pricings.append(tp)
            traveler_idx += 1
        for _ in range(children):
            child_price_cents = int(total_base_cents * 0.67)  # child at 67% of base
            child_fee_cents = 500
            child_total_cents = child_price_cents + child_fee_cents
            tp = TravelerPricing(
                traveler_id=str(traveler_idx),
                fare_option="STANDARD",
                traveler_type="CHILD",
                price=Price(
                    currency="EUR",
                    total=_format_price_cents(child_total_cents),
                    base=_format_price_cents(child_price_cents),
                    fees=[Fee(amount=_format_price_cents(child_fee_cents), type="TICKETING")],
                    grand_total=_format_price_cents(child_total_cents),
                ),
                fare_details_by_segment=[
                    FareDetailsBySegment(
                        segment_id=segment_id,
                        cabin="ECONOMY",
                        fare_basis="CHILD",
                        class_value="M",
                        included_checked_bags=1,
                    )
                ],
            )
            traveler_pricings.append(tp)
            traveler_idx += 1

        return FlightOffer(
            id=offer_id,
            source="GDS",
            instant_ticketing_required=False,
            one_way=one_way,
            last_ticketing_date=last_ticketing_date,
            number_of_bookable_seats=available_seats,
            itineraries=itineraries_data,
            price=price,
            validating_airline_codes=validating_airline_codes,
            traveler_pricings=traveler_pricings,
        )

    # -------------------------------------------------------------------------
    # Tools
    # -------------------------------------------------------------------------

    @tool
    def set_current_time(self, datetime_str: str) -> dict:
        """Set the current simulated date/time.

        Advances the environment clock so that time-dependent checks
        (offer expiration, auto-cancellation) can be triggered.

        Args:
            datetime_str: ISO 8601 datetime string (e.g., '2024-06-10T00:00:00Z').

        Returns:
            Dictionary confirming the new current time.
        """
        self.config.current_time = datetime_str
        self._increment_tool_call()
        return {"current_time": self.config.current_time}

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

        Searches the simulated GDS inventory and returns up to max_results
        FlightOffer objects matching the criteria. Requires valid IATA codes
        (must be in airports reference data) and date in YYYY-MM-DD format.

        Args:
            origin_location_code: IATA airport/city code of origin (e.g., 'MAD').
            destination_location_code: IATA airport/city code of destination (e.g., 'ATH').
            departure_date: Departure date in YYYY-MM-DD format.
            return_date: Return date for round-trip. If omitted, one-way search.
            adults: Number of adult passengers (1–9).
            children: Number of children (0–8).
            max_results: Maximum number of flight offers to return (1–50).
            currency_code: ISO 4217 currency code, e.g., 'EUR'.
            non_stop: If true, only return direct (non-stop) flights.

        Returns:
            Dictionary with 'data' (list of FlightOffer dicts) and 'meta' (count).

        Raises:
            400: If origin/destination codes invalid, date format invalid,
                 or adults + children > 9.
        """

        # Validate IATA codes
        if origin_location_code not in self.config.airports:
            return {"error": True, "status": 400, "message": f"Invalid origin location code: {origin_location_code}"}
        if destination_location_code not in self.config.airports:
            return {"error": True, "status": 400, "message": f"Invalid destination location code: {destination_location_code}"}

        # Validate date format (basic check)
        if not (len(departure_date) == 10 and departure_date[4] == '-' and departure_date[7] == '-'):
            return {"error": True, "status": 400, "message": "Invalid departure date format. Use YYYY-MM-DD."}

        # Validate adults + children
        total_pax = adults + children
        if total_pax > 9:
            return {"error": True, "status": 400, "message": "Total number of passengers (adults + children) cannot exceed 9."}
        if adults < 1 or adults > 9:
            return {"error": True, "status": 400, "message": "Adults must be between 1 and 9."}
        if children < 0 or children > 8:
            return {"error": True, "status": 400, "message": "Children must be between 0 and 8."}

        self._increment_tool_call()

        # Clamp max_results
        max_results = max(1, min(max_results, 50))

        # Find matching schedules
        matched_schedules = []
        for sch in _SCHEDULES_DATA:
            s_origin, s_destination, carrier, fnum, dep_time, arr_time, dur, price_cents, ac = sch
            if s_origin == origin_location_code and s_destination == destination_location_code:
                matched_schedules.append(sch)

        if not matched_schedules:
            return {"data": [], "meta": {"count": 0}}

        # Generate offers from matched schedules
        offers: List[FlightOffer] = []
        for sch in matched_schedules:
            offer = self._build_flight_offer(
                sch, departure_date, return_date, adults, children
            )
            if return_date and not offer.one_way:
                # Round-trip, already has 2 itineraries
                pass
            elif return_date:
                # Was supposed to be round-trip but no return found; still include as one-way
                pass
            offers.append(offer)

        # Sort deterministically by price then by id
        offers.sort(key=lambda o: (float(o.price.total), o.id))

        # Apply non_stop filter (all our routes are non-stop, so no effect)
        # Just cap results
        offers = offers[:max_results]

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
        """Revalidate a flight offer against live inventory.

        Simulates a hidden price-check where the offer's price may change.
        With ~10% probability the total price increases 5–15%.
        With ~5% probability the offer becomes no longer bookable.
        Otherwise price is confirmed as originally returned.

        Args:
            flight_offer: The complete FlightOffer object as returned by
                          search_flight_offers.
            include: Optional 'detailed-fare-rules' to include fare rules.

        Returns:
            Dictionary with 'data' containing the revalidated flight offer.

        Raises:
            400: If flight_offer structure is invalid (missing type field or malformed).
        """

        # Validate structure
        if not isinstance(flight_offer, dict):
            return {"error": True, "status": 400, "message": "Invalid offer structure: must be a dictionary."}
        if "type" not in flight_offer:
            return {"error": True, "status": 400, "message": "Invalid offer structure: missing 'type' field."}

        # Parse the flight offer
        try:
            offer = FlightOffer(**flight_offer)
        except Exception as e:
            return {"error": True, "status": 400, "message": f"Invalid flight offer structure: {str(e)}"}

        self._increment_tool_call()

        # Determine deterministic "random" outcome based on offer id and tool call counter
        seed_value = _deterministic_seed(offer.id) + self.config.tool_call_counter * 7
        outcome_roll = seed_value % 100  # 0–99

        updated_offer = offer.model_copy(deep=True)

        if outcome_roll < 5:
            # 5% chance: sold out
            updated_offer.number_of_bookable_seats = 0
        elif outcome_roll < 15:
            # 10% chance: price increase by 5–15%
            increase_pct = 5 + (seed_value % 11)  # 5–15%
            old_total_cents = int(float(offer.price.total) * 100)
            increase_cents = old_total_cents * increase_pct // 100
            new_total_cents = old_total_cents + increase_cents
            old_base_cents = int(float(offer.price.base) * 100)
            new_base_cents = old_base_cents + (old_base_cents * increase_pct // 100)
            # Update fees proportionally
            new_fees = []
            for fee in offer.price.fees:
                old_fee_cents = int(float(fee.amount) * 100)
                new_fee_cents = old_fee_cents + (old_fee_cents * increase_pct // 100)
                new_fees.append(Fee(amount=_format_price_cents(new_fee_cents), type=fee.type))

            updated_offer.price = Price(
                currency=offer.price.currency,
                total=_format_price_cents(new_total_cents),
                base=_format_price_cents(new_base_cents),
                fees=new_fees,
                grand_total=_format_price_cents(new_total_cents),
            )
            # Update traveler pricings
            updated_tps = []
            for tp in offer.traveler_pricings:
                old_tp_total_cents = int(float(tp.price.total) * 100)
                new_tp_total_cents = old_tp_total_cents + (old_tp_total_cents * increase_pct // 100)
                old_tp_base_cents = int(float(tp.price.base) * 100)
                new_tp_base_cents = old_tp_base_cents + (old_tp_base_cents * increase_pct // 100)
                new_tp_fees = []
                for fee in tp.price.fees:
                    old_cents = int(float(fee.amount) * 100)
                    new_cents = old_cents + (old_cents * increase_pct // 100)
                    new_tp_fees.append(Fee(amount=_format_price_cents(new_cents), type=fee.type))
                updated_tps.append(TravelerPricing(
                    traveler_id=tp.traveler_id,
                    fare_option=tp.fare_option,
                    traveler_type=tp.traveler_type,
                    price=Price(
                        currency=tp.price.currency,
                        total=_format_price_cents(new_tp_total_cents),
                        base=_format_price_cents(new_tp_base_cents),
                        fees=new_tp_fees,
                        grand_total=_format_price_cents(new_tp_total_cents),
                    ),
                    fare_details_by_segment=tp.fare_details_by_segment,
                ))
            updated_offer.traveler_pricings = updated_tps
        # else: no change, confirmed at original amount

        booking_reqs = {
            "required_documents": ["PASSPORT", "DATE_OF_BIRTH"],
        }

        result = {
            "data": {
                "type": "flight-offers-pricing",
                "flight_offers": [updated_offer.model_dump()],
                "booking_requirements": booking_reqs,
            }
        }

        if include == "detailed-fare-rules":
            result["data"]["fare_rules"] = {
                "refundable": False,
                "changeable": True,
                "change_penalty": {"amount": "50.00", "currency": "EUR"},
            }

        return result

    @tool
    def create_flight_order(
        self,
        flight_offers: list,
        travelers: list,
        ticketing_agreement: Optional[dict] = None,
        contacts: Optional[list] = None,
    ) -> dict:
        """Create a flight order (booking).

        Validates that all flight offers have been priced (grand_total present),
        number_of_bookable_seats > 0 for each offer, current date is before
        last_ticketing_date, and all required traveler fields are provided.

        Args:
            flight_offers: One or more priced FlightOffer objects (as returned
                          by price_flight_offer).
            travelers: Traveler information array. Each traveler must have id,
                      date_of_birth, name, gender, contact.
            ticketing_agreement: Optional agreement object.
            contacts: Optional agency contact info.

        Returns:
            FlightOrder object (state='CREATED') as a dictionary.

        Raises:
            400: If validation fails (missing fields, expired offer, sold-out offer,
                 unpriced offer).
            422: If traveler data validation fails.
        """

        # Validate flight offers
        if not flight_offers:
            return {"error": True, "status": 400, "message": "At least one flight offer is required."}

        parsed_offers: List[FlightOffer] = []
        for fo_data in flight_offers:
            # Check for grand_total (must have been priced)
            if not isinstance(fo_data, dict):
                return {"error": True, "status": 400, "message": "Each flight offer must be a dictionary."}
            price_data = fo_data.get("price", {})
            if not price_data.get("grand_total"):
                return {"error": True, "status": 400, "message": "Offer must be priced before booking (missing grand_total)."}
            try:
                parsed_offers.append(FlightOffer(**fo_data))
            except Exception as e:
                return {"error": True, "status": 400, "message": f"Invalid flight offer structure: {str(e)}"}

        # Validate travelers
        if not travelers:
            return {"error": True, "status": 400, "message": "At least one traveler is required."}
        if len(travelers) > 9:
            return {"error": True, "status": 400, "message": "Maximum 9 travelers per order."}

        parsed_travelers: List[Traveler] = []
        for t_data in travelers:
            if not isinstance(t_data, dict):
                return {"error": True, "status": 422, "message": "Each traveler must be a dictionary."}
            # Validate required fields
            missing = []
            for req in ("id", "date_of_birth", "name", "gender", "contact"):
                if req not in t_data:
                    missing.append(req)
            if missing:
                return {
                    "error": True, "status": 422,
                    "message": f"Traveler missing required fields: {', '.join(missing)}"
                }
            name = t_data.get("name", {})
            if not isinstance(name, dict) or "first_name" not in name or "last_name" not in name:
                return {"error": True, "status": 422, "message": "Traveler name must include 'first_name' and 'last_name'."}
            contact = t_data.get("contact", {})
            if "email_address" not in contact or "phones" not in contact:
                return {"error": True, "status": 422, "message": "Traveler contact must include 'email_address' and 'phones'."}
            try:
                parsed_travelers.append(Traveler(**t_data))
            except Exception as e:
                return {"error": True, "status": 422, "message": f"Invalid traveler data: {str(e)}"}

        # Check each offer's validity
        current_date = self._current_date_str()
        for offer in parsed_offers:
            if offer.number_of_bookable_seats <= 0:
                return {"error": True, "status": 400, "message": f"Offer {offer.id} is sold out (no bookable seats)."}
            if _date_cmp(current_date, offer.last_ticketing_date) > 0:
                return {
                    "error": True, "status": 400,
                    "message": f"Offer {offer.id} has expired (last ticketing date: {offer.last_ticketing_date})."
                }

        self._increment_tool_call()

        # Build the flight order
        order_id = self._next_order_id()
        now_iso = self.config.current_time

        # Generate associated records (1-2 PNRs)
        associated_records: List[AssociatedRecord] = []
        num_pnrs = 1 + (self.config.order_counter % 2)  # 1 or 2 based on order counter
        for i in range(num_pnrs):
            pnr = self._next_pnr()
            offer_id_for_record = parsed_offers[i % len(parsed_offers)].id
            associated_records.append(AssociatedRecord(
                reference=pnr,
                creation_date=now_iso,
                origin_system_code="GDS",
                flight_offer_id=offer_id_for_record,
            ))

        order = FlightOrder(
            id=order_id,
            type="flight-order",
            flight_offers=parsed_offers,
            travelers=parsed_travelers,
            associated_records=associated_records,
            state="CREATED",
            ticketing_agreement=ticketing_agreement,
            queuing_office_id=None,
            created_at=now_iso,
            updated_at=now_iso,
            cancelled_at=None,
        )

        # Decrement seats on source offers (global invariant)
        # We need to identify which schedule entries these offers came from
        # The offers have itineraries with segments; extract origin/destination/carrier/flight
        num_travelers = len(parsed_travelers)
        for offer in parsed_offers:
            for itinerary in offer.itineraries:
                for segment in itinerary.segments:
                    schedule_key = self._build_schedule_key(
                        segment.departure.iata_code,
                        segment.arrival.iata_code,
                        segment.carrier_code,
                        segment.number,
                    )
                    self._book_seats(schedule_key, num_travelers)

        # Record creation tool call for DELAY_TO_CANCEL tracking
        if ticketing_agreement is not None and ticketing_agreement.get("option") == "DELAY_TO_CANCEL":
            self.config.delay_cancel_creation_calls[order_id] = self.config.tool_call_counter

        # Persist the order
        self.config.orders[order_id] = order

        return order.model_dump()

    @tool
    def get_flight_order(self, flight_order_id: str) -> dict:
        """Retrieve a flight order by its ID.

        Args:
            flight_order_id: The ID of the flight order to retrieve.

        Returns:
            FlightOrder object with current state.

        Raises:
            404: If order not found.
        """

        if flight_order_id not in self.config.orders:
            return {"error": True, "status": 404, "message": f"Flight order not found: {flight_order_id}"}

        self._increment_tool_call()

        order = self.config.orders[flight_order_id]
        return order.model_dump()

    @tool
    def cancel_flight_order(self, flight_order_id: str) -> dict:
        """Cancel an unticketed flight order.

        Precondition: order state must be 'CREATED' or 'CONFIRMED'.
        If order is already 'TICKETED', cancellation is not allowed.
        If already 'CANCELLED', returns 400.

        Args:
            flight_order_id: The ID of the flight order to cancel.

        Returns:
            Dictionary with status and flight_order_id.

        Raises:
            400: If order is ticketed, already cancelled, or not found.
            404: If order not found.
        """

        if flight_order_id not in self.config.orders:
            return {"error": True, "status": 404, "message": f"Flight order not found: {flight_order_id}"}

        order = self.config.orders[flight_order_id]

        if order.state == "TICKETED":
            return {"error": True, "status": 400, "message": "Cannot cancel a ticketed order."}
        if order.state == "CANCELLED":
            return {"error": True, "status": 400, "message": "Order is already cancelled."}
        if order.state not in ("CREATED", "CONFIRMED"):
            return {"error": True, "status": 400, "message": f"Order in state '{order.state}' cannot be cancelled."}

        self._increment_tool_call()

        # Perform cancellation
        now_iso = self.config.current_time
        order.state = "CANCELLED"
        order.cancelled_at = now_iso
        order.updated_at = now_iso

        return {"status": "CANCELLED", "flight_order_id": flight_order_id}

    @tool
    def confirm_flight_order(self, flight_order_id: str) -> dict:
        """Confirm a flight order, transitioning it from CREATED to CONFIRMED.

        In the Amadeus workflow, this simulates ticketing processing starting.
        Precondition: order state must be 'CREATED'.

        Args:
            flight_order_id: The ID of the flight order to confirm.

        Returns:
            FlightOrder object with updated state.

        Raises:
            400: If order is not in CREATED state, or not found.
            404: If order not found.
        """

        if flight_order_id not in self.config.orders:
            return {"error": True, "status": 404, "message": f"Flight order not found: {flight_order_id}"}

        order = self.config.orders[flight_order_id]

        if order.state != "CREATED":
            return {
                "error": True, "status": 400,
                "message": f"Order must be in CREATED state to confirm, current state: {order.state}"
            }

        self._increment_tool_call()

        order.state = "CONFIRMED"
        order.updated_at = self.config.current_time

        return order.model_dump()

    @tool
    def ticket_flight_order(self, flight_order_id: str) -> dict:
        """Ticket a flight order, transitioning it from CONFIRMED to TICKETED.

        This represents the final ticketing step after confirmation.
        Precondition: order state must be 'CONFIRMED'.

        Args:
            flight_order_id: The ID of the flight order to ticket.

        Returns:
            FlightOrder object with updated state.

        Raises:
            400: If order is not in CONFIRMED state, or not found.
            404: If order not found.
        """

        if flight_order_id not in self.config.orders:
            return {"error": True, "status": 404, "message": f"Flight order not found: {flight_order_id}"}

        order = self.config.orders[flight_order_id]

        if order.state != "CONFIRMED":
            return {
                "error": True, "status": 400,
                "message": f"Order must be in CONFIRMED state to ticket, current state: {order.state}"
            }

        self._increment_tool_call()

        order.state = "TICKETED"
        order.updated_at = self.config.current_time

        return order.model_dump()

    @tool
    def search_airports(self, keyword: str, max_results: int = 10) -> dict:
        """Search airports reference data by IATA code, city name, or airport name.

        Performs a case-insensitive prefix match.

        Args:
            keyword: Search keyword, minimum 2 characters.
            max_results: Maximum number of results (1–20).

        Returns:
            Dictionary with 'data' containing matching Location objects.

        Raises:
            400: If keyword is too short (< 2 characters).
        """

        if len(keyword) < 2:
            return {"error": True, "status": 400, "message": "Keyword must be at least 2 characters."}

        self._increment_tool_call()

        max_results = max(1, min(max_results, 20))
        keyword_upper = keyword.upper()

        matches: List[Location] = []
        for apt in self.config.airports.values():
            # Case-insensitive prefix match on IATA code, city name, or airport name
            if (apt.iata_code.upper().startswith(keyword_upper)
                    or apt.city_name.upper().startswith(keyword_upper)
                    or apt.name.upper().startswith(keyword_upper)):
                detailed = f"{apt.name.upper()} ({apt.iata_code}) {apt.country_code}"
                loc = Location(
                    id=f"A{apt.iata_code}",
                    iata_code=apt.iata_code,
                    name=apt.name,
                    subtype="AIRPORT",
                    detailed_name=detailed,
                )
                matches.append(loc)

        matches.sort(key=lambda loc: loc.iata_code)
        matches = matches[:max_results]

        return {"data": [m.model_dump() for m in matches]}

    @tool
    def lookup_airline(self, airline_codes: str) -> dict:
        """Look up airline information by IATA airline codes.

        Args:
            airline_codes: Comma-separated IATA airline codes (e.g., 'BA,AA,IB').

        Returns:
            Dictionary with 'data' containing Airline objects.

        Raises:
            400: If any code has invalid format (not exactly 2 uppercase alphanumeric).
        """

        codes = [c.strip() for c in airline_codes.split(",") if c.strip()]
        if not codes:
            return {"error": True, "status": 400, "message": "At least one airline code is required."}

        # Validate each code
        import re
        code_pattern = re.compile(r'^[A-Z0-9]{2}$')
        for code in codes:
            if not code_pattern.match(code):
                return {
                    "error": True, "status": 400,
                    "message": f"Invalid airline code format: '{code}'. Codes must be exactly 2 uppercase alphanumeric characters."
                }

        self._increment_tool_call()

        results: List[Airline] = []
        for code in codes:
            if code in self.config.airlines:
                results.append(self.config.airlines[code])
            else:
                # Unknown airline — return a stub
                results.append(Airline(iata_code=code, name=f"Unknown Airline ({code})", icao_code=None))

        return {"data": [r.model_dump() for r in results]}


TOOL_CLASS = FlightBooking
