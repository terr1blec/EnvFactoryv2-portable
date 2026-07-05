"""
RailConnect - A GDS-inspired multi-operator rail booking platform.
"""
import re
import copy
import uuid
import math
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any

from pydantic import BaseModel, Field, field_validator, model_validator
from src.utils.decorator import tool


# =============================================================================
# DATABASE SCHEMA
# =============================================================================

class Station(BaseModel):
    """A railway station."""
    code: str = Field(default="", description="Unique station code (e.g., FRPLY, NYP)")
    name: str = Field(default="", description="Full station name")
    city_code: str = Field(default="", description="City-level code")
    country_code: str = Field(default="", description="ISO 3166-1 alpha-2 country code")
    timezone: str = Field(default="UTC", description="IANA timezone")
    active: bool = Field(default=True, description="Whether station is operational")


class Operator(BaseModel):
    """A train operating company."""
    code: str = Field(default="", description="IATA-style operator code (e.g., 2V, 2C)")
    name: str = Field(default="", description="Operator name")
    country_code: str = Field(default="", description="Home country")
    active: bool = Field(default=True, description="Whether operator is active")
    allowed_delivery_methods: List[str] = Field(
        default=["ETICKET", "MOBILE_TICKET", "STATION_COLLECTION"],
        description="Delivery methods supported by this operator"
    )


class Train(BaseModel):
    """A specific train service."""
    train_number: str = Field(default="", description="Operator's train number")
    operator_code: str = Field(default="", description="FK to Operator")
    train_type: str = Field(default="REGIONAL", description="Enum: HIGH_SPEED, REGIONAL, INTERCITY, NIGHT, SLEEPER")
    name: str = Field(default="", description="Service brand name")
    amenities: List[str] = Field(default=[], description="List of amenities")


class Segment(BaseModel):
    """A single train segment between two stations."""
    id: str = Field(default="", description="Unique segment ID")
    train_id: str = Field(default="", description="FK to Train")
    origin_station_code: str = Field(default="", description="Departure station")
    destination_station_code: str = Field(default="", description="Arrival station")
    departure_date_time: str = Field(default="", description="ISO 8601 departure (station local time)")
    arrival_date_time: str = Field(default="", description="ISO 8601 arrival")
    duration_minutes: int = Field(default=0, ge=0, description="Duration in minutes")
    reservation_required: bool = Field(default=False, description="Whether seat reservation is mandatory")
    reservation_fee: float = Field(default=0.0, ge=0, description="Fee for optional reservation")


class Journey(BaseModel):
    """A complete journey possibly comprising multiple segments."""
    id: str = Field(default="", description="Unique journey ID")
    origin_station_code: str = Field(default="", description="Overall origin")
    destination_station_code: str = Field(default="", description="Overall destination")
    segment_ids: List[str] = Field(default=[], description="Ordered list of segment IDs")
    number_of_changes: int = Field(default=0, ge=0, description="Number of train changes")
    total_duration_minutes: int = Field(default=0, ge=0, description="Total journey duration")
    active: bool = Field(default=True, description="Whether journey is active/bookable")


class FareClass(BaseModel):
    """A fare class / fare product."""
    code: str = Field(default="", description="Fare class code (e.g., VALUE, SPARPREIS)")
    name: str = Field(default="", description="Display name")
    operator_code: str = Field(default="", description="FK to Operator")
    service_class: str = Field(default="STANDARD", description="Enum: STANDARD, FIRST, BUSINESS, PREMIUM, SLEEPER")
    change_allowed: bool = Field(default=False, description="Whether changes are permitted")
    change_fee_type: str = Field(default="NONE", description="Enum: NONE, FIXED_FEE, PERCENTAGE_FEE, NOT_ALLOWED")
    change_fee_value: float = Field(default=0.0, ge=0, description="Fee amount or percentage")
    refund_allowed: bool = Field(default=False, description="Whether refunds are permitted")
    refund_type: str = Field(default="NOT_ALLOWED", description="Enum: FULL, PERCENTAGE, VOUCHER, NOT_ALLOWED")
    refund_value: float = Field(default=0.0, ge=0, description="Percentage refunded")
    refund_fee: float = Field(default=0.0, ge=0, description="Fixed fee deducted from refund")
    seat_selection_included: bool = Field(default=False, description="Free seat selection included")
    seat_selection_fee: float = Field(default=0.0, ge=0, description="Fee to select a seat")
    time_restricted: bool = Field(default=False, description="Time-of-day restrictions apply")
    time_restriction_description: str = Field(default="", description="Description of time restrictions")


class Offer(BaseModel):
    """A priced offer for a journey."""
    id: str = Field(default="", description="Unique offer ID")
    journey_id: str = Field(default="", description="FK to Journey")
    fare_class_code: str = Field(default="", description="FK to FareClass")
    operator_code: str = Field(default="", description="FK to Operator")
    passenger_type: str = Field(default="ADULT", description="Enum: ADULT, CHILD, INFANT, SENIOR, YOUTH")
    passenger_count: int = Field(default=1, ge=1, le=9, description="Number of passengers")
    base_price: float = Field(default=0.0, ge=0, description="Base fare per passenger")
    discount_amount: float = Field(default=0.0, ge=0, description="Railcard/promotion discount per passenger")
    total_price: float = Field(default=0.0, ge=0, description="Total price for all passengers")
    currency: str = Field(default="EUR", description="ISO 4217 currency code")
    availability_count: int = Field(default=0, ge=0, description="Remaining tickets")
    status: str = Field(default="AVAILABLE", description="Enum: AVAILABLE, LIMITED, SOLD_OUT")
    created_at: str = Field(default="", description="Creation timestamp")
    expires_at: str = Field(default="", description="Expiry timestamp (30 min from creation)")
    ticketing_deadline: str = Field(default="", description="Deadline to issue tickets")


class SeatMap(BaseModel):
    """Seat map for a segment, organized by car."""
    id: str = Field(default="", description="Unique seat map ID")
    segment_id: str = Field(default="", description="FK to Segment")
    cars: List[dict] = Field(default=[], description="Array of car objects with compartments and places")


class Railcard(BaseModel):
    """A railcard offering discounts."""
    code: str = Field(default="", description="Unique railcard code")
    name: str = Field(default="", description="Display name")
    provider_operator_code: str = Field(default="", description="Issuing operator")
    discount_percentage: float = Field(default=0.0, ge=0, le=100, description="Discount percentage")
    applicable_area: str = Field(default="DOMESTIC", description="Enum: DOMESTIC, INTERNATIONAL, BOTH")
    eligible_ages_min: int = Field(default=0, ge=0, description="Minimum age for holder")
    eligible_ages_max: int = Field(default=150, ge=0, description="Maximum age for holder")
    min_fare: float = Field(default=0.0, ge=0, description="Minimum fare after discount")
    peak_time_restricted: bool = Field(default=False, description="Restricted during peak times")
    companion_required: bool = Field(default=False, description="Companion must travel")
    active: bool = Field(default=True, description="Whether card is currently valid")


class Traveler(BaseModel):
    """A traveler/passenger."""
    id: str = Field(default="", description="Unique traveler ID")
    first_name: str = Field(default="", description="Given name")
    last_name: str = Field(default="", description="Family name")
    date_of_birth: str = Field(default="", description="ISO 8601 date")
    age_category: str = Field(default="ADULT", description="Derived: INFANT, CHILD, ADULT, SENIOR")
    email: str = Field(default="", description="Contact email")
    railcard_code: str = Field(default="", description="FK to Railcard")
    railcard_number: str = Field(default="", description="Card ID")
    loyalty_program_code: str = Field(default="", description="Loyalty program code")
    loyalty_number: str = Field(default="", description="Loyalty account number")


class Booking(BaseModel):
    """A rail booking/reservation."""
    id: str = Field(default="", description="Unique booking ID")
    status: str = Field(default="PENDING", description="Enum: PENDING, CONFIRMED, AMENDED, CANCELLED, EXPIRED")
    offer_id: str = Field(default="", description="FK to Offer")
    journey_id: str = Field(default="", description="FK to Journey")
    travelers: List[Traveler] = Field(default=[], description="Array of Traveler objects")
    selected_seats: List[dict] = Field(default=[], description="Array of seat selections per segment per traveler")
    selected_ancillaries: List[dict] = Field(default=[], description="Additional services (bicycle, pet, etc.)")
    total_price: float = Field(default=0.0, ge=0, description="Confirmed total price")
    currency: str = Field(default="EUR", description="ISO 4217 currency")
    payment_status: str = Field(default="UNPAID", description="Enum: UNPAID, PAID, REFUNDED, PARTIALLY_REFUNDED")
    ticket_delivery_method: str = Field(default="MOBILE_TICKET", description="Enum: ETICKET, MOBILE_TICKET, STATION_COLLECTION")
    created_at: str = Field(default="", description="Creation timestamp")
    confirmed_at: str = Field(default="", description="Confirmation timestamp")


class Ticket(BaseModel):
    """An issued ticket."""
    id: str = Field(default="", description="Unique ticket ID")
    booking_id: str = Field(default="", description="FK to Booking")
    ticket_number: str = Field(default="", description="Operator ticket number")
    status: str = Field(default="ISSUED", description="Enum: ISSUED, VOIDED, EXCHANGED, REFUNDED")
    traveler_id: str = Field(default="", description="FK to Traveler")
    segment_ids: List[str] = Field(default=[], description="Segments this ticket covers")
    fare_class_code: str = Field(default="", description="Fare class applied")
    car_number: str = Field(default="", description="Assigned car")
    place_number: str = Field(default="", description="Assigned seat/berth")
    ticket_url: str = Field(default="", description="URL to eTicket or QR code")
    issued_at: str = Field(default="", description="Issuance timestamp")


class RailConnectConfig(BaseModel):
    """Top-level scenario model holding the full rail booking platform state."""
    current_time: str = Field(default="2025-06-15T08:00:00Z", description="Current time as an ISO-8601 string")
    stations: Dict[str, Station] = Field(default={}, description="Stations keyed by code")
    operators: Dict[str, Operator] = Field(default={}, description="Operators keyed by code")
    trains: Dict[str, Train] = Field(default={}, description="Trains keyed by train_number+operator_code (train_id)")
    segments: Dict[str, Segment] = Field(default={}, description="Segments keyed by segment ID")
    journeys: Dict[str, Journey] = Field(default={}, description="Journeys keyed by journey ID")
    fare_classes: Dict[str, FareClass] = Field(default={}, description="Fare classes keyed by code")
    offers: Dict[str, Offer] = Field(default={}, description="Offers keyed by offer ID")
    seat_maps: Dict[str, SeatMap] = Field(default={}, description="Seat maps keyed by segment ID")
    railcards: Dict[str, Railcard] = Field(default={}, description="Railcards keyed by code")
    travelers: Dict[str, Traveler] = Field(default={}, description="Travelers keyed by traveler ID")
    bookings: Dict[str, Booking] = Field(default={}, description="Bookings keyed by booking ID")
    tickets: Dict[str, Ticket] = Field(default={}, description="Tickets keyed by ticket ID")
    peak_time_map: Dict[str, dict] = Field(default={
        "default_morning": {"start": "07:00", "end": "09:30"},
        "default_evening": {"start": "16:00", "end": "19:00"},
    }, description="Peak time windows by route (overridable)")
    min_connection_same_station: int = Field(default=15, ge=0, description="Min connection minutes same station")
    min_connection_same_city: int = Field(default=30, ge=0, description="Min connection minutes same city different station")
    min_connection_cross_city: int = Field(default=60, ge=0, description="Min connection minutes cross-city")


DATABASE_SCHEMA = [
    Station, Operator, Train, Segment, Journey, FareClass, Offer,
    SeatMap, Railcard, Traveler, Booking, Ticket, RailConnectConfig
]


# =============================================================================
# ENVIRONMENT CLASS
# =============================================================================

class RailConnect:
    """A GDS-inspired multi-operator rail booking platform."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = RailConnectConfig(**config)

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    def _parse_iso(self, ts: str) -> datetime:
        """Parse an ISO 8601 timestamp string to datetime (UTC assumed if no tz)."""
        if not ts:
            return datetime.max.replace(tzinfo=timezone.utc)
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    def _now(self) -> datetime:
        """Return the current scenario time as a datetime."""
        return self._parse_iso(self.config.current_time)

    def _compute_age(self, date_of_birth: str, reference: str) -> int:
        """Compute age in years from date_of_birth relative to reference timestamp."""
        dob = self._parse_iso(date_of_birth)
        ref = self._parse_iso(reference)
        age = ref.year - dob.year
        if (ref.month, ref.day) < (dob.month, dob.day):
            age -= 1
        return age

    def _get_next_id(self, prefix: str, existing: Dict[str, Any]) -> str:
        """Generate a unique ID with a prefix."""
        uid = str(uuid.uuid4())[:8]
        key = f"{prefix}_{uid}"
        while key in existing:
            uid = str(uuid.uuid4())[:8]
            key = f"{prefix}_{uid}"
        return key

    def _get_trains(self) -> Dict[str, Train]:
        """Return a dict of train_id -> Train (train_id = train_number+'_'+operator_code)."""
        return self.config.trains

    def _get_segments_for_journey(self, journey: Journey) -> List[Segment]:
        """Return ordered list of Segment objects for a journey."""
        segments = []
        for sid in journey.segment_ids:
            seg = self.config.segments.get(sid)
            if seg:
                segments.append(seg)
        return segments

    def _get_earliest_departure(self, journey: Journey) -> datetime:
        """Get the earliest departure datetime for a journey."""
        segments = self._get_segments_for_journey(journey)
        if not segments:
            return datetime.max.replace(tzinfo=timezone.utc)
        return self._parse_iso(segments[0].departure_date_time)

    def _get_latest_arrival(self, journey: Journey) -> datetime:
        """Get the latest arrival datetime for a journey."""
        segments = self._get_segments_for_journey(journey)
        if not segments:
            return datetime.min.replace(tzinfo=timezone.utc)
        return self._parse_iso(segments[-1].arrival_date_time)

    def _is_time_in_range(self, time_str: str, start: str, end: str) -> bool:
        """Check if HH:MM time_str is within start-end range (inclusive)."""
        def _to_min(t: str) -> int:
            parts = t.split(":")
            return int(parts[0]) * 60 + int(parts[1])
        t = _to_min(time_str)
        s = _to_min(start)
        e = _to_min(end)
        return s <= t <= e

    def _get_weekday(self, date_str: str) -> int:
        """Return weekday as integer (0=Monday, 6=Sunday)."""
        dt = self._parse_iso(date_str)
        return dt.weekday()

    def _is_weekday(self, date_str: str) -> bool:
        """Return True if date falls on Mon-Fri."""
        return self._get_weekday(date_str) < 5

    def _get_station(self, code: str) -> Optional[Station]:
        return self.config.stations.get(code)

    def _get_operator(self, code: str) -> Optional[Operator]:
        return self.config.operators.get(code)

    def _get_fare_class(self, code: str) -> Optional[FareClass]:
        return self.config.fare_classes.get(code)

    def _get_railcard(self, code: str) -> Optional[Railcard]:
        return self.config.railcards.get(code)

    def _get_offer(self, offer_id: str) -> Optional[Offer]:
        return self.config.offers.get(offer_id)

    def _get_journey(self, journey_id: str) -> Optional[Journey]:
        return self.config.journeys.get(journey_id)

    def _get_seat_map(self, segment_id: str) -> Optional[SeatMap]:
        return self.config.seat_maps.get(segment_id)

    def _get_train(self, train_id: str) -> Optional[Train]:
        return self.config.trains.get(train_id)

    def _get_booking(self, booking_id: str) -> Optional[Booking]:
        return self.config.bookings.get(booking_id)

    def _get_tickets_for_booking(self, booking_id: str) -> List[Ticket]:
        return [t for t in self.config.tickets.values() if t.booking_id == booking_id]

    def _validate_min_connection_times(self, segments: List[Segment]) -> bool:
        """Check minimum connection times between consecutive segments."""
        if len(segments) < 2:
            return True
        for i in range(len(segments) - 1):
            prev = segments[i]
            nxt = segments[i + 1]
            prev_arr = self._parse_iso(prev.arrival_date_time)
            nxt_dep = self._parse_iso(nxt.departure_date_time)
            gap = (nxt_dep - prev_arr).total_seconds() / 60.0
            if gap < 0:
                return False  # Can't depart before arrival

            prev_stn = self._get_station(prev.destination_station_code)
            nxt_stn = self._get_station(nxt.origin_station_code)

            if prev_stn and nxt_stn:
                if prev.destination_station_code == nxt.origin_station_code:
                    min_gap = self.config.min_connection_same_station
                elif prev_stn.city_code == nxt_stn.city_code:
                    min_gap = self.config.min_connection_same_city
                else:
                    min_gap = self.config.min_connection_cross_city
            else:
                min_gap = self.config.min_connection_same_station

            if gap < min_gap:
                return False
        return True

    def _check_seat_available(self, segment_id: str, car_number: str, place_number: str) -> bool:
        """Check if a specific seat exists and is available on the seat map."""
        seat_map = self._get_seat_map(segment_id)
        if not seat_map:
            return False
        for car in seat_map.cars:
            if str(car.get("car_number", "")) == str(car_number):
                for compartment in car.get("compartments", []):
                    for place in compartment.get("places", []):
                        if str(place.get("place_number", "")) == str(place_number):
                            return place.get("status", "AVAILABLE") == "AVAILABLE"
        return False

    def _apply_railcard_discount(self, traveler: Traveler, base_price: float,
                                  journey: Journey, offer: Offer) -> tuple:
        """Apply railcard discount and return (discount_amount, final_price_per_passenger).
        Returns (discount, price_after_discount). Returns special handling for 16-25 card.
        """
        if not traveler.railcard_code:
            return 0.0, base_price

        railcard = self._get_railcard(traveler.railcard_code)
        if not railcard or not railcard.active:
            return 0.0, base_price

        # Age check
        age = self._compute_age(traveler.date_of_birth, self.config.current_time)
        if age < railcard.eligible_ages_min or age > railcard.eligible_ages_max:
            return 0.0, base_price

        discount = base_price * (railcard.discount_percentage / 100.0)
        discounted_price = base_price - discount

        # 16-25 Railcard minimum fare (code "16-25" or similar)
        if traveler.railcard_code == "16-25" and railcard.min_fare > 0:
            segments = self._get_segments_for_journey(journey)
            if segments:
                dep_dt = self._parse_iso(segments[0].departure_date_time)
                dep_time_str = segments[0].departure_date_time.split("T")[1][:5]
                # Weekday and 04:30-09:59
                if dep_dt.weekday() < 5 and self._is_time_in_range(dep_time_str, "04:30", "09:59"):
                    if discounted_price < railcard.min_fare:
                        discounted_price = railcard.min_fare
                        discount = base_price - discounted_price

        return round(discount, 2), round(discounted_price, 2)

    def _compute_refund_for_cancellation(self, booking: Booking) -> dict:
        """Compute refund amount for a cancellation based on fare class rules and time constraints."""
        offer = self._get_offer(booking.offer_id)
        if not offer:
            return {"refund_amount": 0.0, "penalty": 100.0, "reason": "No offer found"}

        fare_class = self._get_fare_class(offer.fare_class_code)
        if not fare_class:
            return {"refund_amount": 0.0, "penalty": 100.0, "reason": "No fare class found"}

        journey = self._get_journey(booking.journey_id)
        if not journey:
            return {"refund_amount": 0.0, "penalty": 100.0, "reason": "No journey found"}

        now = self._now()
        earliest_dep = self._get_earliest_departure(journey)

        # After departure — all fares non-refundable (except DB 3h rule handled separately)
        if now > earliest_dep:
            return {"refund_amount": 0.0, "penalty": 100.0, "reason": "After departure - no refund"}

        total = booking.total_price

        # Amtrak specific handling (operator "2C")
        if offer.operator_code == "2C":
            fc_name = fare_class.name.upper() if fare_class.name else ""
            fc_code = fare_class.code.upper() if fare_class.code else ""
            if "VALUE" in fc_name or "VALUE" in fc_code:
                # Value fare: 25% penalty, 75% refund
                refund = round(total * 0.75, 2)
                return {"refund_amount": refund, "penalty": 25.0, "reason": "Amtrak Value fare - 25% penalty"}
            elif "FLEX" in fc_name or "FLEX" in fc_code:
                # Flex fare: fully refundable
                return {"refund_amount": total, "penalty": 0.0, "reason": "Amtrak Flex fare - fully refundable"}

        # Generic refund logic
        if not fare_class.refund_allowed:
            return {"refund_amount": 0.0, "penalty": 100.0, "reason": "Fare class does not allow refunds"}

        # Time until departure factor (less refund closer to departure)
        minutes_to_departure = (earliest_dep - now).total_seconds() / 60.0

        if fare_class.refund_type == "FULL":
            refund_percentage = 100.0
        elif fare_class.refund_type == "PERCENTAGE":
            refund_percentage = fare_class.refund_value
            # Scale down if close to departure (within 24h reduce by up to 50%)
            if minutes_to_departure < 1440:  # 24 hours
                scale = max(0.5, minutes_to_departure / 1440.0)
                refund_percentage *= scale
        elif fare_class.refund_type == "VOUCHER":
            refund_percentage = fare_class.refund_value if fare_class.refund_value > 0 else 100.0
        else:
            refund_percentage = 0.0

        refund_amount = round(total * (refund_percentage / 100.0), 2)
        # Subtract any fixed fee
        refund_amount = round(max(0, refund_amount - fare_class.refund_fee), 2)
        penalty = round(100.0 - (refund_amount / total * 100.0) if total > 0 else 100.0, 2)

        return {"refund_amount": refund_amount, "penalty": penalty, "reason": f"Refund: {refund_percentage}% of total"}

    # -------------------------------------------------------------------------
    # TOOLS
    # -------------------------------------------------------------------------

    @tool
    def search_journeys(self, origin_code: str, destination_code: str, departure_date: str,
                        return_date: Optional[str] = None, time_from: str = "00:00",
                        time_to: str = "23:59", adults: int = 1, children: int = 0,
                        infants: int = 0, seniors: int = 0,
                        operator_codes: Optional[List[str]] = None,
                        train_types: Optional[List[str]] = None,
                        max_changes: int = 3,
                        fare_class_codes: Optional[List[str]] = None,
                        currency: str = "EUR", max_results: int = 50) -> dict:
        """Search for available train journeys between two stations on a given date/time.

        Args:
            origin_code: Origin station code.
            destination_code: Destination station code.
            departure_date: Departure date (YYYY-MM-DD).
            return_date: Optional return date for round-trip.
            time_from: Earliest departure time (HH:MM).
            time_to: Latest departure time (HH:MM).
            adults: Number of adult passengers (1-9).
            children: Number of children aged 6-14.
            infants: Number of infants aged 0-5.
            seniors: Number of seniors aged 60+.
            operator_codes: Filter by operator codes.
            train_types: Filter by train types.
            max_changes: Maximum number of train changes (0-3).
            fare_class_codes: Filter by specific fare class codes.
            currency: ISO 4217 currency code.
            max_results: Maximum results to return (capped at 200).

        Returns:
            Dictionary with outbound journeys and optionally return journeys.
        """
        total_passengers = adults + children + infants + seniors
        if total_passengers < 1:
            return {"error": "At least one passenger required"}
        if total_passengers > 9:
            return {"error": "Maximum 9 passengers per booking"}
        if infants > adults:
            return {"error": "Number of infants cannot exceed number of adults"}

        # Enforce max_changes: max 3 per rubric
        max_changes = max(0, min(3, max_changes))

        # Validate stations
        origin_stn = self._get_station(origin_code)
        dest_stn = self._get_station(destination_code)
        if not origin_stn or not origin_stn.active:
            return {"error": f"Origin station '{origin_code}' not found or inactive"}
        if not dest_stn or not dest_stn.active:
            return {"error": f"Destination station '{destination_code}' not found or inactive"}

        # Check advance booking horizon (365 days)
        now = self._now()
        dep_dt = self._parse_iso(f"{departure_date}T00:00:00Z")
        if dep_dt > now.replace(year=now.year + 1):
            return {"error": "Tickets cannot be booked more than 365 days in advance"}

        # Build passenger type list
        passenger_types = []
        for _ in range(adults):
            passenger_types.append("ADULT")
        for _ in range(children):
            passenger_types.append("CHILD")
        for _ in range(infants):
            passenger_types.append("INFANT")
        for _ in range(seniors):
            passenger_types.append("SENIOR")

        # Find matching journeys
        matching_journeys = []
        for jid, journey in self.config.journeys.items():
            if not journey.active:
                continue
            if journey.origin_station_code != origin_code:
                continue
            if journey.destination_station_code != destination_code:
                continue
            if journey.number_of_changes > max_changes:
                continue

            segments = self._get_segments_for_journey(journey)
            if not segments:
                continue

            # Check first segment departure date matches
            first_seg = segments[0]
            seg_date = first_seg.departure_date_time[:10]
            if seg_date != departure_date:
                continue

            # Check time range
            seg_time = first_seg.departure_date_time.split("T")[1][:5]
            if not self._is_time_in_range(seg_time, time_from, time_to):
                continue

            # Check minimum connection times
            if not self._validate_min_connection_times(segments):
                continue

            # Check operator filter
            if operator_codes:
                train_id = first_seg.train_id
                train = self._get_train(train_id)
                if train and train.operator_code not in operator_codes:
                    continue

            # Check train type filter
            if train_types:
                train_id = first_seg.train_id
                train = self._get_train(train_id)
                if train and train.train_type not in train_types:
                    continue

            matching_journeys.append(journey)

        # Build offers for matching journeys
        results = []
        max_results = min(max_results, 200)
        for journey in matching_journeys[:max_results * 2]:  # extra margin
            if len(results) >= max_results:
                break

            segments = self._get_segments_for_journey(journey)
            if not segments:
                continue

            first_seg = segments[0]
            train_id = first_seg.train_id
            train = self._get_train(train_id)
            operator_code = train.operator_code if train else ""

            # Get operator info
            operator = self._get_operator(operator_code)

            # Find applicable fare classes for this operator
            for fc in self.config.fare_classes.values():
                if fc.operator_code != operator_code:
                    continue
                if fare_class_codes and fc.code not in fare_class_codes:
                    continue

                # Create offer
                offer_id = self._get_next_id("OFF", self.config.offers)
                now_str = self.config.current_time
                now_dt = self._now()
                expires_dt = now_dt + timedelta(minutes=30)
                expires_str = expires_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

                # Ticketing deadline: 1 hour before earliest departure
                earliest_dep = self._get_earliest_departure(journey)
                ticketing_deadline_dt = earliest_dep - timedelta(hours=1)
                ticketing_deadline_str = ticketing_deadline_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

                # Base price (simulated)
                base_price = round(50.0 + (journey.total_duration_minutes * 0.5), 2)
                # Apply passenger type adjustments
                adult_price = base_price
                child_price = round(base_price * 0.5, 2)  # 50% for children (rubric 15)
                infant_price = 0.0  # Free
                senior_price = round(base_price * 0.85, 2)  # 15% senior discount

                # Total price calculation
                total = 0.0
                for pt in passenger_types:
                    if pt == "ADULT":
                        total += adult_price
                    elif pt == "CHILD":
                        total += child_price
                    elif pt == "INFANT":
                        total += infant_price
                    elif pt == "SENIOR":
                        total += senior_price
                total = round(total, 2)

                # Availability
                avail = max(0, 50 - len(self.config.offers) % 51)
                status = "AVAILABLE" if avail > 10 else ("LIMITED" if avail > 0 else "SOLD_OUT")
                if avail == 0:
                    continue

                offer = Offer(
                    id=offer_id,
                    journey_id=journey.id,
                    fare_class_code=fc.code,
                    operator_code=operator_code,
                    passenger_type="MIXED",
                    passenger_count=total_passengers,
                    base_price=base_price,
                    discount_amount=0.0,
                    total_price=total,
                    currency=currency,
                    availability_count=avail,
                    status=status,
                    created_at=now_str,
                    expires_at=expires_str,
                    ticketing_deadline=ticketing_deadline_str
                )
                self.config.offers[offer_id] = offer

                train_obj = self._get_train(train_id)
                results.append({
                    "journey_id": journey.id,
                    "offer_id": offer_id,
                    "origin": origin_code,
                    "destination": destination_code,
                    "departure": segments[0].departure_date_time,
                    "arrival": segments[-1].arrival_date_time,
                    "duration_minutes": journey.total_duration_minutes,
                    "changes": journey.number_of_changes,
                    "operator_code": operator_code,
                    "operator_name": operator.name if operator else "",
                    "train_type": train_obj.train_type if train_obj else "",
                    "fare_class_code": fc.code,
                    "fare_class_name": fc.name,
                    "service_class": fc.service_class,
                    "total_price": total,
                    "currency": currency,
                    "price_per_adult": adult_price,
                    "availability": avail,
                    "status": status,
                    "expires_at": expires_str,
                    "segments": [
                        {
                            "id": s.id,
                            "origin": s.origin_station_code,
                            "destination": s.destination_station_code,
                            "departure": s.departure_date_time,
                            "arrival": s.arrival_date_time,
                            "duration": s.duration_minutes,
                            "reservation_required": s.reservation_required,
                            "train_id": s.train_id,
                        }
                        for s in segments
                    ]
                })

        outbound = results[:max_results]

        # Handle round-trip
        return_journeys = []
        if return_date:
            return_journeys = self.search_journeys(
                origin_code=destination_code,
                destination_code=origin_code,
                departure_date=return_date,
                time_from=time_from,
                time_to=time_to,
                adults=adults,
                children=children,
                infants=infants,
                seniors=seniors,
                operator_codes=operator_codes,
                train_types=train_types,
                max_changes=max_changes,
                fare_class_codes=fare_class_codes,
                currency=currency,
                max_results=max_results
            ).get("outbound", [])

        return {
            "outbound": outbound,
            "return": return_journeys if return_date else None,
            "total_outbound": len(outbound),
            "total_return": len(return_journeys) if return_date else 0
        }

    @tool
    def get_journey_details(self, journey_id: str) -> dict:
        """Retrieve full details for a specific journey.

        Args:
            journey_id: Journey identifier from search results.

        Returns:
            Dictionary with journey details, segments, operator info, train amenities, and fare classes.
        """
        journey = self._get_journey(journey_id)
        if not journey or not journey.active:
            return {"error": f"Journey '{journey_id}' not found or inactive"}

        segments = self._get_segments_for_journey(journey)
        seg_details = []
        operator_codes_seen = set()
        for seg in segments:
            train = self._get_train(seg.train_id)
            operator_code = train.operator_code if train else ""
            operator_codes_seen.add(operator_code)

            seg_details.append({
                "id": seg.id,
                "train_id": seg.train_id,
                "origin": seg.origin_station_code,
                "destination": seg.destination_station_code,
                "departure": seg.departure_date_time,
                "arrival": seg.arrival_date_time,
                "duration_minutes": seg.duration_minutes,
                "reservation_required": seg.reservation_required,
                "reservation_fee": seg.reservation_fee,
                "train": {
                    "train_number": train.train_number if train else "",
                    "train_type": train.train_type if train else "",
                    "name": train.name if train else "",
                    "amenities": train.amenities if train else []
                } if train else None,
                "operator": {
                    "code": self._get_operator(operator_code).code if self._get_operator(operator_code) else "",
                    "name": self._get_operator(operator_code).name if self._get_operator(operator_code) else ""
                } if operator_code and self._get_operator(operator_code) else None
            })

        fare_classes = []
        for op_code in operator_codes_seen:
            for fc in self.config.fare_classes.values():
                if fc.operator_code == op_code:
                    fare_classes.append({
                        "code": fc.code,
                        "name": fc.name,
                        "service_class": fc.service_class,
                        "change_allowed": fc.change_allowed,
                        "refund_allowed": fc.refund_allowed,
                        "seat_selection_included": fc.seat_selection_included,
                        "seat_selection_fee": fc.seat_selection_fee,
                        "time_restricted": fc.time_restricted,
                        "time_restriction_description": fc.time_restriction_description,
                    })

        return {
            "journey_id": journey.id,
            "origin": journey.origin_station_code,
            "destination": journey.destination_station_code,
            "changes": journey.number_of_changes,
            "total_duration_minutes": journey.total_duration_minutes,
            "segments": seg_details,
            "fare_classes": fare_classes,
        }

    @tool
    def get_offer_details(self, offer_id: str, railcard_code: Optional[str] = None,
                          include_seat_map: bool = False) -> dict:
        """Get detailed pricing for a specific offer, including fare rules and railcard eligibility.

        Args:
            offer_id: Offer identifier.
            railcard_code: Optional railcard code to check pricing with discount.
            include_seat_map: Whether to include seat availability for segments.

        Returns:
            Dictionary with offer details, fare rules, pricing, and optionally seat maps.
        """
        offer = self._get_offer(offer_id)
        if not offer:
            return {"error": f"Offer '{offer_id}' not found"}

        # Check expiry
        now = self._now()
        expires = self._parse_iso(offer.expires_at)
        if now > expires:
            return {"error": "Offer has expired"}

        journey = self._get_journey(offer.journey_id)
        if not journey:
            return {"error": "Associated journey not found"}

        fare_class = self._get_fare_class(offer.fare_class_code)
        if not fare_class:
            return {"error": "Fare class not found"}

        segments = self._get_segments_for_journey(journey)

        # Pricing
        base_price = offer.base_price
        total_price = offer.total_price
        discount_amount = 0.0

        # If railcard is specified, compute discount
        if railcard_code:
            railcard = self._get_railcard(railcard_code)
            if railcard and railcard.active:
                # We need a sample traveler to check age - use first traveler or create placeholder
                # For offer details, we do a simplified check
                discount = base_price * (railcard.discount_percentage / 100.0)
                discounted_price = base_price - discount

                # 16-25 Railcard minimum fare check
                if railcard_code == "16-25" and railcard.min_fare > 0:
                    if segments:
                        dep_dt = self._parse_iso(segments[0].departure_date_time)
                        dep_time_str = segments[0].departure_date_time.split("T")[1][:5]
                        if dep_dt.weekday() < 5 and self._is_time_in_range(dep_time_str, "04:30", "09:59"):
                            if discounted_price < railcard.min_fare:
                                discounted_price = railcard.min_fare
                                discount = base_price - discounted_price

                discount_amount = round(discount, 2)
                discounted_per_passenger = round(discounted_price, 2)
                total_price = round(discounted_per_passenger * offer.passenger_count, 2)

        # Seat maps
        seat_maps_data = []
        if include_seat_map:
            for seg in segments:
                sm = self._get_seat_map(seg.id)
                if sm:
                    seat_maps_data.append(sm.model_dump())

        # Fare rules
        fare_rules = {
            "change_allowed": fare_class.change_allowed,
            "change_fee_type": fare_class.change_fee_type,
            "change_fee_value": fare_class.change_fee_value,
            "refund_allowed": fare_class.refund_allowed,
            "refund_type": fare_class.refund_type,
            "refund_value": fare_class.refund_value,
            "refund_fee": fare_class.refund_fee,
            "seat_selection_included": fare_class.seat_selection_included,
            "seat_selection_fee": fare_class.seat_selection_fee,
            "time_restricted": fare_class.time_restricted,
            "time_restriction_description": fare_class.time_restriction_description,
        }

        return {
            "offer_id": offer.id,
            "journey_id": journey.id,
            "fare_class_code": fare_class.code,
            "fare_class_name": fare_class.name,
            "service_class": fare_class.service_class,
            "operator_code": offer.operator_code,
            "passenger_count": offer.passenger_count,
            "base_price_per_passenger": base_price,
            "discount_amount_per_passenger": discount_amount,
            "total_price": total_price,
            "currency": offer.currency,
            "availability_count": offer.availability_count,
            "status": offer.status,
            "expires_at": offer.expires_at,
            "created_at": offer.created_at,
            "fare_rules": fare_rules,
            "segments": [
                {
                    "id": s.id,
                    "origin": s.origin_station_code,
                    "destination": s.destination_station_code,
                    "departure": s.departure_date_time,
                    "arrival": s.arrival_date_time,
                    "duration_minutes": s.duration_minutes,
                    "reservation_required": s.reservation_required,
                    "reservation_fee": s.reservation_fee,
                }
                for s in segments
            ],
            "seat_maps": seat_maps_data if include_seat_map else None
        }

    @tool
    def get_seat_map(self, segment_id: str, fare_class_code: Optional[str] = None) -> dict:
        """Retrieve the interactive seat map for a specific segment.

        Args:
            segment_id: Segment to view seats for.
            fare_class_code: Service class/class code to filter seats by.

        Returns:
            Dictionary with seat map details.
        """
        segment = self.config.segments.get(segment_id)
        if not segment:
            return {"error": f"Segment '{segment_id}' not found"}

        seat_map = self._get_seat_map(segment_id)
        if not seat_map:
            return {"error": f"No seat map found for segment '{segment_id}'"}

        result = seat_map.model_dump()
        result["segment"] = {
            "id": segment.id,
            "origin": segment.origin_station_code,
            "destination": segment.destination_station_code,
            "departure": segment.departure_date_time,
            "arrival": segment.arrival_date_time,
            "reservation_required": segment.reservation_required,
        }

        if fare_class_code:
            fare_class = self._get_fare_class(fare_class_code)
            if fare_class:
                result["service_class"] = fare_class.service_class

        return result

    @tool
    def check_price_availability(self, offer_id: str, passenger_count: Optional[int] = None,
                                  railcard_code: Optional[str] = None) -> dict:
        """Re-check live pricing and seat availability for an offer.

        Args:
            offer_id: Offer to re-check.
            passenger_count: Override passenger count.
            railcard_code: Apply different railcard.

        Returns:
            Dictionary with updated pricing and availability information.
        """
        offer = self._get_offer(offer_id)
        if not offer:
            return {"error": f"Offer '{offer_id}' not found"}

        now = self._now()
        expires = self._parse_iso(offer.expires_at)

        # Check if expired - do NOT extend (per rubric)
        if now > expires:
            offer.status = "SOLD_OUT"
            return {"error": "Offer has expired and cannot be extended", "offer_id": offer_id}

        journey = self._get_journey(offer.journey_id)
        if not journey:
            return {"error": "Associated journey not found"}

        # Simulate repricing with slight variation
        original_total = offer.total_price
        price_variation = round(original_total * (0.98 + (hash(offer_id + self.config.current_time) % 5) / 100.0), 2)

        count = passenger_count if passenger_count is not None else offer.passenger_count
        adjusted_total = round(price_variation * count / offer.passenger_count, 2) if count != offer.passenger_count else price_variation

        # Apply railcard if specified
        discount_amount = 0.0
        if railcard_code:
            railcard = self._get_railcard(railcard_code)
            if railcard and railcard.active:
                discount = adjusted_total * (railcard.discount_percentage / 100.0)
                # 16-25 min fare check
                if railcard_code == "16-25" and railcard.min_fare > 0:
                    segments = self._get_segments_for_journey(journey)
                    if segments:
                        dep_dt = self._parse_iso(segments[0].departure_date_time)
                        dep_time_str = segments[0].departure_date_time.split("T")[1][:5]
                        if dep_dt.weekday() < 5 and self._is_time_in_range(dep_time_str, "04:30", "09:59"):
                            discounted = adjusted_total - discount
                            if discounted < railcard.min_fare:
                                discount = adjusted_total - railcard.min_fare
                discount_amount = round(discount, 2)
                adjusted_total = round(adjusted_total - discount_amount, 2)

        # Determine price change category
        price_change_pct = abs(adjusted_total - original_total) / original_total * 100 if original_total > 0 else 0

        updated_offer_data = {
            "offer_id": offer_id,
            "original_total": original_total,
            "updated_total": adjusted_total,
            "currency": offer.currency,
            "price_change_percentage": round(price_change_pct, 2),
            "passenger_count": count,
            "discount_applied": discount_amount > 0,
            "discount_amount": discount_amount,
            "railcard_code": railcard_code,
            "availability_count": offer.availability_count,
        }

        if price_change_pct > 10:
            return {
                **updated_offer_data,
                "error": f"Price changed by {round(price_change_pct, 2)}% which exceeds 10% threshold. Offer requires re-issue.",
                "status": "SIGNIFICANT_CHANGE"
            }
        elif price_change_pct > 0:
            updated_offer_data["warning"] = f"Price changed by {round(price_change_pct, 2)}% from original"
            updated_offer_data["status"] = "UPDATED"
        else:
            updated_offer_data["status"] = "UNCHANGED"

        # Update offer with new pricing
        offer.total_price = adjusted_total
        offer.discount_amount = discount_amount

        return updated_offer_data

    @tool
    def create_booking(self, offer_id: str, travelers: List[dict],
                        selected_seats: Optional[List[dict]] = None,
                        ancillaries: Optional[List[dict]] = None,
                        ticket_delivery_method: str = "MOBILE_TICKET",
                        payment_method: str = "CREDIT_CARD",
                        credit_card: Optional[dict] = None,
                        affiliate_reference_id: Optional[str] = None) -> dict:
        """Create a confirmed rail booking.

        Validates offer validity, traveler details, railcard eligibility, seat selection
        availability, and ticket delivery method. Enforces fare-specific rules.

        Args:
            offer_id: Valid offer identifier.
            travelers: Array of Traveler objects.
            selected_seats: Optional seat selections per segment per traveler.
            ancillaries: Optional ancillary services (bicycle, pet).
            ticket_delivery_method: ETICKET, MOBILE_TICKET, or STATION_COLLECTION.
            payment_method: Payment method.
            credit_card: Credit card details.
            affiliate_reference_id: Idempotency key.

        Returns:
            Dictionary with booking details.
        """
        # --- Get offer and validate ---
        offer = self._get_offer(offer_id)
        if not offer:
            return {"error": f"Offer '{offer_id}' not found"}

        # Check offer expiry (Rubric 16)
        now = self._now()
        expires = self._parse_iso(offer.expires_at)
        if now > expires:
            return {"error": "Offer has expired"}

        # Check availability
        if offer.status == "SOLD_OUT" or offer.availability_count <= 0:
            return {"error": "Offer is sold out"}

        # --- Get journey and validate ---
        journey = self._get_journey(offer.journey_id)
        if not journey:
            return {"error": "Associated journey not found"}

        # Check journey active (Rubric 16)
        if not journey.active:
            return {"error": "Journey is not active"}

        segments = self._get_segments_for_journey(journey)
        if not segments:
            return {"error": "Journey has no segments"}

        # --- Validate minimum connection times (Rubric 30) ---
        if not self._validate_min_connection_times(segments):
            return {"error": "Journey violates minimum connection time requirements"}

        # --- Validate passengers count ---
        if len(travelers) < 1:
            return {"error": "At least one traveler required"}
        if len(travelers) > 9:
            return {"error": "Maximum 9 passengers per booking"}

        # Count passenger types
        adult_count = sum(1 for t in travelers if t.get("age_category") == "ADULT")
        child_count = sum(1 for t in travelers if t.get("age_category") == "CHILD")
        infant_count = sum(1 for t in travelers if t.get("age_category") == "INFANT")
        senior_count = sum(1 for t in travelers if t.get("age_category") == "SENIOR")

        # Infants cannot exceed adults (Rubric 15)
        if infant_count > adult_count:
            return {"error": "Number of infants cannot exceed number of adults"}

        # --- Validate ticket delivery method per operator (Rubric 12) ---
        operator = self._get_operator(offer.operator_code)
        if operator:
            if ticket_delivery_method not in operator.allowed_delivery_methods:
                return {"error": f"Operator '{offer.operator_code}' does not support delivery method '{ticket_delivery_method}'. Supported: {operator.allowed_delivery_methods}"}

        # Validate delivery method enum
        valid_methods = ["ETICKET", "MOBILE_TICKET", "STATION_COLLECTION"]
        if ticket_delivery_method not in valid_methods:
            return {"error": f"Invalid ticket delivery method. Must be one of {valid_methods}"}

        # Station collection must be at least 1 hour before departure (Rubric 25)
        if ticket_delivery_method == "STATION_COLLECTION":
            earliest_dep = self._get_earliest_departure(journey)
            if earliest_dep - now < timedelta(hours=1):
                return {"error": "Station collection tickets must be collected at least 1 hour before departure. Current time is too close to departure."}

        # --- Advance booking horizon checks (Rubric 24) ---
        earliest_dep = self._get_earliest_departure(journey)
        days_to_departure = (earliest_dep - now).days

        if days_to_departure > 365:
            return {"error": "Tickets cannot be booked more than 365 days in advance"}

        fare_class = self._get_fare_class(offer.fare_class_code)
        if fare_class:
            fc_name_upper = (fare_class.name + " " + fare_class.code).upper()
            if "ADVANCE" in fc_name_upper and days_to_departure > 84:
                return {"error": "Advance fares cannot be booked more than 12 weeks (84 days) in advance"}

        # --- Validate travelers ---
        traveler_objects = []
        for i, t_data in enumerate(travelers):
            # Generate traveler ID
            t_id = t_data.get("id", self._get_next_id("TRV", self.config.travelers))

            # Age verification for children (Rubric 28)
            age_category = t_data.get("age_category", "ADULT")
            date_of_birth = t_data.get("date_of_birth", "")
            if age_category == "CHILD" and date_of_birth:
                age = self._compute_age(date_of_birth, self.config.current_time)
                if age < 6 or age > 14:
                    return {"error": f"Traveler '{t_data.get('first_name', '')} {t_data.get('last_name', '')}' marked as CHILD but age computed as {age}. Children must be aged 6-14."}
            elif age_category == "INFANT" and date_of_birth:
                age = self._compute_age(date_of_birth, self.config.current_time)
                if age > 5:
                    return {"error": f"Traveler marked as INFANT but age computed as {age}. Infants must be aged 0-5."}
            elif age_category == "SENIOR" and date_of_birth:
                age = self._compute_age(date_of_birth, self.config.current_time)
                if age < 60:
                    return {"error": f"Traveler marked as SENIOR but age computed as {age}. Seniors must be aged 60+."}

            traveler = Traveler(
                id=t_id,
                first_name=t_data.get("first_name", ""),
                last_name=t_data.get("last_name", ""),
                date_of_birth=date_of_birth,
                age_category=age_category,
                email=t_data.get("email", ""),
                railcard_code=t_data.get("railcard_code", ""),
                railcard_number=t_data.get("railcard_number", ""),
                loyalty_program_code=t_data.get("loyalty_program_code", ""),
                loyalty_number=t_data.get("loyalty_number", ""),
            )
            traveler_objects.append(traveler)
            self.config.travelers[t_id] = traveler

        # --- Railcard validation (Rubric 17, 8) ---
        # Check each traveler's railcard age eligibility
        railcard_groups = {}  # railcard_code -> list of traveler indices
        for idx, trav in enumerate(traveler_objects):
            if trav.railcard_code:
                railcard = self._get_railcard(trav.railcard_code)
                if not railcard or not railcard.active:
                    return {"error": f"Railcard '{trav.railcard_code}' not found or inactive for traveler {trav.first_name} {trav.last_name}"}

                # Age eligibility (Rubric 17)
                if trav.date_of_birth:
                    age = self._compute_age(trav.date_of_birth, self.config.current_time)
                    if age < railcard.eligible_ages_min or age > railcard.eligible_ages_max:
                        return {"error": f"Traveler {trav.first_name} {trav.last_name} (age {age}) not eligible for railcard '{trav.railcard_code}' (ages {railcard.eligible_ages_min}-{railcard.eligible_ages_max})"}

                if trav.railcard_code not in railcard_groups:
                    railcard_groups[trav.railcard_code] = []
                railcard_groups[trav.railcard_code].append(idx)

        # Two Together Railcard requires at least 2 travelers sharing it (Rubric 8)
        for rc_code, indices in railcard_groups.items():
            railcard = self._get_railcard(rc_code)
            if railcard and railcard.companion_required and len(indices) < 2:
                return {"error": f"Railcard '{rc_code}' requires at least 2 travelers sharing this railcard"}

        # --- Calculate pricing with discounts ---
        total_price = 0.0
        currency = offer.currency

        # Recalculate per traveler
        base_per_passenger = offer.base_price
        for trav in traveler_objects:
            price = base_per_passenger
            # Children 50% off (Rubric 15)
            if trav.age_category == "CHILD":
                price = round(price * 0.5, 2)
            elif trav.age_category == "INFANT":
                price = 0.0
            elif trav.age_category == "SENIOR":
                price = round(price * 0.85, 2)

            # Apply railcard discount
            if trav.railcard_code:
                discount, discounted = self._apply_railcard_discount(trav, price, journey, offer)
                price = discounted

            total_price += price

        total_price = round(total_price, 2)

        # --- Off-Peak fare time restriction check (Rubric 10) ---
        if fare_class and fare_class.time_restricted:
            # Parse restriction description or use default peak times
            restriction_desc = fare_class.time_restriction_description.lower()
            for seg in segments:
                dep_time_str = seg.departure_date_time.split("T")[1][:5]
                arr_time_str = seg.arrival_date_time.split("T")[1][:5]
                seg_date_str = seg.departure_date_time[:10]
                weekday = self._get_weekday(seg_date_str)

                # Use route-specific peak times if available, else defaults
                route_key = f"{seg.origin_station_code}-{seg.destination_station_code}"
                peak_config = self.config.peak_time_map.get(route_key, self.config.peak_time_map.get("default_morning", {}))

                # Check if peak times are mentioned in restriction or use defaults
                morning_peak = self.config.peak_time_map.get("default_morning", {"start": "07:00", "end": "09:30"})
                evening_peak = self.config.peak_time_map.get("default_evening", {"start": "16:00", "end": "19:00"})

                # If restriction mentions specific times, parse them
                if "morning" in restriction_desc or "peak" in restriction_desc:
                    # Check if departure falls in morning peak
                    if self._is_time_in_range(dep_time_str, morning_peak["start"], morning_peak["end"]):
                        return {"error": f"Off-Peak fare cannot be used for travel during morning peak hours ({morning_peak['start']}-{morning_peak['end']})"}
                    # Check if arrival falls in evening peak
                    if self._is_time_in_range(arr_time_str, evening_peak["start"], evening_peak["end"]):
                        return {"error": f"Off-Peak fare cannot be used for travel during evening peak hours ({evening_peak['start']}-{evening_peak['end']})"}

        # --- Amtrak cross-border rejection (Rubric 11) ---
        if offer.operator_code == "2C":
            origin_stn = self._get_station(journey.origin_station_code)
            dest_stn = self._get_station(journey.destination_station_code)
            if origin_stn and dest_stn and origin_stn.country_code != dest_stn.country_code:
                return {"error": "Amtrak (2C) does not support cross-border bookings"}

        # --- Seat validation (Rubric 7, 18) ---
        seats = selected_seats or []
        # Build a map: segment_id -> list of (traveler_id, car, place)
        seat_map_assignments = {}
        for seat in seats:
            seg_id = seat.get("segment_id", "")
            trav_id = seat.get("traveler_id", "")
            car_num = str(seat.get("car_number", ""))
            place_num = str(seat.get("place_number", ""))
            if seg_id not in seat_map_assignments:
                seat_map_assignments[seg_id] = []
            seat_map_assignments[seg_id].append((trav_id, car_num, place_num))

        # Check mandatory reservation segments (Rubric 7)
        for seg in segments:
            if seg.reservation_required:
                seg_assignments = seat_map_assignments.get(seg.id, [])
                if len(seg_assignments) < len(traveler_objects):
                    return {"error": f"Segment '{seg.id}' requires mandatory seat reservation. Each traveler must have a seat. Got {len(seg_assignments)} seats for {len(traveler_objects)} travelers."}

                # Check each traveler has a seat for this segment
                assigned_travelers = set(a[0] for a in seg_assignments)
                for trav in traveler_objects:
                    if trav.id not in assigned_travelers:
                        return {"error": f"Traveler '{trav.id}' ({trav.first_name} {trav.last_name}) has no seat on mandatory-reservation segment '{seg.id}'"}

                # Infants on mandatory-reservation trains must have a seat (Rubric 15)
                for trav in traveler_objects:
                    if trav.age_category == "INFANT" and trav.id not in assigned_travelers:
                        return {"error": f"Infant traveler '{trav.first_name} {trav.last_name}' must have a seat on mandatory-reservation segment '{seg.id}'"}

        # Validate seat availability and uniqueness (Rubric 18)
        for seg_id, assignments in seat_map_assignments.items():
            # Check no duplicate seats across travelers
            seat_tuples = [(car, place) for _, car, place in assignments]
            if len(seat_tuples) != len(set(seat_tuples)):
                return {"error": f"Duplicate seat assignments on segment '{seg_id}'. No two travelers can share the same seat."}

            # Check each seat exists and is available
            for trav_id, car_num, place_num in assignments:
                if not self._check_seat_available(seg_id, car_num, place_num):
                    return {"error": f"Seat {car_num}/{place_num} on segment '{seg_id}' does not exist or is not available"}

        # --- Payment validation (Rubric 16) ---
        if payment_method == "CREDIT_CARD":
            if not credit_card:
                return {"error": "Credit card details required for CREDIT_CARD payment"}
            required_fields = ["number", "holder_name", "expiry_month", "expiry_year", "cvv"]
            for field in required_fields:
                if field not in credit_card:
                    return {"error": f"Missing required credit card field: '{field}'"}

            # Basic validation
            card_number = str(credit_card.get("number", ""))
            if len(card_number) < 13 or len(card_number) > 19:
                return {"error": "Invalid credit card number length"}
            # Check expiry
            exp_month = int(credit_card.get("expiry_month", 0))
            exp_year = int(credit_card.get("expiry_year", 0))
            if exp_month < 1 or exp_month > 12:
                return {"error": "Invalid credit card expiry month"}
            if exp_year < now.year or (exp_year == now.year and exp_month < now.month):
                return {"error": "Credit card has expired"}
            cvv = str(credit_card.get("cvv", ""))
            if len(cvv) < 3 or len(cvv) > 4:
                return {"error": "Invalid CVV"}

        # --- Currency consistency (Rubric 26) ---
        # Ensure ancillaries are in same currency
        ancillary_total = 0.0
        if ancillaries:
            for anc in ancillaries:
                anc_currency = anc.get("currency", currency)
                if anc_currency != currency:
                    return {"error": f"Ancillary currency '{anc_currency}' does not match booking currency '{currency}'"}
                ancillary_total += anc.get("price", 0.0) * anc.get("quantity", 1)

        # --- Create booking ---
        booking_id = self._get_next_id("BK", self.config.bookings)
        now_str = self.config.current_time

        booking = Booking(
            id=booking_id,
            status="CONFIRMED",
            offer_id=offer_id,
            journey_id=journey.id,
            travelers=traveler_objects,
            selected_seats=seats,
            selected_ancillaries=ancillaries or [],
            total_price=round(total_price + ancillary_total, 2),
            currency=currency,
            payment_status="PAID",
            ticket_delivery_method=ticket_delivery_method,
            created_at=now_str,
            confirmed_at=now_str,
        )

        self.config.bookings[booking_id] = booking

        # Reduce offer availability
        offer.availability_count = max(0, offer.availability_count - 1)
        if offer.availability_count <= 0:
            offer.status = "SOLD_OUT"

        return {
            "booking_id": booking_id,
            "status": "CONFIRMED",
            "offer_id": offer_id,
            "journey_id": journey.id,
            "travelers": [
                {
                    "id": t.id,
                    "first_name": t.first_name,
                    "last_name": t.last_name,
                    "age_category": t.age_category,
                    "railcard_code": t.railcard_code,
                }
                for t in traveler_objects
            ],
            "selected_seats": seats,
            "ancillaries": ancillaries or [],
            "total_price": booking.total_price,
            "currency": currency,
            "payment_status": "PAID",
            "ticket_delivery_method": ticket_delivery_method,
            "created_at": now_str,
            "confirmed_at": now_str,
        }

    @tool
    def get_booking(self, booking_id: str) -> dict:
        """Retrieve full details of an existing booking.

        Args:
            booking_id: Booking ID or confirmation reference.

        Returns:
            Dictionary with booking details.
        """
        booking = self._get_booking(booking_id)
        if not booking:
            return {"error": f"Booking '{booking_id}' not found"}

        offer = self._get_offer(booking.offer_id)
        journey = self._get_journey(booking.journey_id)

        return {
            "booking_id": booking.id,
            "status": booking.status,
            "offer_id": booking.offer_id,
            "journey_id": booking.journey_id,
            "travelers": [t.model_dump() for t in booking.travelers],
            "selected_seats": booking.selected_seats,
            "selected_ancillaries": booking.selected_ancillaries,
            "total_price": booking.total_price,
            "currency": booking.currency,
            "payment_status": booking.payment_status,
            "ticket_delivery_method": booking.ticket_delivery_method,
            "created_at": booking.created_at,
            "confirmed_at": booking.confirmed_at,
            "offer": offer.model_dump() if offer else None,
            "journey": {
                "id": journey.id,
                "origin": journey.origin_station_code,
                "destination": journey.destination_station_code,
                "segments": journey.segment_ids,
                "changes": journey.number_of_changes,
                "duration": journey.total_duration_minutes,
            } if journey else None,
        }

    @tool
    def list_bookings(self, status: Optional[str] = None, traveler_email: Optional[str] = None,
                       operator_code: Optional[str] = None, date_from: Optional[str] = None,
                       date_to: Optional[str] = None, page: int = 1, per_page: int = 20) -> dict:
        """List bookings with optional filters. Supports pagination.

        Args:
            status: Filter by booking status.
            traveler_email: Filter by traveler email.
            operator_code: Filter by operator.
            date_from: Booking creation date start.
            date_to: Booking creation date end.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Dictionary with paginated booking list.
        """
        per_page = min(per_page, 100)
        filtered = []

        for booking in self.config.bookings.values():
            if status and booking.status != status:
                continue
            if traveler_email:
                has_email = any(t.email == traveler_email for t in booking.travelers)
                if not has_email:
                    continue
            if operator_code:
                offer = self._get_offer(booking.offer_id)
                if not offer or offer.operator_code != operator_code:
                    continue
            if date_from:
                if booking.created_at[:10] < date_from:
                    continue
            if date_to:
                if booking.created_at[:10] > date_to:
                    continue
            filtered.append(booking)

        # Sort by created_at descending
        filtered.sort(key=lambda b: b.created_at, reverse=True)

        total = len(filtered)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = filtered[start:end]

        return {
            "total": total,
            "page": page,
            "per_page": per_page,
            "total_pages": max(1, (total + per_page - 1) // per_page),
            "results": [
                {
                    "booking_id": b.id,
                    "status": b.status,
                    "offer_id": b.offer_id,
                    "journey_id": b.journey_id,
                    "total_price": b.total_price,
                    "currency": b.currency,
                    "payment_status": b.payment_status,
                    "traveler_count": len(b.travelers),
                    "created_at": b.created_at,
                    "confirmed_at": b.confirmed_at,
                }
                for b in page_items
            ]
        }

    @tool
    def issue_tickets(self, booking_id: str, delivery_email: Optional[str] = None) -> dict:
        """Issue eTickets for a confirmed booking.

        Args:
            booking_id: Booking to ticket.
            delivery_email: Email address to send tickets.

        Returns:
            Dictionary with issued ticket information.
        """
        booking = self._get_booking(booking_id)
        if not booking:
            return {"error": f"Booking '{booking_id}' not found"}

        # Booking must be CONFIRMED (Rubric 21)
        if booking.status != "CONFIRMED":
            return {"error": f"Booking status is '{booking.status}', expected 'CONFIRMED'"}

        # Check ticketing deadline (Rubric 21)
        offer = self._get_offer(booking.offer_id)
        if offer:
            if offer.ticketing_deadline:
                now = self._now()
                deadline = self._parse_iso(offer.ticketing_deadline)
                if now > deadline:
                    return {"error": "Ticketing deadline has passed. Tickets can no longer be issued."}

        journey = self._get_journey(booking.journey_id)
        if not journey:
            return {"error": "Associated journey not found"}

        segments = self._get_segments_for_journey(journey)

        # Validate mandatory seat selection is complete (Rubric 7)
        for seg in segments:
            if seg.reservation_required:
                seg_seats = [s for s in booking.selected_seats if s.get("segment_id") == seg.id]
                if len(seg_seats) < len(booking.travelers):
                    return {"error": f"Mandatory seat reservation not complete for segment '{seg.id}'. Need {len(booking.travelers)} seats, got {len(seg_seats)}."}

        # Validate delivery email for ETICKET
        if booking.ticket_delivery_method == "ETICKET" and not delivery_email:
            # Fall back to first traveler's email
            if booking.travelers:
                delivery_email = booking.travelers[0].email
            if not delivery_email:
                return {"error": "Delivery email required for e-ticket delivery"}

        # Issue tickets
        issued_tickets = []
        for trav in booking.travelers:
            for seg in segments:
                ticket_id = self._get_next_id("TKT", self.config.tickets)
                ticket_number = f"TKT-{booking_id[:6]}-{trav.id[:6]}-{seg.id[:6]}"

                # Find assigned seat
                car_number = ""
                place_number = ""
                for seat in booking.selected_seats:
                    if seat.get("segment_id") == seg.id and seat.get("traveler_id") == trav.id:
                        car_number = str(seat.get("car_number", ""))
                        place_number = str(seat.get("place_number", ""))
                        break

                ticket = Ticket(
                    id=ticket_id,
                    booking_id=booking_id,
                    ticket_number=ticket_number,
                    status="ISSUED",
                    traveler_id=trav.id,
                    segment_ids=[seg.id],
                    fare_class_code=offer.fare_class_code if offer else "",
                    car_number=car_number,
                    place_number=place_number,
                    ticket_url=f"https://railconnect.example.com/tickets/{ticket_number}",
                    issued_at=self.config.current_time,
                )
                self.config.tickets[ticket_id] = ticket
                issued_tickets.append(ticket)

        # Update booking status
        booking.status = "TICKETED"

        return {
            "booking_id": booking_id,
            "status": "TICKETED",
            "ticket_count": len(issued_tickets),
            "tickets": [
                {
                    "ticket_id": t.id,
                    "ticket_number": t.ticket_number,
                    "traveler_id": t.traveler_id,
                    "segment_ids": t.segment_ids,
                    "car_number": t.car_number,
                    "place_number": t.place_number,
                    "status": t.status,
                    "ticket_url": t.ticket_url,
                    "issued_at": t.issued_at,
                }
                for t in issued_tickets
            ],
            "delivery_email": delivery_email or booking.travelers[0].email if booking.travelers else "",
            "delivery_method": booking.ticket_delivery_method,
        }

    @tool
    def cancel_booking(self, booking_id: str, reason: Optional[str] = None,
                        simulate: bool = False) -> dict:
        """Cancel a confirmed or ticketed booking.

        Args:
            booking_id: Booking to cancel.
            reason: Optional cancellation reason.
            simulate: If true, returns penalty estimate without cancelling.

        Returns:
            Dictionary with cancellation result and refund information.
        """
        booking = self._get_booking(booking_id)
        if not booking:
            return {"error": f"Booking '{booking_id}' not found"}

        # Check if already cancelled/refunded
        if booking.status in ["CANCELLED", "EXPIRED"]:
            return {"error": f"Booking is already in '{booking.status}' status"}

        offer = self._get_offer(booking.offer_id)
        if not offer:
            return {"error": "Associated offer not found"}

        journey = self._get_journey(booking.journey_id)
        if not journey:
            return {"error": "Associated journey not found"}

        now = self._now()
        earliest_dep = self._get_earliest_departure(journey)

        # After departure: all fares non-refundable (Rubric 14)
        if now > earliest_dep:
            refund_info = {"refund_amount": 0.0, "penalty": 100.0, "reason": "After departure - no refund"}
            if simulate:
                return {
                    "booking_id": booking_id,
                    "status": booking.status,
                    "simulated": True,
                    "refund_info": refund_info,
                    "message": "No refund available - journey has already departed"
                }
            # Actually cancel with no refund
            booking.status = "CANCELLED"
            booking.payment_status = "REFUNDED" if refund_info["refund_amount"] > 0 else "UNPAID"
            # Void tickets
            for ticket in self._get_tickets_for_booking(booking_id):
                ticket.status = "VOIDED"
            return {
                "booking_id": booking_id,
                "status": "CANCELLED",
                "refund_amount": 0.0,
                "penalty": 100.0,
                "reason": "After departure - no refund",
                "payment_status": booking.payment_status,
            }

        # DB digital tickets: full refund within 3 hours (Rubric 13)
        operator = self._get_operator(offer.operator_code)
        is_db = operator and ("DB" in operator.code.upper() or operator.code.upper() == "9B" or
                              "DEUTSCHE" in operator.name.upper() or "DB" in operator.name.upper())

        if is_db and booking.created_at:
            created = self._parse_iso(booking.created_at)
            hours_since_creation = (now - created).total_seconds() / 3600.0
            if hours_since_creation <= 3:
                refund_info = {
                    "refund_amount": booking.total_price,
                    "penalty": 0.0,
                    "reason": "DB 3-hour cancellation window - full refund"
                }
                if simulate:
                    return {
                        "booking_id": booking_id,
                        "status": booking.status,
                        "simulated": True,
                        "refund_info": refund_info,
                        "message": "DB 3-hour window applies - full refund available"
                    }
                booking.status = "CANCELLED"
                booking.payment_status = "REFUNDED"
                for ticket in self._get_tickets_for_booking(booking_id):
                    ticket.status = "REFUNDED"
                return {
                    "booking_id": booking_id,
                    "status": "CANCELLED",
                    "refund_amount": booking.total_price,
                    "penalty": 0.0,
                    "reason": "DB 3-hour cancellation window - full refund",
                    "payment_status": "REFUNDED",
                }

        # Check ticket status for refund eligibility (Rubric 20)
        tickets = self._get_tickets_for_booking(booking_id)
        for ticket in tickets:
            if ticket.status not in ["ISSUED", "VOIDED"]:
                return {"error": f"Ticket '{ticket.id}' has status '{ticket.status}', expected 'ISSUED'"}

        # Compute refund based on fare class rules
        refund_info = self._compute_refund_for_cancellation(booking)

        if simulate:
            return {
                "booking_id": booking_id,
                "status": booking.status,
                "simulated": True,
                "refund_info": refund_info,
                "message": f"Simulated cancellation: {refund_info['reason']}"
            }

        # Execute cancellation
        booking.status = "CANCELLED"
        if refund_info["refund_amount"] > 0:
            booking.payment_status = "REFUNDED"
        else:
            booking.payment_status = "UNPAID"

        # Update tickets
        for ticket in tickets:
            if ticket.status == "ISSUED":
                ticket.status = "REFUNDED" if refund_info["refund_amount"] > 0 else "VOIDED"

        return {
            "booking_id": booking_id,
            "status": "CANCELLED",
            "refund_amount": refund_info["refund_amount"],
            "penalty": refund_info["penalty"],
            "reason": refund_info["reason"],
            "payment_status": booking.payment_status,
        }

    @tool
    def change_booking(self, booking_id: str, new_offer_id: str,
                        new_seats: Optional[List[dict]] = None,
                        reason: Optional[str] = None) -> dict:
        """Modify an existing booking by changing date, time, or seats.

        Args:
            booking_id: Booking to change.
            new_offer_id: New offer for the same route.
            new_seats: Optional new seat selections.
            reason: Reason for change.

        Returns:
            Dictionary with change result.
        """
        booking = self._get_booking(booking_id)
        if not booking:
            return {"error": f"Booking '{booking_id}' not found"}

        # Check booking status
        if booking.status not in ["CONFIRMED", "AMENDED"]:
            return {"error": f"Booking status is '{booking.status}', cannot be changed"}

        # Get original offer and journey
        original_offer = self._get_offer(booking.offer_id)
        if not original_offer:
            return {"error": "Original offer not found"}

        original_journey = self._get_journey(booking.journey_id)
        if not original_journey:
            return {"error": "Original journey not found"}

        # Check if tickets have been issued (Rubric 29)
        tickets = self._get_tickets_for_booking(booking_id)
        has_issued_tickets = any(t.status == "ISSUED" for t in tickets)

        # Get new offer
        new_offer = self._get_offer(new_offer_id)
        if not new_offer:
            return {"error": f"New offer '{new_offer_id}' not found"}

        # Validate new offer not expired
        now = self._now()
        new_expires = self._parse_iso(new_offer.expires_at)
        if now > new_expires:
            return {"error": "New offer has expired"}

        new_journey = self._get_journey(new_offer.journey_id)
        if not new_journey or not new_journey.active:
            return {"error": "New journey not found or not active"}

        # Check same origin/destination
        if original_journey.origin_station_code != new_journey.origin_station_code:
            return {"error": "Cannot change origin station"}
        if original_journey.destination_station_code != new_journey.destination_station_code:
            return {"error": "Cannot change destination station"}

        # Check operator is the same
        if original_offer.operator_code != new_offer.operator_code:
            return {"error": "Cannot change operator"}

        # Check fare class allows changes (Rubric 19)
        fare_class = self._get_fare_class(original_offer.fare_class_code)
        if fare_class and not fare_class.change_allowed:
            return {"error": f"Fare class '{fare_class.code}' does not allow changes"}

        if fare_class and fare_class.change_fee_type == "NOT_ALLOWED":
            return {"error": f"Fare class '{fare_class.code}' does not permit changes"}

        # After ticketing, non-flexible fares cannot change traveler names (Rubric 29)
        if has_issued_tickets and fare_class and not fare_class.change_allowed:
            return {"error": "Tickets have been issued and fare class does not allow changes"}

        # Check change deadline - must be at least 1 hour before departure (Rubric 19)
        earliest_dep = self._get_earliest_departure(original_journey)
        if now > earliest_dep:
            return {"error": "Cannot change booking after departure"}
        if earliest_dep - now < timedelta(hours=1):
            return {"error": "Changes must be made at least 1 hour before departure"}

        # Validate new offer currency matches booking currency (Rubric 26)
        if new_offer.currency != booking.currency:
            return {"error": f"New offer currency '{new_offer.currency}' does not match booking currency '{booking.currency}'"}

        # Calculate price difference
        old_price = booking.total_price
        new_price = new_offer.total_price

        # Apply change fees
        change_fee = 0.0
        if fare_class:
            if fare_class.change_fee_type == "FIXED_FEE":
                change_fee = fare_class.change_fee_value
            elif fare_class.change_fee_type == "PERCENTAGE_FEE":
                change_fee = round(new_price * (fare_class.change_fee_value / 100.0), 2)

        additional_charge = max(0.0, new_price + change_fee - old_price)
        refund_amount = max(0.0, old_price - new_price - change_fee)

        # Validate seat selections if provided
        if new_seats:
            # Similar validation as create_booking for seats
            new_segments = self._get_segments_for_journey(new_journey)
            seg_assignments = {}
            for seat in new_seats:
                seg_id = seat.get("segment_id", "")
                trav_id = seat.get("traveler_id", "")
                car_num = str(seat.get("car_number", ""))
                place_num = str(seat.get("place_number", ""))
                if seg_id not in seg_assignments:
                    seg_assignments[seg_id] = []
                seg_assignments[seg_id].append((trav_id, car_num, place_num))

            for seg in new_segments:
                if seg.reservation_required:
                    seg_seats = seg_assignments.get(seg.id, [])
                    if len(seg_seats) < len(booking.travelers):
                        return {"error": f"Mandatory seat reservation not complete for segment '{seg.id}' with new seats"}

                # Check seat availability
                for trav_id, car_num, place_num in seg_assignments.get(seg.id, []):
                    if not self._check_seat_available(seg.id, car_num, place_num):
                        return {"error": f"Seat {car_num}/{place_num} on segment '{seg.id}' not available"}

            # Check no duplicates
            for seg_id, assignments in seg_assignments.items():
                seat_tuples = [(car, place) for _, car, place in assignments]
                if len(seat_tuples) != len(set(seat_tuples)):
                    return {"error": f"Duplicate seat assignments on segment '{seg_id}'"}

        # Execute change
        booking.status = "AMENDED"
        booking.offer_id = new_offer_id
        booking.journey_id = new_offer.journey_id
        if new_seats:
            booking.selected_seats = new_seats
        booking.total_price = new_price + change_fee

        # Update tickets if issued
        if has_issued_tickets:
            for ticket in tickets:
                ticket.status = "EXCHANGED"

        return {
            "booking_id": booking_id,
            "status": "AMENDED",
            "old_offer_id": original_offer.id,
            "new_offer_id": new_offer_id,
            "old_price": old_price,
            "new_price": new_price,
            "change_fee": change_fee,
            "additional_charge": additional_charge,
            "refund_amount": refund_amount,
            "currency": booking.currency,
            "reason": reason or "",
        }

    @tool
    def modify_ancillaries(self, booking_id: str, ancillaries: List[dict]) -> dict:
        """Add or remove ancillaries on an existing booking.

        Args:
            booking_id: Booking to modify.
            ancillaries: Array of {type, quantity, operation: ADD/REMOVE/SET}.

        Returns:
            Dictionary with updated ancillaries and pricing.
        """
        booking = self._get_booking(booking_id)
        if not booking:
            return {"error": f"Booking '{booking_id}' not found"}

        if booking.status not in ["CONFIRMED", "AMENDED", "TICKETED"]:
            return {"error": f"Cannot modify ancillaries for booking in '{booking.status}' status"}

        current_ancillaries = list(booking.selected_ancillaries)
        price_delta = 0.0
        ancillary_prices = {
            "bicycle": 10.0,
            "pet": 15.0,
            "extra_baggage": 8.0,
            "meal": 12.0,
            "wifi": 5.0,
        }

        for anc in ancillaries:
            anc_type = anc.get("type", "")
            operation = anc.get("operation", "ADD").upper()
            quantity = anc.get("quantity", 1)
            price = anc.get("price", ancillary_prices.get(anc_type, 0.0))

            if operation == "ADD":
                # Check currency consistency (Rubric 26)
                anc_currency = anc.get("currency", booking.currency)
                if anc_currency != booking.currency:
                    return {"error": f"Ancillary currency '{anc_currency}' does not match booking currency '{booking.currency}'"}

                current_ancillaries.append({
                    "type": anc_type,
                    "quantity": quantity,
                    "price": price,
                    "currency": booking.currency,
                })
                price_delta += price * quantity

            elif operation == "REMOVE":
                removed = False
                for i, ca in enumerate(current_ancillaries):
                    if ca.get("type") == anc_type:
                        price_delta -= ca.get("price", 0) * min(quantity, ca.get("quantity", 1))
                        if quantity >= ca.get("quantity", 1):
                            current_ancillaries.pop(i)
                        else:
                            ca["quantity"] = ca.get("quantity", 1) - quantity
                        removed = True
                        break
                if not removed:
                    return {"error": f"Ancillary '{anc_type}' not found on booking"}

            elif operation == "SET":
                # Replace all ancillaries of this type
                current_ancillaries = [ca for ca in current_ancillaries if ca.get("type") != anc_type]
                anc_currency = anc.get("currency", booking.currency)
                if anc_currency != booking.currency:
                    return {"error": f"Ancillary currency '{anc_currency}' does not match booking currency '{booking.currency}'"}
                current_ancillaries.append({
                    "type": anc_type,
                    "quantity": quantity,
                    "price": price,
                    "currency": booking.currency,
                })
                price_delta = price * quantity

        booking.selected_ancillaries = current_ancillaries
        booking.total_price = round(max(0, booking.total_price + price_delta), 2)

        return {
            "booking_id": booking_id,
            "status": booking.status,
            "ancillaries": current_ancillaries,
            "total_price": booking.total_price,
            "currency": booking.currency,
            "price_delta": round(price_delta, 2),
        }

    @tool
    def generate_voucher(self, booking_id: str, format: str = "JSON") -> dict:
        """Generate a travel itinerary/voucher document for a confirmed booking.

        Args:
            booking_id: Booking to generate voucher for.
            format: JSON or PDF.

        Returns:
            Dictionary with voucher content.
        """
        booking = self._get_booking(booking_id)
        if not booking:
            return {"error": f"Booking '{booking_id}' not found"}

        if booking.status in ["PENDING", "EXPIRED"]:
            return {"error": f"Cannot generate voucher for booking in '{booking.status}' status"}

        offer = self._get_offer(booking.offer_id)
        journey = self._get_journey(booking.journey_id)
        segments = self._get_segments_for_journey(journey) if journey else []

        voucher = {
            "voucher_id": f"VCH-{booking_id}",
            "booking_id": booking_id,
            "status": booking.status,
            "generated_at": self.config.current_time,
            "format": format,
            "journey": {
                "origin": journey.origin_station_code if journey else "",
                "destination": journey.destination_station_code if journey else "",
                "changes": journey.number_of_changes if journey else 0,
                "total_duration_minutes": journey.total_duration_minutes if journey else 0,
                "segments": [
                    {
                        "train": self._get_train(s.train_id).name if self._get_train(s.train_id) else "",
                        "train_number": self._get_train(s.train_id).train_number if self._get_train(s.train_id) else "",
                        "origin": s.origin_station_code,
                        "destination": s.destination_station_code,
                        "departure": s.departure_date_time,
                        "arrival": s.arrival_date_time,
                        "duration_minutes": s.duration_minutes,
                    }
                    for s in segments
                ] if segments else []
            },
            "travelers": [
                {
                    "name": f"{t.first_name} {t.last_name}",
                    "age_category": t.age_category,
                    "railcard": t.railcard_code or None,
                }
                for t in booking.travelers
            ],
            "seats": booking.selected_seats,
            "ancillaries": booking.selected_ancillaries,
            "pricing": {
                "total_price": booking.total_price,
                "currency": booking.currency,
                "payment_status": booking.payment_status,
            },
            "ticket_delivery": booking.ticket_delivery_method,
            "qr_code_ref": f"QR-{booking_id[:8]}",
        }

        if format == "PDF":
            voucher["content_type"] = "application/pdf"
            voucher["download_url"] = f"https://railconnect.example.com/vouchers/{booking_id}.pdf"

        return voucher


TOOL_CLASS = RailConnect
