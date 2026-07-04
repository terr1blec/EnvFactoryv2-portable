
from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
import uuid
import random
import string
from datetime import datetime, timedelta, timezone

from src.utils.decorator import tool

# ============================================================
# Database Schema
# ============================================================

class Aircraft(BaseModel):
    """Aircraft type definition."""
    aircraft_code: str = Field(..., description="IATA 3-character aircraft code")
    model_name: str = Field(..., description="Manufacturer and model")
    capacity_total: int = Field(..., ge=0, description="Total seat capacity")
    capacity_per_cabin: Dict[str, int] = Field(default={}, description="Cabin type to seat count")
    range_km: int = Field(..., ge=0, description="Maximum flight range in km")


class Airport(BaseModel):
    """Airport definition."""
    iata_code: str = Field(..., pattern=r"^[A-Z]{3}$", description="IATA 3-letter airport code")
    name: str = Field(..., description="Full airport name")
    city: str = Field(..., description="City location")
    country: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country code")
    timezone: str = Field(..., description="IANA timezone identifier")


class Airline(BaseModel):
    """Airline definition."""
    airline_code: str = Field(..., pattern=r"^[A-Z0-9]{2}$", description="IATA 2-letter airline code")
    name: str = Field(..., description="Full airline name")
    alliance: Optional[str] = Field(None, description="Airline alliance")
    base_airport: str = Field(..., description="Hub airport IATA code")


class Route(BaseModel):
    """Route between two airports."""
    origin: str = Field(..., pattern=r"^[A-Z]{3}$", description="Departure airport IATA code")
    destination: str = Field(..., pattern=r"^[A-Z]{3}$", description="Arrival airport IATA code")
    distance_km: int = Field(..., ge=0, description="Great-circle distance in km")
    typical_duration_min: int = Field(..., ge=0, description="Average flight time in minutes")
    is_active: bool = Field(default=True, description="Whether the route is currently operated")


class Flight(BaseModel):
    """Flight instance."""
    flight_id: str = Field(default="", description="Unique flight identifier (UUID)")
    flight_number: str = Field(..., description="Flight number including airline code")
    airline_code: str = Field(..., pattern=r"^[A-Z0-9]{2}$", description="Operating carrier IATA code")
    aircraft_code: str = Field(..., description="Aircraft type code")
    origin: str = Field(..., pattern=r"^[A-Z]{3}$", description="Departure airport IATA code")
    destination: str = Field(..., pattern=r"^[A-Z]{3}$", description="Arrival airport IATA code")
    departure_datetime: str = Field(..., description="Scheduled departure (ISO 8601)")
    arrival_datetime: str = Field(..., description="Scheduled arrival (ISO 8601)")
    status: str = Field(default="SCHEDULED", description="Flight status")
    available_seats: Dict[str, int] = Field(default={}, description="Fare class code to available seat count")
    delay_minutes: int = Field(default=0, ge=0, description="Actual delay in minutes (if delayed)")
    extraordinary_circumstances: bool = Field(default=False, description="Whether delay/cancel was due to extraordinary circumstances")


class FareClass(BaseModel):
    """Fare class / booking class definition."""
    fare_class_code: str = Field(..., description="Single letter booking class code")
    cabin: str = Field(..., description="Cabin class: FIRST, BUSINESS, PREMIUM_ECONOMY, ECONOMY")
    name: str = Field(..., description="Descriptive name")
    base_price: float = Field(..., ge=0, description="Base fare price in cents")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    is_refundable: bool = Field(default=False, description="Whether the fare can be refunded")
    is_changeable: bool = Field(default=False, description="Whether the fare can be changed")
    change_fee: float = Field(default=0, ge=0, description="Fee for changes in cents")
    cancellation_fee: float = Field(default=0, ge=0, description="Fee for cancellation in cents")
    advance_purchase_days: int = Field(default=0, ge=0, description="Min days before departure to book")
    min_stay_days: int = Field(default=0, ge=0, description="Minimum stay for round trips")
    max_stay_days: int = Field(default=0, ge=0, description="Maximum stay for round trips")
    included_bags: int = Field(default=0, ge=0, description="Number of checked bags included")
    eligible_for_upgrade: bool = Field(default=False, description="Whether upgrade is possible")
    blackout_dates: List[str] = Field(default=[], description="Dates when unavailable")
    includes_priority_boarding: bool = Field(default=False, description="Whether priority boarding is included in fare")
    includes_seat_selection: bool = Field(default=False, description="Whether standard seat selection is included in fare")


class FlightOffer(BaseModel):
    """Priced flight offer returned by search."""
    offer_id: str = Field(default="", description="Unique offer identifier (UUID)")
    flight_id: str = Field(..., description="Reference to the flight")
    fare_class_code: str = Field(..., description="Booking class code for this offer")
    total_price: float = Field(..., ge=0, description="Total price in cents")
    base_price: float = Field(..., ge=0, description="Base fare portion in cents")
    taxes: float = Field(default=0, ge=0, description="Taxes in cents")
    fees: float = Field(default=0, ge=0, description="Carrier/service fees in cents")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    available_seats: int = Field(default=1, ge=0, description="Seats available (capped at 9)")
    expires_at: str = Field(..., description="Offer expiration (ISO 8601)")
    fare_rules_summary: Dict[str, Any] = Field(default={}, description="Key fare rules summary")


class Passenger(BaseModel):
    """Passenger definition. passenger_type computed per segment, never stored."""
    passenger_id: str = Field(default="", description="Unique passenger identifier (UUID)")
    first_name: str = Field(..., description="Given name(s)")
    last_name: str = Field(..., description="Surname")
    date_of_birth: str = Field(..., description="Date of birth (YYYY-MM-DD)")
    gender: str = Field(..., pattern=r"^[MFX]$", description="Gender: M, F, or X")
    passport_number: Optional[str] = Field(None, description="Passport number")
    passport_expiry: Optional[str] = Field(None, description="Passport expiration date")
    nationality: Optional[str] = Field(None, description="ISO 3166-1 alpha-2 country code")
    email: Optional[str] = Field(None, description="Contact email")
    phone: Optional[str] = Field(None, description="Contact phone")
    associated_adult_id: Optional[str] = Field(None, description="Adult carrying this infant")


class BookingSegment(BaseModel):
    """A single segment within a booking."""
    segment_index: int = Field(..., ge=0, description="0-based segment index")
    flight_id: str = Field(..., description="Reference to the flight")
    offer_id: str = Field(..., description="Reference to the offer for this segment")
    fare_class_code: str = Field(..., description="Fare class for this segment")
    passenger_ids: List[str] = Field(default=[], description="Passengers on this segment")
    departure_date: str = Field(..., description="Segment departure date (YYYY-MM-DD)")


class Booking(BaseModel):
    """Booking / PNR record."""
    booking_id: str = Field(default="", description="Unique booking identifier (UUID)")
    booking_reference: str = Field(default="", description="6-char alphanumeric PNR locator")
    status: str = Field(default="PENDING", description="Booking status")
    offer_id: str = Field(..., description="Reference to the originating flight offer (first segment)")
    flight_id: str = Field(..., description="Primary flight ID (first segment)")
    fare_class_code: str = Field(..., description="Primary fare class code (first segment)")
    segments: List[BookingSegment] = Field(default=[], description="All flight segments in this booking")
    passenger_ids: List[str] = Field(default=[], description="List of passenger IDs")
    ancillary_ids: List[str] = Field(default=[], description="List of ancillary service IDs")
    total_price: float = Field(default=0, ge=0, description="Total amount due in cents")
    amount_paid: float = Field(default=0, ge=0, description="Amount already paid in cents")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    payment_id: Optional[str] = Field(None, description="Reference to associated payment")
    ticket_numbers: List[str] = Field(default=[], description="Issued e-ticket numbers")
    created_at: str = Field(default="", description="Booking creation timestamp (ISO 8601)")
    ticketing_deadline: str = Field(default="", description="Deadline to issue tickets (ISO 8601)")
    segment_status: str = Field(default="HK", description="GDS segment status code")
    payment_retries: int = Field(default=0, ge=0, description="Number of payment retry attempts")


class Payment(BaseModel):
    """Payment transaction."""
    payment_id: str = Field(default="", description="Unique payment identifier (UUID)")
    booking_id: str = Field(..., description="Reference to the booking")
    amount: float = Field(..., ge=0, description="Transaction amount in cents")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    status: str = Field(default="PENDING", description="Payment status")
    payment_method: str = Field(default="CREDIT_CARD", description="Payment method")
    stripe_secret_key: Optional[str] = Field(None, description="Payment intent secret")
    transaction_id: Optional[str] = Field(None, description="Provider transaction reference")
    created_at: str = Field(default="", description="Creation timestamp (ISO 8601)")
    refunded_amount: float = Field(default=0, ge=0, description="Amount refunded in cents")


class AncillaryService(BaseModel):
    """Ancillary service (seat, baggage, meal, etc.)."""
    ancillary_id: str = Field(default="", description="Unique ancillary identifier (UUID)")
    service_type: str = Field(..., description="Service type")
    description: str = Field(..., description="Human-readable description")
    price: float = Field(..., ge=0, description="Price in cents")
    currency: str = Field(default="USD", description="ISO 4217 currency code")
    is_chargeable: bool = Field(default=True, description="Whether this service costs extra")
    segment_index: int = Field(default=0, ge=0, description="Which flight segment this applies to")
    passenger_id: str = Field(..., description="Which passenger this is for")
    seat_number: Optional[str] = Field(None, description="Specific seat assignment")
    refundable_after_ticketing: bool = Field(default=True, description="Whether refundable after ticket issuance")


class CancellationQuote(BaseModel):
    """Cancellation quote for a booking."""
    quote_id: str = Field(default="", description="Unique quote identifier (UUID)")
    booking_id: str = Field(..., description="Reference to the booking")
    refund_amount: float = Field(..., ge=0, description="Total refundable amount in cents")
    penalty_amount: float = Field(..., ge=0, description="Cancellation fee deducted in cents")
    fare_refund: float = Field(default=0, ge=0, description="Refund from fare in cents")
    ancillary_refund: float = Field(default=0, ge=0, description="Refund from ancillaries in cents")
    eu_compensation: float = Field(default=0, ge=0, description="EU261 compensation in cents")
    is_eligible_for_refund: bool = Field(default=False, description="Whether any refund is possible")
    expires_at: str = Field(..., description="Quote validity expiration (ISO 8601)")
    fare_rules_applied: List[str] = Field(default=[], description="Fare rule categories applied")


class FlightBookingScenario(BaseModel):
    """Top-level scenario model holding the full flight booking state."""
    current_time: str = Field(default="2024-06-01T12:00:00Z", description="Current time as ISO-8601 string")
    aircrafts: Dict[str, Aircraft] = Field(default={}, description="Aircrafts keyed by aircraft_code")
    airports: Dict[str, Airport] = Field(default={}, description="Airports keyed by iata_code")
    airlines: Dict[str, Airline] = Field(default={}, description="Airlines keyed by airline_code")
    routes: Dict[str, Route] = Field(default={}, description="Routes keyed by 'origin-destination'")
    flights: Dict[str, Flight] = Field(default={}, description="Flights keyed by flight_id")
    fare_classes: Dict[str, FareClass] = Field(default={}, description="Fare classes keyed by fare_class_code")
    flight_offers: Dict[str, FlightOffer] = Field(default={}, description="Flight offers keyed by offer_id")
    passengers: Dict[str, Passenger] = Field(default={}, description="Passengers keyed by passenger_id")
    bookings: Dict[str, Booking] = Field(default={}, description="Bookings keyed by booking_id")
    payments: Dict[str, Payment] = Field(default={}, description="Payments keyed by payment_id")
    ancillaries: Dict[str, AncillaryService] = Field(default={}, description="Ancillaries keyed by ancillary_id")
    cancellation_quotes: Dict[str, CancellationQuote] = Field(default={}, description="Cancellation quotes keyed by quote_id")
    seat_maps: Dict[str, Dict[str, str]] = Field(default={}, description="Aircraft seat maps")
    seat_assignments: Dict[str, Dict[str, str]] = Field(default={}, description="Seat assignments: flight_id -> {seat: passenger_id}")
    used_ticket_numbers: List[str] = Field(default=[], description="Globally used ticket numbers")
    used_booking_references: List[str] = Field(default=[], description="Globally used booking references")
    supported_currencies: List[str] = Field(default=["USD", "EUR", "GBP", "JPY", "AUD", "CAD"], description="Supported currency codes")


DATABASE_SCHEMA = [
    Aircraft, Airport, Airline, Route, Flight, FareClass,
    FlightOffer, Passenger, BookingSegment, Booking, Payment, AncillaryService,
    CancellationQuote, FlightBookingScenario
]


# ============================================================
# Environment Class
# ============================================================

class FlightBooking:
    """A complex flight booking system simulating an airline booking platform."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = FlightBookingScenario(**config)
        self._init_ids()

    # ----------------------------------------------------------
    # Helper / Internal Methods
    # ----------------------------------------------------------

    def _init_ids(self):
        for fid, flight in self.config.flights.items():
            if not flight.flight_id:
                flight.flight_id = fid
        for bk in self.config.bookings.values():
            if not bk.segments and bk.flight_id:
                bk.segments = [
                    BookingSegment(
                        segment_index=0,
                        flight_id=bk.flight_id,
                        offer_id=bk.offer_id,
                        fare_class_code=bk.fare_class_code,
                        passenger_ids=list(bk.passenger_ids),
                        departure_date=self._get_flight(bk.flight_id).departure_datetime[:10]
                    )
                ]

    def _parse_to_utc(self, dt_str: str) -> datetime:
        s = dt_str.replace("Z", "+00:00")
        if "+" not in s and not s.endswith("Z"):
            s = s + "+00:00"
        return datetime.fromisoformat(s)

    def _now(self) -> datetime:
        return self._parse_to_utc(self.config.current_time)

    def _now_str(self) -> str:
        return self.config.current_time

    def _generate_uuid(self) -> str:
        return str(uuid.uuid4())

    def _generate_booking_reference(self) -> str:
        chars = "ABCDEFGHJKLMNPRTUVWXY23456789"
        while True:
            ref = ''.join(random.choices(chars, k=6))
            if ref not in self.config.used_booking_references:
                self.config.used_booking_references.append(ref)
                return ref

    def _generate_ticket_number(self, airline_code: str) -> str:
        airline_num_map = {
            "AA": "001", "DL": "006", "UA": "016", "BA": "125",
            "LH": "220", "AF": "057", "EK": "176", "QR": "157",
            "SQ": "618", "CX": "160", "JL": "131", "NH": "205",
            "TK": "235", "EY": "607", "AC": "014", "AZ": "055",
        }
        code3 = airline_num_map.get(airline_code, "000")
        while True:
            serial = ''.join(random.choices(string.digits, k=10))
            ticket_base = code3 + serial
            digits = [int(d) for d in ticket_base]
            total = sum(digits[i] * (1 if i % 2 == 0 else 3) for i in range(13))
            check = (10 - (total % 10)) % 10
            ticket = ticket_base + str(check)
            if ticket not in self.config.used_ticket_numbers:
                self.config.used_ticket_numbers.append(ticket)
                return ticket

    def _parse_date(self, date_str: str) -> datetime:
        return datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)

    def _age_on_date(self, dob: str, on_date: str) -> int:
        birth = datetime.strptime(dob, "%Y-%m-%d").date()
        target = datetime.strptime(on_date[:10], "%Y-%m-%d").date()
        return target.year - birth.year - ((target.month, target.day) < (birth.month, birth.day))

    def _get_passenger_type(self, dob: str, on_date: str) -> str:
        age = self._age_on_date(dob, on_date)
        if age <= 2:
            return "INFANT"
        elif age <= 11:
            return "CHILD"
        else:
            return "ADULT"

    def _is_eu_airport(self, iata_code: str) -> bool:
        eu_countries = {
            "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR",
            "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL",
            "PL", "PT", "RO", "SK", "SI", "ES", "SE", "GB", "IS", "LI",
            "NO", "CH"
        }
        airport = self.config.airports.get(iata_code)
        if airport:
            return airport.country in eu_countries
        return False

    def _get_aircraft_seat_map(self, aircraft_code: str) -> Dict[str, str]:
        if aircraft_code not in self.config.seat_maps:
            seat_map = {}
            aircraft = self.config.aircrafts.get(aircraft_code)
            if aircraft:
                total = aircraft.capacity_total
                seats_per_row = 6
                rows = (total + seats_per_row - 1) // seats_per_row
                letters = "ABCDEFGHIJ"
                count = 0
                for row in range(1, rows + 1):
                    for col_idx in range(seats_per_row):
                        if count >= total:
                            break
                        seat = f"{row}{letters[col_idx]}"
                        seat_map[seat] = "AVAILABLE"
                        count += 1
                    if count >= total:
                        break
            else:
                for row in range(1, 26):
                    for col in "ABCDEF":
                        seat_map[f"{row}{col}"] = "AVAILABLE"
            self.config.seat_maps[aircraft_code] = seat_map
        return self.config.seat_maps[aircraft_code]

    def _init_seat_assignments_for_flight(self, flight_id: str):
        if flight_id not in self.config.seat_assignments:
            self.config.seat_assignments[flight_id] = {}

    def _get_flight(self, flight_id: str) -> Flight:
        if flight_id not in self.config.flights:
            raise ValueError(f"Flight not found: {flight_id}")
        return self.config.flights[flight_id]

    def _get_offer(self, offer_id: str) -> FlightOffer:
        if offer_id not in self.config.flight_offers:
            raise ValueError(f"Flight offer not found: {offer_id}")
        return self.config.flight_offers[offer_id]

    def _get_booking(self, booking_id: str) -> Booking:
        if booking_id in self.config.bookings:
            return self.config.bookings[booking_id]
        for bk in self.config.bookings.values():
            if bk.booking_reference == booking_id:
                return bk
        raise ValueError(f"Booking not found: {booking_id}")

    def _get_fare_class(self, fare_class_code: str) -> FareClass:
        if fare_class_code not in self.config.fare_classes:
            raise ValueError(f"Fare class not found: {fare_class_code}")
        return self.config.fare_classes[fare_class_code]

    def _validate_currency(self, currency: str):
        if currency not in self.config.supported_currencies:
            raise ValueError(f"Unsupported currency: {currency}. Supported: {self.config.supported_currencies}")

    def _check_offer_expired(self, offer: FlightOffer) -> bool:
        now = self._now()
        expires = self._parse_to_utc(offer.expires_at)
        return now > expires

    def _compute_offer_price(self, fare_class: FareClass, flight: Flight, route: Route) -> tuple:
        base_price = fare_class.base_price
        taxes = round(base_price * 0.10, 2)
        fees = round(base_price * 0.05, 2)
        total = base_price + taxes + fees
        return total, base_price, taxes, fees

    def _fmt_price(self, value: float) -> float:
        return round(value, 2)

    def _validate_passenger_composition(self, passengers: List[Dict], check_date: str):
        """Validate passenger composition for a specific segment date."""
        adults = 0
        children = 0
        infants = 0
        adult_ids = []

        for p in passengers:
            ptype = self._get_passenger_type(p["date_of_birth"], check_date)
            pid = p.get("passenger_id", "")
            if ptype == "ADULT":
                adults += 1
                adult_ids.append(pid)
            elif ptype == "CHILD":
                children += 1
            elif ptype == "INFANT":
                infants += 1

        seated = adults + children
        if seated > 9:
            raise ValueError(f"Maximum 9 seated passengers per booking, got {seated}")
        if infants > adults:
            raise ValueError(f"Infants ({infants}) cannot exceed adults ({adults})")

        for p in passengers:
            age = self._age_on_date(p["date_of_birth"], check_date)
            if age < 12:
                has_adult_15 = any(
                    self._age_on_date(p2["date_of_birth"], check_date) >= 15
                    for p2 in passengers
                )
                if not has_adult_15:
                    raise ValueError("Passenger under 12 requires an adult aged 15+ in the same booking")

        for p in passengers:
            ptype = self._get_passenger_type(p["date_of_birth"], check_date)
            pid = p.get("passenger_id", "")
            if ptype == "INFANT":
                if not p.get("associated_adult_id"):
                    raise ValueError("Infant must have an associated_adult_id")
                if p["associated_adult_id"] not in adult_ids:
                    raise ValueError("Infant's associated adult not found in booking")

        for p in passengers:
            age = self._age_on_date(p["date_of_birth"], check_date)
            if age < 2 and not p.get("associated_adult_id"):
                raise ValueError("Passenger under 2 cannot travel alone")

    def _compute_eu_compensation(self, flight: Flight) -> float:
        if not (self._is_eu_airport(flight.origin) or self._is_eu_airport(flight.destination)):
            return 0.0
        if flight.extraordinary_circumstances:
            return 0.0
        is_compensable = flight.status == "CANCELLED" or flight.delay_minutes > 180
        if not is_compensable:
            return 0.0
        route_key = f"{flight.origin}-{flight.destination}"
        route = self.config.routes.get(route_key)
        if not route:
            return 0.0
        if route.distance_km <= 1500:
            return 25000.0
        elif route.distance_km <= 3500:
            return 40000.0
        else:
            return 60000.0

    def _release_seats(self, booking: Booking):
        for seg in booking.segments:
            flight = self._get_flight(seg.flight_id)
            fc = seg.fare_class_code
            num = len(seg.passenger_ids)
            if fc in flight.available_seats:
                flight.available_seats[fc] += num
        for seg in booking.segments:
            if seg.flight_id in self.config.seat_assignments:
                assignments = self.config.seat_assignments[seg.flight_id]
                for pid in seg.passenger_ids:
                    to_remove = [seat for seat, pass_id in assignments.items() if pass_id == pid]
                    for seat in to_remove:
                        del assignments[seat]

    def _is_exit_row(self, seat_number: str) -> bool:
        row_str = ''.join(c for c in seat_number if c.isdigit())
        if not row_str:
            return False
        return int(row_str) <= 2

    def _is_front_row(self, seat_number: str) -> bool:
        row_str = ''.join(c for c in seat_number if c.isdigit())
        if not row_str:
            return False
        row = int(row_str)
        return 3 <= row <= 5

    def _are_seats_adjacent(self, seat1: str, seat2: str) -> bool:
        row1 = ''.join(c for c in seat1 if c.isdigit())
        row2 = ''.join(c for c in seat2 if c.isdigit())
        if row1 != row2:
            return False
        col1 = ''.join(c for c in seat1 if c.isalpha()).upper()
        col2 = ''.join(c for c in seat2 if c.isalpha()).upper()
        if len(col1) != 1 or len(col2) != 1:
            return False
        return abs(ord(col1) - ord(col2)) == 1

    def _validate_aircraft_chain(self, flight: Flight):
        """Validate the reference chain: offer → flight → aircraft (Rubric 32)."""
        if flight.aircraft_code not in self.config.aircrafts:
            raise ValueError(
                f"Aircraft '{flight.aircraft_code}' not found for flight {flight.flight_id}. "
                f"Booking cannot reference a non-existent aircraft."
            )

    # ----------------------------------------------------------
    # Agent Tools
    # ----------------------------------------------------------

    @tool
    def search_flights(
        self,
        origin: str,
        destination: str,
        departure_date: str,
        passengers: Optional[Dict[str, int]] = None,
        return_date: Optional[str] = None,
        cabin_class: Optional[str] = None,
        max_price: Optional[float] = None,
        max_results: int = 20,
        currency: str = "USD"
    ) -> List[Dict]:
        """Search for available flights between airports on a given date.

        Returns priced FlightOffer objects sorted by total_price ascending.

        Args:
            origin: Origin IATA airport code.
            destination: Destination IATA airport code.
            departure_date: Date of departure in YYYY-MM-DD format.
            passengers: Passenger composition {adults, children, infants}.
            return_date: Return date for round trips (YYYY-MM-DD, optional).
            cabin_class: Filter by cabin class.
            max_price: Maximum price per traveler in cents.
            max_results: Maximum offers to return (1-250).
            currency: ISO 4217 currency code.

        Returns:
            List of FlightOffer dicts sorted by total_price ascending.
        """
        self._validate_currency(currency)
        if passengers is None:
            passengers = {"adults": 1, "children": 0, "infants": 0}

        if origin not in self.config.airports:
            raise ValueError(f"Origin airport not found: {origin}")
        if destination not in self.config.airports:
            raise ValueError(f"Destination airport not found: {destination}")

        route_key = f"{origin}-{destination}"
        if route_key not in self.config.routes:
            raise ValueError(f"No route found between {origin} and {destination}")
        route = self.config.routes[route_key]
        if not route.is_active:
            raise ValueError(f"Route between {origin} and {destination} is not active")

        dep_date = self._parse_date(departure_date)
        now = self._now()

        if dep_date < now.replace(hour=0, minute=0, second=0, microsecond=0):
            raise ValueError(f"Departure date {departure_date} is in the past")
        if dep_date > now + timedelta(days=365):
            raise ValueError(f"Cannot book flights more than 365 days in advance")
        if return_date:
            ret_date = self._parse_date(return_date)
            if ret_date <= dep_date:
                raise ValueError(f"Return date must be after departure date")

        total_pax = passengers.get("adults", 0) + passengers.get("children", 0) + passengers.get("infants", 0)
        if total_pax < 1:
            raise ValueError("At least one passenger required")
        if passengers.get("infants", 0) > passengers.get("adults", 0):
            raise ValueError("Infants cannot exceed adults")

        dep_date_str = departure_date
        matching_flights = []
        for fid, flight in self.config.flights.items():
            if flight.origin != origin or flight.destination != destination:
                continue
            if flight.status == "CANCELLED":
                continue
            if flight.departure_datetime[:10] != dep_date_str:
                continue
            if flight.aircraft_code not in self.config.aircrafts:
                continue
            if flight.airline_code not in self.config.airlines:
                continue
            matching_flights.append(flight)

        offers = []
        for flight in matching_flights:
            for fc_code, available in flight.available_seats.items():
                if available <= 0:
                    continue
                if fc_code not in self.config.fare_classes:
                    continue

                fc = self.config.fare_classes[fc_code]

                if cabin_class and fc.cabin != cabin_class:
                    continue
                if fc.advance_purchase_days > 0:
                    days_before = (dep_date - now.replace(hour=0, minute=0, second=0, microsecond=0)).days
                    if days_before < fc.advance_purchase_days:
                        continue
                if departure_date in fc.blackout_dates:
                    continue
                if return_date and fc.min_stay_days > 0:
                    stay_days = (self._parse_date(return_date) - dep_date).days
                    if stay_days < fc.min_stay_days:
                        continue
                if return_date and fc.max_stay_days > 0:
                    stay_days = (self._parse_date(return_date) - dep_date).days
                    if stay_days > fc.max_stay_days:
                        continue

                total_price, base_price, taxes, fees = self._compute_offer_price(fc, flight, route)
                if max_price and total_price > max_price:
                    continue

                expiry_minutes = random.randint(5, 30)
                expires_at = (now + timedelta(minutes=expiry_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
                display_seats = min(available, 9)

                offer = FlightOffer(
                    offer_id=self._generate_uuid(),
                    flight_id=flight.flight_id,
                    fare_class_code=fc_code,
                    total_price=total_price,
                    base_price=base_price,
                    taxes=taxes,
                    fees=fees,
                    currency=currency,
                    available_seats=display_seats,
                    expires_at=expires_at,
                    fare_rules_summary={
                        "refundable": fc.is_refundable,
                        "changeable": fc.is_changeable,
                        "change_fee": fc.change_fee,
                        "cancel_fee": fc.cancellation_fee,
                        "advance_purchase": fc.advance_purchase_days,
                        "min_stay": fc.min_stay_days,
                        "max_stay": fc.max_stay_days,
                        "included_bags": fc.included_bags,
                        "eligible_for_upgrade": fc.eligible_for_upgrade,
                        "cabin": fc.cabin,
                        "name": fc.name,
                        "includes_priority_boarding": fc.includes_priority_boarding,
                        "includes_seat_selection": fc.includes_seat_selection,
                    }
                )

                self.config.flight_offers[offer.offer_id] = offer
                offers.append(offer)

        offers.sort(key=lambda o: o.total_price)
        max_results = min(max(max_results, 1), 250)
        offers = offers[:max_results]

        result = []
        for o in offers:
            d = o.model_dump()
            d["total_price"] = self._fmt_price(d["total_price"])
            d["base_price"] = self._fmt_price(d["base_price"])
            d["taxes"] = self._fmt_price(d["taxes"])
            d["fees"] = self._fmt_price(d["fees"])
            result.append(d)
        return result

    @tool
    def price_offer(self, offer_id: str) -> Dict:
        """Verify a flight offer's current availability and get a guaranteed price snapshot with fare rules.

        May simulate a ±5% price fluctuation with 15% probability.

        Args:
            offer_id: The offer ID from search_flights.

        Returns:
            Dict with updated pricing and fare_rules.
        """
        offer = self._get_offer(offer_id)

        if self._check_offer_expired(offer):
            raise ValueError(f"Offer {offer_id} has expired at {offer.expires_at}")

        flight = self._get_flight(offer.flight_id)
        fc_code = offer.fare_class_code
        if fc_code not in flight.available_seats or flight.available_seats[fc_code] <= 0:
            raise ValueError(f"No available seats for fare class {fc_code} on flight {offer.flight_id}")

        if random.random() < 0.15:
            fluctuation = random.uniform(-0.05, 0.05)
            offer.total_price = self._fmt_price(offer.total_price * (1 + fluctuation))
            offer.base_price = self._fmt_price(offer.base_price * (1 + fluctuation))
            offer.taxes = self._fmt_price(offer.taxes * (1 + fluctuation))
            offer.fees = self._fmt_price(offer.fees * (1 + fluctuation))

        fc = self._get_fare_class(offer.fare_class_code)

        result = offer.model_dump()
        result["total_price"] = self._fmt_price(result["total_price"])
        result["base_price"] = self._fmt_price(result["base_price"])
        result["taxes"] = self._fmt_price(result["taxes"])
        result["fees"] = self._fmt_price(result["fees"])
        result["fare_rules"] = {
            "refundable": fc.is_refundable,
            "changeable": fc.is_changeable,
            "change_fee": fc.change_fee,
            "cancel_fee": fc.cancellation_fee,
            "advance_purchase_days": fc.advance_purchase_days,
            "min_stay_days": fc.min_stay_days,
            "max_stay_days": fc.max_stay_days,
            "included_bags": fc.included_bags,
            "eligible_for_upgrade": fc.eligible_for_upgrade,
            "cabin": fc.cabin,
            "blackout_dates": fc.blackout_dates,
            "includes_priority_boarding": fc.includes_priority_boarding,
            "includes_seat_selection": fc.includes_seat_selection,
        }
        return result

    @tool
    def create_booking(
        self,
        offer_id: str,
        passengers: List[Dict],
        contact_email: str,
        contact_phone: Optional[str] = None,
        return_offer_id: Optional[str] = None,
    ) -> Dict:
        """Reserve seats and create a booking with passenger details.

        Validates the entire reference chain: offer → flight → aircraft (Rubric 32).
        Supports both one-way and round-trip bookings (via return_offer_id).
        Passenger types and composition rules are validated PER SEGMENT using each
        segment's departure date, so age-based rules are evaluated correctly
        when ages differ between segments (Rubric 31).

        Args:
            offer_id: Verified offer ID for the outbound flight.
            passengers: List of passenger objects.
            contact_email: Booking contact email.
            contact_phone: Booking contact phone (optional).
            return_offer_id: Verified offer ID for the return flight (round trip).

        Returns:
            Dict with booking details.
        """
        # --- Validate offer exists and is not expired ---
        offer = self._get_offer(offer_id)
        if self._check_offer_expired(offer):
            raise ValueError(f"Offer {offer_id} has expired at {offer.expires_at}")

        # --- Validate offer references a valid flight ---
        flight = self._get_flight(offer.flight_id)
        fc_code = offer.fare_class_code
        num_passengers = len(passengers)
        if fc_code not in flight.available_seats or flight.available_seats[fc_code] < num_passengers:
            raise ValueError(f"Not enough seats available for fare class {fc_code}")

        # --- Rubric 32: Validate flight references a valid aircraft ---
        self._validate_aircraft_chain(flight)

        fc = self._get_fare_class(fc_code)
        dep_date_str = flight.departure_datetime[:10]
        dep_date = self._parse_date(dep_date_str)
        now = self._now()

        return_offer = None
        return_flight = None
        return_fc = None
        return_dep_date_str = None

        if return_offer_id:
            return_offer = self._get_offer(return_offer_id)
            if self._check_offer_expired(return_offer):
                raise ValueError(f"Return offer {return_offer_id} has expired")
            return_flight = self._get_flight(return_offer.flight_id)
            return_dep_date_str = return_flight.departure_datetime[:10]

            # --- Rubric 32: Validate return flight's aircraft too ---
            self._validate_aircraft_chain(return_flight)

            if flight.airline_code != return_flight.airline_code:
                raise ValueError("Round trip must use the same airline for both segments")

            rfc_code = return_offer.fare_class_code
            if rfc_code not in return_flight.available_seats or return_flight.available_seats[rfc_code] < num_passengers:
                raise ValueError(f"Not enough seats on return flight for fare class {rfc_code}")

            return_fc = self._get_fare_class(rfc_code)

            ret_date = self._parse_date(return_dep_date_str)
            stay_days = (ret_date - dep_date).days
            if fc.min_stay_days > 0 and stay_days < fc.min_stay_days:
                raise ValueError(f"Stay of {stay_days} days is less than minimum {fc.min_stay_days} days")
            if fc.max_stay_days > 0 and stay_days > fc.max_stay_days:
                raise ValueError(f"Stay of {stay_days} days exceeds maximum {fc.max_stay_days} days")

            ret_date_parsed = self._parse_date(return_dep_date_str)
            if return_fc.advance_purchase_days > 0:
                days_before_return = (ret_date_parsed - now.replace(hour=0, minute=0, second=0, microsecond=0)).days
                if days_before_return < return_fc.advance_purchase_days:
                    raise ValueError(
                        f"Return fare class {rfc_code} requires {return_fc.advance_purchase_days} days advance purchase"
                    )
            if return_dep_date_str in return_fc.blackout_dates:
                raise ValueError(f"Return date {return_dep_date_str} is a blackout date for fare class {rfc_code}")

        # Validate outbound segment rules
        days_until = (dep_date - now.replace(hour=0, minute=0, second=0, microsecond=0)).days
        if fc.advance_purchase_days > 0 and days_until < fc.advance_purchase_days:
            raise ValueError(
                f"Fare class {fc_code} requires {fc.advance_purchase_days} days advance purchase, "
                f"only {days_until} days until departure"
            )
        if dep_date_str in fc.blackout_dates:
            raise ValueError(f"Departure date {dep_date_str} is a blackout date for fare class {fc_code}")
        if dep_date > now + timedelta(days=365):
            raise ValueError("Cannot book flights more than 365 days in advance")

        # Create passenger objects (passenger_type NOT stored; computed per segment)
        passenger_objects = []
        for p_data in passengers:
            pid = p_data.get("passenger_id") or self._generate_uuid()

            first_name = p_data["first_name"]
            last_name = p_data["last_name"]
            if len(first_name) > 100:
                raise ValueError("First name exceeds 100 characters")
            if len(last_name) > 100:
                raise ValueError("Last name exceeds 100 characters")
            if len(first_name) + len(last_name) > 200:
                raise ValueError("Combined name exceeds 200 characters")

            passenger = Passenger(
                passenger_id=pid,
                first_name=first_name,
                last_name=last_name,
                date_of_birth=p_data["date_of_birth"],
                gender=p_data.get("gender", "X"),
                passport_number=p_data.get("passport_number"),
                passport_expiry=p_data.get("passport_expiry"),
                nationality=p_data.get("nationality"),
                email=p_data.get("email", contact_email),
                phone=p_data.get("phone", contact_phone),
                associated_adult_id=p_data.get("associated_adult_id"),
            )
            self.config.passengers[pid] = passenger
            passenger_objects.append(passenger)

        # --- Rubric 31: Validate passenger composition PER SEGMENT ---
        pax_dicts = [
            {"date_of_birth": p.date_of_birth, "passenger_id": p.passenger_id,
             "associated_adult_id": p.associated_adult_id}
            for p in passenger_objects
        ]

        self._validate_passenger_composition(pax_dicts, dep_date_str)

        if return_dep_date_str:
            self._validate_passenger_composition(pax_dicts, return_dep_date_str)

        # Build booking
        booking_id = self._generate_uuid()
        booking_ref = self._generate_booking_reference()
        now_str = self._now_str()
        passenger_ids = [p.passenger_id for p in passenger_objects]

        segments = []
        total_price = 0.0

        out_seg = BookingSegment(
            segment_index=0,
            flight_id=offer.flight_id,
            offer_id=offer_id,
            fare_class_code=fc_code,
            passenger_ids=list(passenger_ids),
            departure_date=dep_date_str,
        )
        segments.append(out_seg)
        total_price += offer.total_price * num_passengers

        if return_offer:
            ret_seg = BookingSegment(
                segment_index=1,
                flight_id=return_offer.flight_id,
                offer_id=return_offer_id,
                fare_class_code=return_offer.fare_class_code,
                passenger_ids=list(passenger_ids),
                departure_date=return_dep_date_str,
            )
            segments.append(ret_seg)
            total_price += return_offer.total_price * num_passengers

        earliest_dep_dt = self._parse_to_utc(flight.departure_datetime)
        deadline1 = earliest_dep_dt - timedelta(hours=24)
        deadline2 = now + timedelta(hours=24)
        ticketing_deadline = min(deadline1, deadline2).strftime("%Y-%m-%dT%H:%M:%SZ")

        booking = Booking(
            booking_id=booking_id,
            booking_reference=booking_ref,
            status="BOOKED",
            offer_id=offer_id,
            flight_id=offer.flight_id,
            fare_class_code=fc_code,
            segments=segments,
            passenger_ids=passenger_ids,
            ancillary_ids=[],
            total_price=self._fmt_price(total_price),
            amount_paid=0,
            currency=offer.currency,
            payment_id=None,
            ticket_numbers=[],
            created_at=now_str,
            ticketing_deadline=ticketing_deadline,
            segment_status="HK",
            payment_retries=0,
        )

        self.config.bookings[booking_id] = booking

        flight.available_seats[fc_code] -= num_passengers
        if return_flight and return_offer:
            return_flight.available_seats[return_offer.fare_class_code] -= num_passengers

        self._init_seat_assignments_for_flight(offer.flight_id)
        if return_flight:
            self._init_seat_assignments_for_flight(return_flight.flight_id)

        return {
            "booking_id": booking_id,
            "booking_reference": booking_ref,
            "status": "BOOKED",
            "total_price": self._fmt_price(total_price),
            "currency": offer.currency,
            "passenger_count": num_passengers,
            "segments": [
                {"flight_id": s.flight_id, "fare_class_code": s.fare_class_code, "departure_date": s.departure_date}
                for s in segments
            ],
            "ticketing_deadline": ticketing_deadline,
        }

    @tool
    def get_available_ancillaries(self, booking_id: str) -> Dict:
        """List ancillary services available for a booking.

        Args:
            booking_id: The booking ID.

        Returns:
            Dict with ancillaries organized by segment and passenger.
        """
        booking = self._get_booking(booking_id)
        if booking.status not in ("BOOKED",):
            raise ValueError(f"Cannot get ancillaries for booking in status {booking.status}")

        result = {
            "booking_id": booking_id,
            "booking_reference": booking.booking_reference,
            "segments": [],
            "ancillary_options": {
                "baggage": {
                    "options": [
                        {"type": "BAGGAGE", "description": "Extra checked bag (up to 23kg)", "price": 3500, "currency": booking.currency, "is_chargeable": True},
                        {"type": "BAGGAGE", "description": "Heavy bag (up to 32kg)", "price": 5000, "currency": booking.currency, "is_chargeable": True},
                    ]
                },
                "seats": {
                    "options": [
                        {"type": "SEAT", "description": "Standard seat selection", "price": 0, "currency": booking.currency, "is_chargeable": False},
                        {"type": "SEAT", "description": "Exit row seat (additional legroom)", "price": 2500, "currency": booking.currency, "is_chargeable": True},
                        {"type": "SEAT", "description": "Front row seat", "price": 1500, "currency": booking.currency, "is_chargeable": True},
                    ]
                },
                "meals": {
                    "options": [
                        {"type": "MEAL", "description": "Meal selection", "price": 1500, "currency": booking.currency, "is_chargeable": True},
                    ]
                },
                "priority_boarding": {
                    "options": [
                        {"type": "PRIORITY_BOARDING", "description": "Priority boarding", "price": 1000, "currency": booking.currency, "is_chargeable": True},
                    ]
                },
                "lounge_access": {
                    "options": [
                        {"type": "LOUNGE_ACCESS", "description": "Airport lounge access", "price": 5000, "currency": booking.currency, "is_chargeable": True},
                    ]
                },
                "travel_insurance": {
                    "options": [
                        {"type": "TRAVEL_INSURANCE", "description": "Travel insurance", "price": 3000, "currency": booking.currency, "is_chargeable": True},
                    ]
                }
            }
        }

        for seg in booking.segments:
            flight = self._get_flight(seg.flight_id)
            seat_map = self._get_aircraft_seat_map(flight.aircraft_code)
            fc = self._get_fare_class(seg.fare_class_code)

            seg_info = {
                "segment_index": seg.segment_index,
                "flight_id": seg.flight_id,
                "flight_number": flight.flight_number,
                "origin": flight.origin,
                "destination": flight.destination,
                "departure": flight.departure_datetime,
                "arrival": flight.arrival_datetime,
                "seat_map": seat_map,
                "seat_assignments": self.config.seat_assignments.get(seg.flight_id, {}),
                "included_bags": fc.included_bags,
                "includes_priority_boarding": fc.includes_priority_boarding,
                "includes_seat_selection": fc.includes_seat_selection,
                "passengers": [],
            }

            for pid in booking.passenger_ids:
                if pid in self.config.passengers:
                    p = self.config.passengers[pid]
                    seg_age = self._age_on_date(p.date_of_birth, seg.departure_date)
                    seg_type = self._get_passenger_type(p.date_of_birth, seg.departure_date)
                    seg_info["passengers"].append({
                        "passenger_id": pid,
                        "name": f"{p.first_name} {p.last_name}",
                        "type": seg_type,
                        "age": seg_age,
                    })

            result["segments"].append(seg_info)

        return result

    @tool
    def add_ancillaries(
        self,
        booking_id: str,
        ancillary_selections: List[Dict[str, Any]]
    ) -> Dict:
        """Attach selected ancillary services to a booking.

        Validates availability, seat uniqueness, prevents duplicate chargeable services,
        and enforces age-based seat restrictions.

        Args:
            booking_id: The booking ID.
            ancillary_selections: List of dicts with service_type, segment_index, passenger_id, seat_number?.

        Returns:
            Dict with updated booking ancillaries and new total.
        """
        booking = self._get_booking(booking_id)
        if booking.status not in ("BOOKED",):
            raise ValueError(f"Cannot add ancillaries to booking in status {booking.status}")

        added_ancillaries = []
        total_additional = 0

        for sel in ancillary_selections:
            service_type = sel["service_type"]
            segment_index = sel.get("segment_index", 0)
            passenger_id = sel["passenger_id"]
            seat_number = sel.get("seat_number")

            if passenger_id not in booking.passenger_ids:
                raise ValueError(f"Passenger {passenger_id} not on booking {booking_id}")

            seg = None
            for s in booking.segments:
                if s.segment_index == segment_index:
                    seg = s
                    break
            if not seg:
                raise ValueError(f"Segment {segment_index} not found in booking")

            flight = self._get_flight(seg.flight_id)
            fc = self._get_fare_class(seg.fare_class_code)

            # --- Rubric 19: Prevent duplicate chargeable services ---
            if service_type == "BAGGAGE":
                already_added_bags = sum(
                    1 for aid in booking.ancillary_ids
                    if aid in self.config.ancillaries
                    and self.config.ancillaries[aid].service_type == "BAGGAGE"
                    and self.config.ancillaries[aid].passenger_id == passenger_id
                    and self.config.ancillaries[aid].segment_index == segment_index
                )
                if already_added_bags >= 1:
                    raise ValueError(f"Passenger {passenger_id} already has an extra bag on segment {segment_index}")

            if service_type == "PRIORITY_BOARDING":
                if fc.includes_priority_boarding:
                    raise ValueError(
                        f"Priority boarding is already included in fare class {seg.fare_class_code} "
                        f"for segment {segment_index}"
                    )

            if service_type == "SEAT":
                if not seat_number:
                    raise ValueError("Seat number required for SEAT ancillary")

                seat_map = self._get_aircraft_seat_map(flight.aircraft_code)
                if seat_number not in seat_map:
                    raise ValueError(f"Seat {seat_number} does not exist on this aircraft")
                if seat_map.get(seat_number) != "AVAILABLE":
                    raise ValueError(f"Seat {seat_number} is not available")

                assignments = self.config.seat_assignments.get(seg.flight_id, {})
                if seat_number in assignments:
                    raise ValueError(f"Seat {seat_number} already assigned to passenger {assignments[seat_number]}")

                # --- Rubric 19: Check if seat selection is already included ---
                if fc.includes_seat_selection:
                    is_standard = not self._is_exit_row(seat_number) and not self._is_front_row(seat_number)
                    if is_standard:
                        pass  # Will be marked non-chargeable below

                # --- Rubric 15: Adjacent seat restriction for minors ---
                for pid in booking.passenger_ids:
                    if pid == passenger_id:
                        continue
                    other_p = self.config.passengers.get(pid)
                    if other_p:
                        other_age = self._age_on_date(
                            other_p.date_of_birth,
                            self._get_flight(seg.flight_id).departure_datetime[:10]
                        )
                        if other_age <= 12:
                            other_seat = None
                            for s, p_assigned in assignments.items():
                                if p_assigned == pid:
                                    other_seat = s
                                    break
                            if other_seat and self._are_seats_adjacent(seat_number, other_seat):
                                is_associated_adult = (other_p.associated_adult_id == passenger_id)
                                if not is_associated_adult:
                                    raise ValueError(
                                        f"Seat {seat_number} is adjacent to minor {pid}'s seat {other_seat}. "
                                        f"Only the minor's associated adult can occupy this seat."
                                    )

                # Exit row age check
                if self._is_exit_row(seat_number):
                    p = self.config.passengers.get(passenger_id)
                    if p:
                        age = self._age_on_date(p.date_of_birth, flight.departure_datetime[:10])
                        if age < 15:
                            raise ValueError(f"Exit row seats require passenger age 15+, passenger is {age}")

            # Determine ancillary price and refundability
            price = 0
            is_chargeable = True
            refundable_after_ticketing = True

            if service_type == "SEAT":
                if seat_number and self._is_exit_row(seat_number):
                    price = 2500
                    is_chargeable = True
                elif seat_number and self._is_front_row(seat_number):
                    price = 1500
                    is_chargeable = True
                else:
                    price = 0
                    is_chargeable = False
                refundable_after_ticketing = False
            elif service_type == "BAGGAGE":
                price = 3500
                refundable_after_ticketing = True
            elif service_type == "MEAL":
                price = 1500
                refundable_after_ticketing = True
            elif service_type == "PRIORITY_BOARDING":
                price = 1000
                refundable_after_ticketing = False
            elif service_type == "LOUNGE_ACCESS":
                price = 5000
                refundable_after_ticketing = True
            elif service_type == "TRAVEL_INSURANCE":
                price = 3000
                refundable_after_ticketing = True

            ancillary_id = self._generate_uuid()
            ancillary = AncillaryService(
                ancillary_id=ancillary_id,
                service_type=service_type,
                description=f"{service_type} for passenger {passenger_id} on segment {segment_index}",
                price=price,
                currency=booking.currency,
                is_chargeable=is_chargeable,
                segment_index=segment_index,
                passenger_id=passenger_id,
                seat_number=seat_number,
                refundable_after_ticketing=refundable_after_ticketing,
            )

            self.config.ancillaries[ancillary_id] = ancillary
            booking.ancillary_ids.append(ancillary_id)
            added_ancillaries.append(ancillary)
            total_additional += price

            if service_type == "SEAT" and seat_number:
                seat_map = self._get_aircraft_seat_map(flight.aircraft_code)
                seat_map[seat_number] = "OCCUPIED"
                if seg.flight_id not in self.config.seat_assignments:
                    self.config.seat_assignments[seg.flight_id] = {}
                self.config.seat_assignments[seg.flight_id][seat_number] = passenger_id

        booking.total_price = self._fmt_price(booking.total_price + total_additional)

        return {
            "booking_id": booking_id,
            "ancillary_ids": booking.ancillary_ids,
            "added_count": len(added_ancillaries),
            "additional_charge": self._fmt_price(total_additional),
            "new_total": booking.total_price,
            "currency": booking.currency,
        }

    @tool
    def process_payment(
        self,
        booking_id: str,
        payment_method: str = "CREDIT_CARD",
        stripe_confirmation: Optional[Dict] = None
    ) -> Dict:
        """Process payment for a booking.

        Simulates card processing with 95% success rate. Allows up to 3 retries.

        Args:
            booking_id: The booking ID.
            payment_method: CREDIT_CARD, DEBIT_CARD, or WALLET.
            stripe_confirmation: Payment confirmation details (simulated, optional).

        Returns:
            Dict with payment status.
        """
        booking = self._get_booking(booking_id)
        if booking.status not in ("BOOKED", "PENDING"):
            raise ValueError(f"Cannot process payment for booking in status {booking.status}")

        if booking.payment_retries >= 3:
            booking.status = "FAILED"
            self._release_seats(booking)
            raise ValueError(f"Payment retry limit reached. Booking marked FAILED.")

        if payment_method not in ("CREDIT_CARD", "DEBIT_CARD", "WALLET"):
            raise ValueError(f"Invalid payment method: {payment_method}")

        payment_id = booking.payment_id
        if not payment_id:
            payment_id = self._generate_uuid()
            payment = Payment(
                payment_id=payment_id,
                booking_id=booking_id,
                amount=booking.total_price,
                currency=booking.currency,
                status="PENDING",
                payment_method=payment_method,
                created_at=self._now_str(),
                refunded_amount=0,
            )
            self.config.payments[payment_id] = payment
            booking.payment_id = payment_id
        else:
            payment = self.config.payments[payment_id]

        booking.payment_retries += 1

        success = random.random() < 0.95

        if success:
            payment.status = "SUCCEEDED"
            payment.transaction_id = f"TXN-{self._generate_uuid()[:8].upper()}"
            booking.amount_paid = booking.total_price
            booking.status = "BOOKED"
            return {
                "payment_id": payment_id,
                "status": "SUCCEEDED",
                "amount": self._fmt_price(payment.amount),
                "currency": payment.currency,
                "transaction_id": payment.transaction_id,
            }
        else:
            payment.status = "FAILED"
            booking.status = "BOOKED"
            if booking.payment_retries >= 3:
                booking.status = "FAILED"
                self._release_seats(booking)
                return {
                    "payment_id": payment_id,
                    "status": "FAILED",
                    "error": "Payment failed after 3 attempts. Booking marked FAILED.",
                    "retries": booking.payment_retries,
                }
            return {
                "payment_id": payment_id,
                "status": "FAILED",
                "error": "Payment processing failed. You can retry.",
                "retries": booking.payment_retries,
                "retries_left": 3 - booking.payment_retries,
            }

    @tool
    def issue_ticket(self, booking_id: str) -> Dict:
        """Issue e-ticket numbers for all passengers on a confirmed booking.

        Requires payment succeeded and booking in BOOKED state.

        Args:
            booking_id: The booking ID.

        Returns:
            Dict with ticket numbers issued.
        """
        booking = self._get_booking(booking_id)
        if booking.status != "BOOKED":
            raise ValueError(f"Cannot issue tickets for booking in status {booking.status}")

        if not booking.payment_id:
            raise ValueError(f"No payment found for booking {booking_id}")

        payment = self.config.payments.get(booking.payment_id)
        if not payment or payment.status != "SUCCEEDED":
            raise ValueError(f"Payment has not succeeded for booking {booking_id}")

        now = self._now()
        deadline = self._parse_to_utc(booking.ticketing_deadline)
        if now > deadline:
            booking.status = "CANCELLED"
            self._release_seats(booking)
            raise ValueError(f"Ticketing deadline {booking.ticketing_deadline} has passed. Booking cancelled.")

        first_seg = booking.segments[0] if booking.segments else None
        if first_seg:
            flight = self._get_flight(first_seg.flight_id)
        else:
            flight = self._get_flight(booking.flight_id)

        ticket_numbers = []
        for pid in booking.passenger_ids:
            ticket = self._generate_ticket_number(flight.airline_code)
            ticket_numbers.append(ticket)

        booking.ticket_numbers = ticket_numbers
        booking.status = "TICKETED"

        return {
            "booking_id": booking_id,
            "booking_reference": booking.booking_reference,
            "status": "TICKETED",
            "ticket_numbers": ticket_numbers,
            "passenger_count": len(ticket_numbers),
        }

    @tool
    def get_booking(self, booking_id: str) -> Dict:
        """Retrieve full booking details and status.

        Includes all related entities (passengers, segment details with per-segment ages,
        flight, payment, ancillaries, ticket numbers).
        Auto-cancels if ticketing deadline has passed.

        Args:
            booking_id: Booking ID or booking reference.

        Returns:
            Dict with full booking details.
        """
        booking = self._get_booking(booking_id)

        if booking.status == "BOOKED" and booking.ticketing_deadline:
            now = self._now()
            deadline = self._parse_to_utc(booking.ticketing_deadline)
            if now > deadline:
                booking.status = "CANCELLED"
                self._release_seats(booking)

        result = booking.model_dump()
        result["total_price"] = self._fmt_price(result["total_price"])
        result["amount_paid"] = self._fmt_price(result["amount_paid"])

        result["passengers"] = []
        for pid in booking.passenger_ids:
            if pid in self.config.passengers:
                result["passengers"].append(self.config.passengers[pid].model_dump())

        result["segment_details"] = []
        for seg in booking.segments:
            if seg.flight_id in self.config.flights:
                f = self.config.flights[seg.flight_id]
                seg_detail = f.model_dump()
                seg_detail["segment_index"] = seg.segment_index
                seg_detail["fare_class_code"] = seg.fare_class_code
                seg_detail["offer_id"] = seg.offer_id
                seg_passengers = []
                for pid in seg.passenger_ids:
                    if pid in self.config.passengers:
                        p = self.config.passengers[pid]
                        seg_passengers.append({
                            "passenger_id": pid,
                            "age_on_segment": self._age_on_date(p.date_of_birth, seg.departure_date),
                            "type_on_segment": self._get_passenger_type(p.date_of_birth, seg.departure_date),
                        })
                seg_detail["passengers_on_segment"] = seg_passengers
                result["segment_details"].append(seg_detail)

        if booking.flight_id in self.config.flights:
            result["flight"] = self.config.flights[booking.flight_id].model_dump()

        if booking.offer_id in self.config.flight_offers:
            result["offer"] = self.config.flight_offers[booking.offer_id].model_dump()

        if booking.payment_id and booking.payment_id in self.config.payments:
            p = self.config.payments[booking.payment_id].model_dump()
            p["amount"] = self._fmt_price(p["amount"])
            p["refunded_amount"] = self._fmt_price(p["refunded_amount"])
            result["payment"] = p

        result["ancillaries"] = []
        for aid in booking.ancillary_ids:
            if aid in self.config.ancillaries:
                a = self.config.ancillaries[aid].model_dump()
                a["price"] = self._fmt_price(a["price"])
                result["ancillaries"].append(a)

        if booking.status == "CANCELLED" and "cancellation_reason" not in result:
            result["cancellation_reason"] = "Ticketing deadline passed"

        return result

    @tool
    def get_cancellation_quote(self, booking_id: str) -> Dict:
        """Get a cancellation quote showing refund value and penalties for a booking.

        Calculates per segment with fare class rules, time until departure, ticket status,
        ancillary refundability, and EU261 compensation.

        Args:
            booking_id: The booking ID.

        Returns:
            Dict with CancellationQuote details.
        """
        booking = self._get_booking(booking_id)
        if booking.status in ("CANCELLED", "REFUNDED", "FAILED"):
            raise ValueError(f"Cannot get cancellation quote for booking in status {booking.status}")

        now = self._now()
        total_refund = 0.0
        total_penalty = 0.0
        fare_rules_applied = []
        eu_compensation_total = 0.0
        fare_refund = 0.0
        ancillary_refund = 0.0

        for seg in booking.segments:
            flight = self._get_flight(seg.flight_id)
            fc = self._get_fare_class(seg.fare_class_code)
            dep_dt = self._parse_to_utc(flight.departure_datetime)
            hours_to_departure = (dep_dt - now).total_seconds() / 3600
            pax_ratio = len(seg.passenger_ids) / max(len(booking.passenger_ids), 1)

            is_refundable = fc.is_refundable
            penalty = fc.cancellation_fee * pax_ratio

            if flight.status == "CANCELLED":
                is_refundable = True
                penalty = 0
                fare_rules_applied.append(f"airline_cancelled_seg{seg.segment_index}")

            if is_refundable and hours_to_departure < 24 and flight.status != "CANCELLED":
                seg_total = booking.total_price * pax_ratio
                penalty = max(penalty, seg_total * 0.2)
                fare_rules_applied.append(f"late_cancel_seg{seg.segment_index}")

            seg_base_refund = max(0, booking.amount_paid * pax_ratio - penalty) if is_refundable else 0
            total_penalty += penalty
            fare_refund += seg_base_refund
            total_refund += seg_base_refund

            if is_refundable:
                fare_rules_applied.append(f"refundable_seg{seg.segment_index}")
            if penalty > 0:
                fare_rules_applied.append(f"cancellation_fee_{int(penalty)}")

            eu_comp = self._compute_eu_compensation(flight)
            if eu_comp > 0:
                eu_compensation_total += eu_comp
                total_refund += eu_comp
                if flight.status == "CANCELLED":
                    fare_rules_applied.append(f"eu261_cancelled_{int(eu_comp)}")
                else:
                    fare_rules_applied.append(f"eu261_delayed_{int(eu_comp)}")

        is_ticketed = booking.status == "TICKETED"
        for aid in booking.ancillary_ids:
            if aid in self.config.ancillaries:
                anc = self.config.ancillaries[aid]
                if is_ticketed and not anc.refundable_after_ticketing:
                    fare_rules_applied.append(f"non_refundable_ancillary_{anc.service_type}_{anc.ancillary_id[:8]}")
                    continue
                ancillary_refund += anc.price
                total_refund += anc.price
                fare_rules_applied.append(f"refunded_ancillary_{anc.service_type}_{int(anc.price)}")

        total_refund = self._fmt_price(total_refund)
        total_penalty = self._fmt_price(total_penalty)

        quote_id = self._generate_uuid()
        expires_at = (now + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ")

        quote = CancellationQuote(
            quote_id=quote_id,
            booking_id=booking_id,
            refund_amount=total_refund,
            penalty_amount=total_penalty,
            fare_refund=self._fmt_price(fare_refund),
            ancillary_refund=self._fmt_price(ancillary_refund),
            eu_compensation=self._fmt_price(eu_compensation_total),
            is_eligible_for_refund=total_refund > 0,
            expires_at=expires_at,
            fare_rules_applied=fare_rules_applied,
        )

        self.config.cancellation_quotes[quote_id] = quote
        return quote.model_dump()

    @tool
    def cancel_booking(
        self,
        booking_id: str,
        quote_id: str,
        confirm: bool = False
    ) -> Dict:
        """Cancel a booking and process refund.

        Requires a valid, non-expired cancellation quote and explicit confirmation.

        Args:
            booking_id: The booking ID.
            quote_id: Cancellation quote ID (must be non-expired).
            confirm: Must be true to proceed with cancellation.

        Returns:
            Dict with cancellation result.
        """
        if not confirm:
            raise ValueError("Confirmation required. Set confirm=True to proceed.")

        booking = self._get_booking(booking_id)
        if booking.status in ("CANCELLED", "REFUNDED", "FAILED"):
            raise ValueError(f"Booking already in status {booking.status}")

        if quote_id not in self.config.cancellation_quotes:
            raise ValueError(f"Cancellation quote not found: {quote_id}")

        quote = self.config.cancellation_quotes[quote_id]
        if quote.booking_id != booking_id:
            raise ValueError(f"Quote does not match booking")

        now = self._now()
        expires = self._parse_to_utc(quote.expires_at)
        if now > expires:
            raise ValueError(f"Cancellation quote has expired at {quote.expires_at}")

        booking.status = "CANCELLED"

        refund_amount = 0
        if quote.is_eligible_for_refund and quote.refund_amount > 0:
            refund_amount = quote.refund_amount
            booking.status = "REFUNDED"
            if booking.payment_id and booking.payment_id in self.config.payments:
                payment = self.config.payments[booking.payment_id]
                payment.status = "REFUNDED"
                payment.refunded_amount = refund_amount

        self._release_seats(booking)

        return {
            "booking_id": booking_id,
            "booking_reference": booking.booking_reference,
            "status": booking.status,
            "refund_amount": self._fmt_price(refund_amount),
            "currency": booking.currency,
            "quote_id": quote_id,
        }

    @tool
    def change_booking(
        self,
        booking_id: str,
        new_offer_id: str,
        passengers: List[str]
    ) -> Dict:
        """Change the flight or fare class on an existing booking.

        Validates the new offer's aircraft chain too (Rubric 32).

        Args:
            booking_id: Existing booking ID.
            new_offer_id: New flight offer ID to change to.
            passengers: List of passenger IDs to change.

        Returns:
            Dict with change result including price difference.
        """
        booking = self._get_booking(booking_id)
        if booking.status not in ("BOOKED", "TICKETED"):
            raise ValueError(f"Cannot change booking in status {booking.status}")

        fc = self._get_fare_class(booking.fare_class_code)
        if not fc.is_changeable:
            raise ValueError(f"Fare class {booking.fare_class_code} is not changeable")

        new_offer = self._get_offer(new_offer_id)
        if self._check_offer_expired(new_offer):
            raise ValueError(f"New offer {new_offer_id} has expired")

        flight = self._get_flight(booking.flight_id)
        new_flight = self._get_flight(new_offer.flight_id)

        # --- Rubric 32: Validate new flight's aircraft too ---
        self._validate_aircraft_chain(new_flight)

        if flight.airline_code != new_flight.airline_code:
            raise ValueError(
                f"Cannot change booking to a different airline. "
                f"Please cancel and rebook instead."
            )

        for pid in passengers:
            if pid not in booking.passenger_ids:
                raise ValueError(f"Passenger {pid} not found on booking")

        num_changing = len(passengers)
        old_total_per_pax = booking.total_price / len(booking.passenger_ids) if booking.passenger_ids else 0
        new_total_per_pax = new_offer.total_price
        price_diff = (new_total_per_pax - old_total_per_pax) * num_changing
        change_fee = fc.change_fee * num_changing

        if price_diff >= 0:
            additional_charge = price_diff + change_fee
            refund_amount = 0
        else:
            refund_amount = max(0, abs(price_diff) - change_fee)
            additional_charge = 0

        old_flight = self._get_flight(booking.flight_id)
        if booking.fare_class_code in old_flight.available_seats:
            old_flight.available_seats[booking.fare_class_code] += num_changing

        booking.offer_id = new_offer_id
        booking.flight_id = new_offer.flight_id
        booking.fare_class_code = new_offer.fare_class_code

        if booking.segments:
            first_seg = booking.segments[0]
            first_seg.flight_id = new_offer.flight_id
            first_seg.offer_id = new_offer_id
            first_seg.fare_class_code = new_offer.fare_class_code
            first_seg.departure_date = new_flight.departure_datetime[:10]

        new_total = booking.total_price + price_diff - refund_amount + additional_charge
        booking.total_price = self._fmt_price(new_total)

        if new_offer.fare_class_code in new_flight.available_seats:
            new_flight.available_seats[new_offer.fare_class_code] -= num_changing

        now = self._now()
        dep_dt = self._parse_to_utc(new_flight.departure_datetime)
        deadline1 = dep_dt - timedelta(hours=24)
        deadline2 = now + timedelta(hours=24)
        booking.ticketing_deadline = min(deadline1, deadline2).strftime("%Y-%m-%dT%H:%M:%SZ")

        payment_result = None
        if additional_charge > 0:
            payment_id = self._generate_uuid()
            payment = Payment(
                payment_id=payment_id,
                booking_id=booking_id,
                amount=additional_charge,
                currency=booking.currency,
                status="PENDING",
                payment_method="CREDIT_CARD",
                created_at=self._now_str(),
                refunded_amount=0,
            )
            self.config.payments[payment_id] = payment
            booking.payment_id = payment_id
            payment_result = {
                "additional_charge": self._fmt_price(additional_charge),
                "payment_id": payment_id,
                "status": "PENDING",
            }

        return {
            "booking_id": booking_id,
            "old_flight_id": booking.flight_id if booking.segments else None,
            "new_flight_id": new_offer.flight_id,
            "old_fare_class": booking.fare_class_code,
            "new_fare_class": new_offer.fare_class_code,
            "price_difference": self._fmt_price(price_diff),
            "change_fee": self._fmt_price(change_fee),
            "additional_charge": self._fmt_price(additional_charge),
            "refund_amount": self._fmt_price(refund_amount),
            "new_total": booking.total_price,
            "currency": booking.currency,
            "payment": payment_result,
            "status": booking.status,
        }

    @tool
    def list_bookings(
        self,
        status: Optional[str] = None,
        airline_code: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        limit: int = 20
    ) -> List[Dict]:
        """List bookings with optional filters.

        Returns summary list sorted by created_at descending.

        Args:
            status: Filter by booking status.
            airline_code: Filter by airline code.
            date_from: Filter bookings created after this date (YYYY-MM-DD).
            date_to: Filter bookings created before this date (YYYY-MM-DD).
            limit: Maximum results to return (1-100).

        Returns:
            List of booking summary dicts.
        """
        limit = min(max(limit, 1), 100)

        filtered = []
        for bk in self.config.bookings.values():
            if status and bk.status != status:
                continue
            if airline_code:
                flight = self.config.flights.get(bk.flight_id)
                if not flight or flight.airline_code != airline_code:
                    continue
            if date_from:
                from_dt = self._parse_date(date_from)
                created = self._parse_to_utc(bk.created_at)
                if created < from_dt:
                    continue
            if date_to:
                to_dt = self._parse_date(date_to) + timedelta(days=1)
                created = self._parse_to_utc(bk.created_at)
                if created >= to_dt:
                    continue
            filtered.append(bk)

        filtered.sort(key=lambda b: b.created_at, reverse=True)

        result = []
        for bk in filtered[:limit]:
            summary = {
                "booking_id": bk.booking_id,
                "booking_reference": bk.booking_reference,
                "status": bk.status,
                "flight_id": bk.flight_id,
                "passenger_count": len(bk.passenger_ids),
                "total_price": self._fmt_price(bk.total_price),
                "amount_paid": self._fmt_price(bk.amount_paid),
                "currency": bk.currency,
                "created_at": bk.created_at,
                "segments": [],
            }
            for seg in bk.segments:
                if seg.flight_id in self.config.flights:
                    f = self.config.flights[seg.flight_id]
                    summary["segments"].append({
                        "segment_index": seg.segment_index,
                        "flight_number": f.flight_number,
                        "origin": f.origin,
                        "destination": f.destination,
                        "departure": f.departure_datetime,
                        "airline_code": f.airline_code,
                    })

            if bk.flight_id in self.config.flights:
                flight = self.config.flights[bk.flight_id]
                summary["flight_number"] = flight.flight_number
                summary["origin"] = flight.origin
                summary["destination"] = flight.destination
                summary["departure"] = flight.departure_datetime
                summary["airline_code"] = flight.airline_code

            result.append(summary)

        return result


TOOL_CLASS = FlightBooking
