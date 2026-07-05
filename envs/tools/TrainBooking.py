from typing import Dict, List, Optional, Any
from uuid import uuid4
from datetime import datetime, timedelta, timezone
from pydantic import BaseModel, Field, field_validator, model_validator
from enum import Enum

from src.utils.decorator import tool


# =============================================================================
# Database Schema
# =============================================================================

class Station(BaseModel):
    """A railway station or city-level location."""
    code: str = Field(..., pattern=r"^\d{7}$", description="7-digit UIC station code")
    name: str = Field(..., description="Human-readable station name")
    city_name: str = Field(..., description="City name")
    country_code: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country code")
    is_city: bool = Field(default=False, description="Whether this is a city-level location")
    timezone: str = Field(default="Europe/Paris", description="IANA timezone ID")
    latitude: float = Field(default=0.0, ge=-90.0, le=90.0, description="Geographic latitude")
    longitude: float = Field(default=0.0, ge=-180.0, le=180.0, description="Geographic longitude")
    address: str = Field(default="", description="Street address")
    eva_number: str = Field(default="", description="DB EVA number")
    sncf_code: str = Field(default="", description="SNCF code with checksum")


class Operator(BaseModel):
    """A rail operating company."""
    code: str = Field(..., description="Operator identifier (e.g., SNCF, DB)")
    name: str = Field(..., description="Full operating company name")
    country_code: str = Field(..., pattern=r"^[A-Z]{2}$", description="Home country")
    gds_code: str = Field(default="", description="Sabre IATA vendor code")


class ServiceBrand(BaseModel):
    """A branded train service (e.g., TGV INOUI, ICE, Eurostar)."""
    code: str = Field(..., description="Service brand code")
    name: str = Field(..., description="Brand name")
    operator_code: str = Field(..., description="References Operator.code")


class RailSegment(BaseModel):
    """A single train leg between two stations."""
    id: str = Field(default_factory=lambda: str(uuid4()), description="Unique UUID")
    train_number: str = Field(..., description="Train number")
    service_brand_code: str = Field(..., description="References ServiceBrand.code")
    operator_code: str = Field(..., description="References Operator.code")
    origin_station_code: str = Field(..., description="Departure station code")
    destination_station_code: str = Field(..., description="Arrival station code")
    departure_datetime: str = Field(..., description="ISO 8601 local departure time")
    arrival_datetime: str = Field(..., description="ISO 8601 local arrival time")
    duration_minutes: int = Field(..., ge=1, description="Journey duration in minutes")
    co2_emission_kg: float = Field(default=0.0, ge=0.0, description="CO2 emission in kg")
    amenities: List[str] = Field(default_factory=list, description="Onboard amenity codes")
    bicycles_allowed: bool = Field(default=False, description="Whether bicycles are allowed")
    dogs_allowed: bool = Field(default=False, description="Whether dogs are allowed")
    used: bool = Field(default=False, description="Whether this segment has been used (travelled)")


class RailJourney(BaseModel):
    """A complete journey from origin to destination, possibly with transfers."""
    id: str = Field(default_factory=lambda: str(uuid4()), description="Unique UUID")
    status: str = Field(default="LOADING", pattern=r"^(LOADING|SUCCESS|ERROR)$", description="LOADING, SUCCESS, ERROR")
    origin_station_code: str = Field(..., description="Origin of first segment")
    destination_station_code: str = Field(..., description="Final destination")
    departure_datetime: str = Field(..., description="Departure time of first segment")
    arrival_datetime: str = Field(..., description="Arrival time of last segment")
    total_duration_minutes: int = Field(..., ge=1, description="Total journey time including transfers")
    transfers_count: int = Field(..., ge=0, le=5, description="Number of train changes (0-5)")
    segments: List[RailSegment] = Field(default_factory=list, description="Ordered list of RailSegments")
    journey_type: str = Field(default="SMART", pattern=r"^(SMART|NON_STOP|BLUEPRINT)$", description="SMART, NON_STOP, BLUEPRINT")


class FareType(BaseModel):
    """A fare class defining pricing, refund, and exchange rules."""
    code: str = Field(..., description="Operator-specific fare code")
    name: str = Field(..., description="Display name")
    operator_code: str = Field(..., description="References Operator.code")
    service_class: str = Field(..., pattern=r"^(FIRST|SECOND|BUSINESS)$", description="FIRST, SECOND, BUSINESS")
    is_refundable: bool = Field(default=False, description="Whether full refund is possible")
    is_exchangeable: bool = Field(default=False, description="Whether exchange is possible")
    refund_penalty_percent: float = Field(default=0.0, ge=0.0, le=100.0, description="Percentage penalty for refund")
    exchange_penalty_percent: float = Field(default=0.0, ge=0.0, le=100.0, description="Percentage penalty for exchange")
    max_exchanges: int = Field(default=0, ge=0, le=2, description="Number of exchanges allowed")
    instant_cancel_minutes: int = Field(default=0, ge=0, description="Minutes for no-fee cancellation")


class DiscountCard(BaseModel):
    """A discount card (e.g., BahnCard, Carte Avantage)."""
    code: str = Field(..., description="Card code")
    name: str = Field(..., description="Display name")
    operator_code: Optional[str] = Field(default=None, description="Issuing operator (null = multi-operator)")
    discount_percent: float = Field(..., ge=0.0, le=100.0, description="Typical discount percentage")
    min_age: Optional[int] = Field(default=None, ge=0, description="Minimum age eligibility")
    max_age: Optional[int] = Field(default=None, ge=0, description="Maximum age eligibility")
    country_code: str = Field(default="", pattern=r"^[A-Z]{2}$", description="Country of issuance")


class Accommodation(BaseModel):
    """A night train accommodation type."""
    type: str = Field(
        ...,
        pattern=r"^(SEAT|RECLINING|COUCHETTE_4|COUCHETTE_6|SLEEPER_1|SLEEPER_2|SLEEPER_3|DELUXE_SLEEPER)$",
        description="Accommodation type"
    )
    description: str = Field(default="", description="Human-readable description")
    max_occupancy: int = Field(..., ge=1, le=6, description="Maximum passengers per compartment")
    has_washbasin: bool = Field(default=False, description="Private washbasin")
    has_shower: bool = Field(default=False, description="Private shower")
    bed_linen_included: bool = Field(default=False, description="Bed linen and towel provided")
    is_private: bool = Field(default=False, description="Private (not shared) compartment")


class Offer(BaseModel):
    """A bookable fare offer for one or more segments."""
    id: str = Field(default_factory=lambda: str(uuid4()), description="Unique UUID")
    segment_ids: List[str] = Field(default_factory=list, description="References RailSegment.id")
    fare_type_code: str = Field(..., description="References FareType.code")
    accommodation_type: Optional[str] = Field(default=None, description="Accommodation type (null = seat)")
    price_amount: int = Field(..., ge=0, description="Price in cents")
    price_currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$", description="ISO 4217 currency")
    is_reservation_required: bool = Field(default=False, description="Seat/berth reservation mandatory")
    reservation_price: int = Field(default=0, ge=0, description="Reservation fee in cents")
    flexibility_level: int = Field(default=1, ge=1, le=5, description="1=non-refundable, 5=fully flexible")
    available_quantity: int = Field(default=1, ge=0, description="Number of bookable seats")
    is_expired: bool = Field(default=False, description="Offer expired")
    expires_at: str = Field(
        default_factory=lambda: (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(),
        description="Expiration timestamp (defaults to 30 minutes after creation)"
    )
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat(), description="Creation timestamp")


class Ancillary(BaseModel):
    """An ancillary service that can be added to a booking."""
    code: str = Field(..., description="Ancillary code")
    name: str = Field(..., description="Display name")
    type: str = Field(
        ...,
        pattern=r"^(LUGGAGE|MEAL|INSURANCE|BIKE|PET|ENTERTAINMENT|LOUNGE)$",
        description="Ancillary type"
    )
    price_amount: int = Field(..., ge=0, description="Price in cents")
    price_currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$", description="ISO 4217 currency")
    description: str = Field(default="", description="Description")
    max_quantity: int = Field(default=1, ge=1, description="Max units per passenger")
    segment_id: Optional[str] = Field(default=None, description="RailSegment.id if segment-specific")


class Passenger(BaseModel):
    """A passenger travelling on a booking or order."""
    id: str = Field(default_factory=lambda: str(uuid4()), description="Unique UUID")
    type: str = Field(..., pattern=r"^(ADULT|CHILD|INFANT|YOUTH|SENIOR)$", description="Passenger type")
    title: Optional[str] = Field(default=None, pattern=r"^(MR|MS|MRS|MISS|DR)$", description="MR, MS, MRS, MISS, DR")
    first_name: str = Field(..., min_length=1, description="Given name")
    last_name: str = Field(..., min_length=1, description="Surname")
    date_of_birth: Optional[str] = Field(default=None, description="ISO 8601 date")
    nationality: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$", description="ISO country code")
    country_residence: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$", description="Country of residence")
    email: Optional[str] = Field(default=None, description="Contact email")
    phone: Optional[str] = Field(default=None, description="Contact phone")
    passport_number: Optional[str] = Field(default=None, description="Passport/ID number")
    discount_card_code: Optional[str] = Field(default=None, description="Applied discount card")
    discount_card_number: Optional[str] = Field(default=None, description="Card number")
    is_contact_person: bool = Field(default=False, description="Is the booking contact")
    has_rail_pass: bool = Field(default=False, description="Whether the passenger holds a Eurail/Interrail pass")

    @field_validator('type')
    @classmethod
    def validate_passenger_type(cls, v):
        """Basic validation; age-based validation done at booking time."""
        return v

    @field_validator('discount_card_number')
    @classmethod
    def validate_discount_card_number(cls, v):
        """Validate discount card number format: 6-20 alphanumeric characters."""
        if v is not None:
            import re
            if not re.match(r'^[A-Za-z0-9]{6,20}$', v):
                raise ValueError('discount_card_number must be 6-20 alphanumeric characters')
        return v


class Booking(BaseModel):
    """A temporary booking holding offers and passenger info."""
    id: str = Field(default_factory=lambda: str(uuid4()), description="Unique UUID")
    status: str = Field(default="PENDING", pattern=r"^(PENDING|CONFIRMED|EXPIRED|CANCELLED)$", description="Booking status")
    offer_ids: List[str] = Field(default_factory=list, description="References Offer.id")
    passengers: List[Passenger] = Field(default_factory=list, description="List of Passenger objects")
    total_price_amount: int = Field(default=0, ge=0, description="Total price in cents")
    total_price_currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$", description="Currency")
    ticketing_fee_amount: int = Field(default=0, ge=0, description="Service fee in cents")
    terms_and_conditions: List[str] = Field(default_factory=list, description="T&C lines")
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat(), description="Creation timestamp")
    expires_at: str = Field(..., description="Expiration timestamp")
    required_fields: List[str] = Field(default_factory=list, description="Required passenger fields for ticketing")
    seat_preferences: List[dict] = Field(default_factory=list, description="Selected seat preferences")
    ancillaries: List[Ancillary] = Field(default_factory=list, description="Added ancillaries")
    gift_card_code: Optional[str] = Field(default=None, description="Applied gift card")
    gift_card_discount: int = Field(default=0, ge=0, description="Gift card discount in cents")
    exchange_count_map: Dict[str, int] = Field(default_factory=dict, description="Offer ID -> exchange count")


class Ticket(BaseModel):
    """An issued ticket for a passenger on one or more segments."""
    id: str = Field(default_factory=lambda: str(uuid4()), description="Unique UUID")
    order_id: str = Field(..., description="References Order.id")
    passenger_id: str = Field(..., description="References Passenger.id")
    segment_ids: List[str] = Field(default_factory=list, description="References RailSegment.id")
    type: str = Field(..., pattern=r"^(PDF_TICKET|QR_CODE|COLLECTION_CODE|MOBILE_PASS)$", description="Ticket type")
    download_url: Optional[str] = Field(default=None, description="URL to download PDF")
    qr_data: Optional[str] = Field(default=None, description="QR code payload")
    collection_code: Optional[str] = Field(default=None, description="Code to collect at kiosk")
    issued_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat(), description="Issuance timestamp")
    seat_assignments: List[dict] = Field(default_factory=list, description="Seat/berth assignments")


class Order(BaseModel):
    """A confirmed order with issued or pre-booked tickets."""
    id: str = Field(default_factory=lambda: str(uuid4()), description="Unique UUID")
    booking_id: str = Field(..., description="References Booking.id")
    status: str = Field(
        default="PREBOOKED",
        pattern=r"^(PREBOOKED|TICKETED|PARTIALLY_REFUNDED|REFUNDED|CANCELLED)$",
        description="Order status"
    )
    reference: str = Field(default="", description="Customer-facing booking reference")
    total_price_amount: int = Field(default=0, ge=0, description="Final charged amount in cents")
    total_price_currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$", description="Currency")
    tickets: List[Ticket] = Field(default_factory=list, description="Issued Ticket objects")
    passengers: List[Passenger] = Field(default_factory=list, description="Final passenger details")
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat(), description="Creation timestamp")
    finalized_at: Optional[str] = Field(default=None, description="Ticket issuance timestamp")
    refund_amount: int = Field(default=0, ge=0, description="Refunded amount in cents")
    refunded_offer_ids: List[str] = Field(default_factory=list, description="Offer IDs that were refunded")
    exchange_count_map: Dict[str, int] = Field(default_factory=dict, description="Offer ID -> exchange count")


class RailPassProduct(BaseModel):
    """A Eurail/Interrail pass product."""
    id: str = Field(default_factory=lambda: str(uuid4()), description="Unique UUID")
    type: str = Field(..., pattern=r"^(GLOBAL|ONE_COUNTRY)$", description="GLOBAL, ONE_COUNTRY")
    name: str = Field(..., description="Product name")
    service_class: str = Field(default="SECOND", pattern=r"^(FIRST|SECOND)$", description="FIRST, SECOND")
    country_code: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$", description="For ONE_COUNTRY passes")
    travel_day_count: int = Field(..., ge=1, le=15, description="Number of travel days")
    validity_days: int = Field(..., ge=1, le=120, description="Days from activation")
    price_amount: int = Field(..., ge=0, description="Price in cents")
    price_currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$", description="Currency")
    is_refundable: bool = Field(default=True, description="Refundable if unused")
    youth_discount_percent: float = Field(default=0.0, ge=0.0, le=100.0, description="Youth discount percentage")
    senior_discount_percent: float = Field(default=0.0, ge=0.0, le=100.0, description="Senior discount percentage")
    child_free: bool = Field(default=True, description="Children 4-11 travel free")


class TrainScenario(BaseModel):
    """Top-level scenario model holding the complete train booking state."""
    current_time: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="Current time as ISO-8601 string"
    )
    stations: Dict[str, Station] = Field(default_factory=dict, description="Stations by UIC code")
    operators: Dict[str, Operator] = Field(default_factory=dict, description="Operators by code")
    service_brands: Dict[str, ServiceBrand] = Field(default_factory=dict, description="Service brands by code")
    rail_segments: Dict[str, RailSegment] = Field(default_factory=dict, description="Rail segments by ID")
    rail_journeys: Dict[str, RailJourney] = Field(default_factory=dict, description="Rail journeys by ID")
    fare_types: Dict[str, FareType] = Field(default_factory=dict, description="Fare types by code")
    discount_cards: Dict[str, DiscountCard] = Field(default_factory=dict, description="Discount cards by code")
    accommodations: Dict[str, Accommodation] = Field(default_factory=dict, description="Accommodations by type")
    offers: Dict[str, Offer] = Field(default_factory=dict, description="Offers by ID")
    ancillaries: Dict[str, Ancillary] = Field(default_factory=dict, description="Ancillaries by code")
    passengers: Dict[str, Passenger] = Field(default_factory=dict, description="Passengers by ID")
    bookings: Dict[str, Booking] = Field(default_factory=dict, description="Bookings by ID")
    orders: Dict[str, Order] = Field(default_factory=dict, description="Orders by ID")
    tickets: Dict[str, Ticket] = Field(default_factory=dict, description="Tickets by ID")
    rail_pass_products: Dict[str, RailPassProduct] = Field(default_factory=dict, description="Rail pass products by ID")
    seat_maps: Dict[str, dict] = Field(default_factory=dict, description="Seat maps keyed by offer_id+segment_id")


DATABASE_SCHEMA = [
    Station, Operator, ServiceBrand, RailSegment, RailJourney,
    FareType, DiscountCard, Accommodation, Offer, Ancillary,
    Passenger, Booking, Order, Ticket, RailPassProduct, TrainScenario
]


# =============================================================================
# Environment Class
# =============================================================================

class TrainBooking:
    """European rail ticket booking system supporting multi-operator journeys,
    fare types, discount cards, seat/berth reservations, rail passes, and
    after-sales management."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TrainScenario(**config)

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _parse_time(self, ts: str) -> datetime:
        return datetime.fromisoformat(ts)

    def _is_expired(self, offer: Offer) -> bool:
        return self._parse_time(self._now()) >= self._parse_time(offer.expires_at)

    def _get_operator_for_brand(self, brand_code: str) -> Optional[str]:
        brand = self.config.service_brands.get(brand_code)
        return brand.operator_code if brand else None

    def _get_segment_operator(self, segment_id: str) -> Optional[str]:
        seg = self.config.rail_segments.get(segment_id)
        return seg.operator_code if seg else None

    def _age_from_dob(self, dob: Optional[str]) -> Optional[int]:
        """Calculate approximate age from date of birth."""
        if not dob:
            return None
        try:
            born = datetime.fromisoformat(dob).date()
            now = self._parse_time(self._now()).date()
            return now.year - born.year - ((now.month, now.day) < (born.month, born.day))
        except (ValueError, TypeError):
            return None

    def _get_passenger_age(self, passenger: Passenger) -> Optional[int]:
        if passenger.date_of_birth:
            return self._age_from_dob(passenger.date_of_birth)
        # Fall back to type-based age
        age_map = {"INFANT": 2, "CHILD": 7, "YOUTH": 20, "ADULT": 30, "SENIOR": 65}
        return age_map.get(passenger.type, 30)

    def _validate_passenger_type_age(self, ptype: str, age: Optional[int]) -> bool:
        """Validate passenger type is consistent with age."""
        if age is None:
            return True
        ranges = {
            "INFANT": (0, 3),
            "CHILD": (4, 11),
            "YOUTH": (12, 27),
            "ADULT": (12, 150),
            "SENIOR": (60, 150),
        }
        lo, hi = ranges.get(ptype, (0, 150))
        return lo <= age <= hi

    def _station_distance(self, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        """Approximate distance in km using the equirectangular approximation."""
        from math import radians, cos, sqrt
        lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        x = dlon * cos((lat1 + lat2) / 2)
        return sqrt(x * x + dlat * dlat) * 6371.0

    def _get_offer_fare_type(self, offer: Offer) -> Optional[FareType]:
        return self.config.fare_types.get(offer.fare_type_code)

    def _check_discount_card_valid(self, card: DiscountCard, passenger: Passenger, segment_operator: str) -> bool:
        """Check if a discount card is valid for the given passenger and operator."""
        age = self._get_passenger_age(passenger)
        if card.min_age is not None and (age is None or age < card.min_age):
            return False
        if card.max_age is not None and (age is None or age > card.max_age):
            return False
        # If the card has an operator, it only applies to that operator's segments
        if card.operator_code is not None and card.operator_code != segment_operator:
            return False
        return True

    def _calculate_offer_price_with_discounts(self, offer: Offer, passengers: List[Passenger]) -> int:
        """Calculate the total price for an offer across all passengers, applying discount cards per segment."""
        total = 0
        fare = self._get_offer_fare_type(offer)
        for p in passengers:
            if p.type == "INFANT":
                continue
            # Split price across segments so discount applies only to matching operator segments
            num_segments = len(offer.segment_ids) if offer.segment_ids else 1
            per_segment_price = offer.price_amount // num_segments
            remainder = offer.price_amount % num_segments

            total_price_for_passenger = 0
            for i, sid in enumerate(offer.segment_ids or [None]):
                seg_price = per_segment_price + (1 if i < remainder else 0)
                if p.discount_card_code and sid:
                    card = self.config.discount_cards.get(p.discount_card_code)
                    if card:
                        seg_operator = self._get_segment_operator(sid)
                        if self._check_discount_card_valid(card, p, seg_operator):
                            seg_price = int(seg_price * (100 - card.discount_percent) / 100)
                total_price_for_passenger += seg_price
            total += total_price_for_passenger
        return total

    def _generate_reference(self) -> str:
        import random
        import string
        return ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))

    def _ensure_passenger_required_fields(self, passenger: Passenger, booking: Booking) -> List[str]:
        """Check which required fields are missing for a passenger."""
        missing = []
        for req in booking.required_fields:
            if req == "passport_number" and not passenger.passport_number:
                missing.append(req)
            elif req == "email" and not passenger.email:
                missing.append(req)
            elif req == "phone" and not passenger.phone:
                missing.append(req)
            elif req == "date_of_birth" and not passenger.date_of_birth:
                missing.append(req)
        return missing

    # -------------------------------------------------------------------------
    # Tools
    # -------------------------------------------------------------------------

    @tool
    def search_stations(
        self,
        query: Optional[str] = None,
        country_code: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        max_results: int = 20
    ) -> List[dict]:
        """Search available stations by name, city, country, or coordinates.

        Args:
            query: Search by name/address.
            country_code: Filter by ISO country code.
            latitude: Search near this latitude (requires longitude).
            longitude: Search near this longitude (requires latitude).
            max_results: Max results (1-100).

        Returns:
            List of matching Station objects sorted by relevance.
        """
        max_results = max(1, min(100, max_results))
        results = list(self.config.stations.values())

        if country_code:
            results = [s for s in results if s.country_code == country_code]

        if query:
            q = query.lower()
            results = [
                s for s in results
                if q in s.name.lower() or q in s.city_name.lower() or q in s.address.lower()
            ]

        # If coordinates given, sort by distance
        if latitude is not None and longitude is not None:
            results.sort(key=lambda s: self._station_distance(latitude, longitude, s.latitude, s.longitude))
        else:
            # Sort by name relevance (exact matches first)
            if query:
                q = query.lower()
                results.sort(key=lambda s: (
                    0 if s.name.lower() == q else (1 if s.name.lower().startswith(q) else 2),
                    s.name
                ))

        return [s.model_dump() for s in results[:max_results]]

    @tool
    def search_journeys(
        self,
        origin_station_code: Optional[str] = None,
        destination_station_code: Optional[str] = None,
        departure_date: Optional[str] = None,
        departure_time: Optional[str] = None,
        passengers: List[dict] = None,
        journey_type: str = "SMART",
        via_station_codes: List[str] = None,
        max_transfers: int = 3,
        bicycles: bool = False,
        dogs: bool = False,
        currency: str = "EUR",
        max_results: int = 10
    ) -> List[dict]:
        """Search available train journeys between two locations on a given date.

        Args:
            origin_station_code: Departure station code.
            destination_station_code: Arrival station code.
            departure_date: ISO 8601 date (YYYY-MM-DD).
            departure_time: Preferred departure time (HH:MM).
            passengers: Passenger types: each dict with type.
            journey_type: SMART, NON_STOP, BLUEPRINT.
            via_station_codes: Stopover station codes.
            max_transfers: Maximum train changes (0-5).
            bicycles: Filter to journeys allowing bicycles.
            dogs: Filter to journeys allowing dogs.
            currency: ISO 4217 currency for prices.
            max_results: Max journeys returned (1-50).

        Returns:
            List of RailJourney objects with segments, availability, and (if bicycles=True) bicycle ancillaries per segment.
        """
        max_results = max(1, min(50, max_results))
        max_transfers = max(0, min(5, max_transfers))

        # Rubric 27: Reject dates more than 12 months ahead
        if departure_date:
            try:
                dep_dt = datetime.fromisoformat(departure_date)
                now = self._parse_time(self._now())
                # Make departure date timezone-aware if now is timezone-aware
                if now.tzinfo is not None and dep_dt.tzinfo is None:
                    dep_dt = dep_dt.replace(tzinfo=timezone.utc)
                max_future = now.replace(year=now.year + 1)
                if dep_dt > max_future:
                    return [{"error": f"Departure date {departure_date} is more than 12 months ahead"}]
            except (ValueError, TypeError):
                return [{"error": f"Invalid departure date: {departure_date}"}]

        if passengers is None:
            passengers = [{"type": "ADULT"}]

        results = list(self.config.rail_journeys.values())

        if origin_station_code:
            results = [j for j in results if j.origin_station_code == origin_station_code]
        if destination_station_code:
            results = [j for j in results if j.destination_station_code == destination_station_code]

        if departure_date:
            results = [j for j in results if j.departure_datetime.startswith(departure_date)]

        if departure_time and departure_date:
            pref_dt = departure_date + "T" + departure_time
            results = [j for j in results if j.departure_datetime >= pref_dt]

        if journey_type:
            results = [j for j in results if j.journey_type == journey_type]

        if via_station_codes:
            via_set = set(via_station_codes)
            results = [
                j for j in results
                if via_set.issubset(set(s.origin_station_code for s in j.segments) | {j.destination_station_code})
            ]

        results = [j for j in results if j.transfers_count <= max_transfers]

        if bicycles:
            results = [j for j in results if all(s.bicycles_allowed for s in j.segments)]

        if dogs:
            results = [j for j in results if all(s.dogs_allowed for s in j.segments)]

        results = [j for j in results if j.status == "SUCCESS"]

        # Rubric 29: Enforce minimum connection times
        def _connection_ok(journey):
            segments = journey.segments
            for i in range(len(segments) - 1):
                seg_i = segments[i]
                seg_j = segments[i + 1]
                try:
                    arr_i = datetime.fromisoformat(seg_i.arrival_datetime)
                    dep_j = datetime.fromisoformat(seg_j.departure_datetime)
                    gap = (dep_j - arr_i).total_seconds() / 60.0
                    if gap < 0:
                        return False
                    # Same station
                    if seg_i.destination_station_code == seg_j.origin_station_code:
                        if gap < 10:
                            return False
                    else:
                        # Different stations: check if same city
                        stn_i = self.config.stations.get(seg_i.destination_station_code)
                        stn_j = self.config.stations.get(seg_j.origin_station_code)
                        if stn_i and stn_j and stn_i.city_name == stn_j.city_name:
                            if gap < 30:
                                return False
                        # If not in same city, gap is acceptable (different cities)
                except (ValueError, TypeError):
                    return False
            return True

        results = [j for j in results if _connection_ok(j)]

        # Sort by departure time
        results.sort(key=lambda j: j.departure_datetime)

        result_dicts = []
        for j in results[:max_results]:
            jdict = j.model_dump()
            # Rubric 13: Include bicycle ancillary info per segment
            if bicycles:
                bike_by_segment = {}
                bike_global = []
                for a in self.config.ancillaries.values():
                    if a.type == "BIKE":
                        if a.segment_id:
                            bike_by_segment[a.segment_id] = a.model_dump()
                        else:
                            bike_global.append(a.model_dump())
                # Attach bicycle ancillary price to each segment
                for seg in jdict.get("segments", []):
                    seg_id = seg.get("id")
                    if seg_id and seg_id in bike_by_segment:
                        seg["bicycle_ancillary"] = bike_by_segment[seg_id]
                    elif bike_global:
                        seg["bicycle_ancillary"] = bike_global[0]
                    else:
                        seg["bicycle_ancillary"] = None
                jdict["bicycle_ancillaries"] = list(bike_by_segment.values()) + bike_global
            result_dicts.append(jdict)

        return result_dicts

    @tool
    def get_journey_offers(
        self,
        journey_id: str,
        passengers: Optional[List[dict]] = None,
        currency: str = "EUR"
    ) -> dict:
        """Retrieve live pricing and fare options for a specific journey.

        Args:
            journey_id: RailJourney.id to price.
            passengers: Passenger types and optional discount cards.
            currency: ISO 4217 currency.

        Returns:
            Dictionary with journey details and available offers.
        """
        journey = self.config.rail_journeys.get(journey_id)
        if not journey:
            return {"error": f"Journey {journey_id} not found"}

        if passengers is None:
            passengers = [{"type": "ADULT"}]

        # Find offers associated with segments of this journey
        segment_ids = {s.id for s in journey.segments}
        journey_offers = [
            o for o in self.config.offers.values()
            if any(sid in segment_ids for sid in o.segment_ids) and not o.is_expired
        ]

        # Check for expiration
        now = self._parse_time(self._now())
        for offer in journey_offers:
            if now >= self._parse_time(offer.expires_at):
                offer.is_expired = True

        # Filter to non-expired
        active_offers = [o for o in journey_offers if not o.is_expired]

        # Build passenger info for pricing
        passenger_models = []
        for p in passengers:
            ptype = p.get("type", "ADULT")
            passenger_models.append(
                Passenger(
                    type=ptype,
                    first_name=p.get("first_name") or "Guest",
                    last_name=p.get("last_name") or "Passenger",
                    discount_card_code=p.get("discount_card_code"),
                )
            )

        # Calculate prices per offer with discounts
        offer_data = []
        for offer in active_offers:
            total_price = self._calculate_offer_price_with_discounts(offer, passenger_models)
            fare = self._get_offer_fare_type(offer)
            offer_entry = {
                "id": offer.id,
                "segment_ids": offer.segment_ids,
                "fare_type_code": offer.fare_type_code,
                "fare_name": fare.name if fare else "",
                "accommodation_type": offer.accommodation_type,
                "price_amount": total_price,
                "price_currency": offer.price_currency,
                "is_reservation_required": offer.is_reservation_required,
                "reservation_price": offer.reservation_price,
                "flexibility_level": offer.flexibility_level,
                "available_quantity": offer.available_quantity,
                "is_expired": offer.is_expired,
                "expires_at": offer.expires_at,
                "created_at": offer.created_at,
                "is_refundable": fare.is_refundable if fare else False,
                "is_exchangeable": fare.is_exchangeable if fare else False,
                "refund_penalty_percent": fare.refund_penalty_percent if fare else 0,
                "exchange_penalty_percent": fare.exchange_penalty_percent if fare else 0,
                "max_exchanges": fare.max_exchanges if fare else 0,
                "instant_cancel_minutes": fare.instant_cancel_minutes if fare else 0,
                "service_class": fare.service_class if fare else "SECOND",
            }
            # Rubric 10: Mark high-speed segments as requiring reservation for rail pass holders
            high_speed_brands = {"TGV", "ICE", "Eurostar", "Thalys", "AVE", "Frecciarossa"}
            high_speed_segments = []
            for sid in offer.segment_ids:
                seg = self.config.rail_segments.get(sid)
                if seg:
                    brand = self.config.service_brands.get(seg.service_brand_code)
                    if brand and brand.name in high_speed_brands:
                        high_speed_segments.append({
                            "segment_id": sid,
                            "train_number": seg.train_number,
                            "brand": brand.name,
                            "requires_reservation": True,
                        })
            if high_speed_segments:
                offer_entry["rail_pass_reservation_required"] = high_speed_segments
            offer_data.append(offer_entry)

        return {
            "journey": journey.model_dump(),
            "offers": offer_data,
            "passengers": passengers,
            "currency": currency,
        }

    @tool
    def get_seatmap(
        self,
        offer_id: str,
        segment_id: str
    ) -> dict:
        """Retrieve the seat/berth map for a specific offer and segment.

        Args:
            offer_id: Offer.id to retrieve seat map for.
            segment_id: RailSegment.id within the offer.

        Returns:
            Seat map data with available seats/berths.
        """
        key = f"{offer_id}+{segment_id}"
        if key in self.config.seat_maps:
            return self.config.seat_maps[key]

        offer = self.config.offers.get(offer_id)
        segment = self.config.rail_segments.get(segment_id)

        if not offer or not segment:
            return {"error": "Offer or segment not found"}

        # Determine accommodation type
        acc_type = offer.accommodation_type or "SEAT"

        # Generate a seat map based on accommodation type
        if acc_type == "SEAT":
            # Day train: coach layout
            coaches = ["A", "B", "C"]
            seat_map = {
                "type": "seat",
                "segment_id": segment_id,
                "offer_id": offer_id,
                "coaches": []
            }
            for coach in coaches:
                rows = []
                for row_num in range(1, 21):
                    seats = []
                    for pos, label in [("W", "Window"), ("A", "Aisle")]:
                        seat_id = f"{coach}{row_num:02d}{pos}"
                        seats.append({
                            "id": seat_id,
                            "coach": coach,
                            "row": row_num,
                            "position": pos,
                            "label": label,
                            "available": True
                        })
                    rows.append({"row": row_num, "seats": seats})
                seat_map["coaches"].append({"coach": coach, "rows": rows})
            return seat_map

        # Night train accommodation
        if acc_type.startswith("COUCHETTE") or acc_type.startswith("SLEEPER") or acc_type == "DELUXE_SLEEPER":
            occupancy_map = {
                "COUCHETTE_4": 4, "COUCHETTE_6": 6,
                "SLEEPER_1": 1, "SLEEPER_2": 2, "SLEEPER_3": 3,
                "DELUXE_SLEEPER": 2
            }
            max_occ = occupancy_map.get(acc_type, 4)

            compartments = []
            for comp_num in range(1, 5):
                berths = []
                for b in range(1, max_occ + 1):
                    berth_num = comp_num * 10 + b + (10 if acc_type in ["SLEEPER_1", "SLEEPER_2", "SLEEPER_3", "DELUXE_SLEEPER"] else 0)
                    berths.append({
                        "berth_number": berth_num,
                        "compartment": comp_num,
                        "available": True,
                        "gender": None  # Can be "F" for women-only compartments
                    })
                compartments.append({
                    "compartment_number": comp_num,
                    "type": acc_type,
                    "max_occupancy": max_occ,
                    "berths": berths,
                    "women_only": False
                })

            return {
                "type": "night_train",
                "segment_id": segment_id,
                "offer_id": offer_id,
                "accommodation_type": acc_type,
                "compartments": compartments
            }

        return {"error": f"Unknown accommodation type: {acc_type}"}

    @tool
    def create_booking(
        self,
        offer_ids: List[str],
        passengers: List[dict],
        currency: str = "EUR",
        women_only: bool = False
    ) -> dict:
        """Create a temporary booking holding selected offers and passenger information.

        Args:
            offer_ids: List of Offer.id to book (1-9, same journey).
            passengers: Passenger details: each must have type, first_name, last_name; optional other fields.
            currency: ISO 4217 for display.
            women_only: Request women-only compartment on night trains.

        Returns:
            Booking object with status PENDING, total price, and expiration.
        """
        if not offer_ids or len(offer_ids) > 9:
            return {"error": "Must provide between 1 and 9 offer IDs"}
        if not passengers or len(passengers) > 9:
            return {"error": "Must provide between 1 and 9 passengers"}

        # Validate all offers exist and are not expired
        now = self._parse_time(self._now())
        offers = []
        for oid in offer_ids:
            offer = self.config.offers.get(oid)
            if not offer:
                return {"error": f"Offer {oid} not found"}
            if offer.is_expired or now >= self._parse_time(offer.expires_at):
                return {"error": f"Offer {oid} has expired"}
            if offer.available_quantity < 1:
                return {"error": f"Offer {oid} is sold out"}
            offers.append(offer)

        # Validate passenger counts and types
        passenger_models = []
        infants_count = 0
        adults_count = 0

        for p_data in passengers:
            ptype = p_data.get("type", "ADULT")
            first_name = p_data.get("first_name", "")
            last_name = p_data.get("last_name", "")

            if not first_name or not last_name:
                return {"error": "Each passenger must have first_name and last_name"}

            if ptype == "INFANT":
                infants_count += 1
            elif ptype in ("ADULT", "YOUTH", "SENIOR"):
                adults_count += 1
            elif ptype == "CHILD":
                pass

            # Rubric 20: Validate discount_card_number format early
            discount_card_number = p_data.get("discount_card_number")
            if discount_card_number is not None:
                import re
                if not re.match(r'^[A-Za-z0-9]{6,20}$', discount_card_number):
                    return {"error": f"discount_card_number '{discount_card_number}' is invalid; must be 6-20 alphanumeric characters"}

            passenger = Passenger(
                type=ptype,
                first_name=first_name,
                last_name=last_name,
                date_of_birth=p_data.get("date_of_birth"),
                title=p_data.get("title"),
                nationality=p_data.get("nationality"),
                country_residence=p_data.get("country_residence"),
                email=p_data.get("email"),
                phone=p_data.get("phone"),
                passport_number=p_data.get("passport_number"),
                discount_card_code=p_data.get("discount_card_code"),
                discount_card_number=discount_card_number,
                is_contact_person=p_data.get("is_contact_person", False),
                has_rail_pass=p_data.get("has_rail_pass", False),
            )
            passenger_models.append(passenger)

        # Rubric 31: Enforce passenger type age ranges
        for passenger in passenger_models:
            age = self._get_passenger_age(passenger)
            if not self._validate_passenger_type_age(passenger.type, age):
                return {"error": f"Passenger {passenger.first_name} {passenger.last_name} of type {passenger.type} has an inconsistent age (age: {age})"}

        # Rubric 31: ADULT passengers under 18 must be traveling alone (no adult companion aged 18+)
        for passenger in passenger_models:
            if passenger.type == "ADULT":
                age = self._get_passenger_age(passenger)
                if age is not None and age < 18:
                    has_adult_companion = any(
                        self._get_passenger_age(p) is not None and self._get_passenger_age(p) >= 18
                        for p in passenger_models
                        if p.id != passenger.id
                    )
                    if has_adult_companion:
                        return {"error": f"Passenger {passenger.first_name} {passenger.last_name} is {age} years old and booked as ADULT but is not traveling alone. Minors under 18 may only use ADULT type when traveling without an adult companion."}

        # Ensure at least one contact person
        if not any(p.is_contact_person for p in passenger_models):
            passenger_models[0].is_contact_person = True

        warnings = []
        # Validate night train accommodation occupancy
        for offer in offers:
            if offer.accommodation_type and offer.accommodation_type != "SEAT":
                acc = self.config.accommodations.get(offer.accommodation_type)
                if acc:
                    non_infant = len([p for p in passenger_models if p.type != "INFANT"])
                    if non_infant > acc.max_occupancy:
                        return {
                            "error": f"Accommodation {offer.accommodation_type} has max occupancy "
                                     f"{acc.max_occupancy}, but there are {non_infant} non-infant passengers"
                        }
                    # Rubric 8: Validate women-only compartment availability
                    if women_only:
                        seatmap = self.get_seatmap(offer.id, offer.segment_ids[0]) if offer.segment_ids else {}
                        women_found = False
                        available_types = set()
                        if "compartments" in seatmap:
                            for comp in seatmap["compartments"]:
                                if comp.get("women_only"):
                                    women_found = True
                                available_types.add(comp.get("type", ""))
                        if not women_found:
                            alt_types = [t for t in available_types if t]
                            msg = f"Women-only compartment not available for offer {offer.id}."
                            if alt_types:
                                msg += f" Available accommodation types: {', '.join(alt_types)}."
                            msg += " Set women_only=False to proceed without women-only compartment, or choose a different accommodation type."
                            return {"error": msg}

        # Rubric 10: Enforce seat reservation for rail pass holders on high-speed trains
        high_speed_brands = {"TGV INOUI", "ICE", "Eurostar", "Thalys", "AVE", "Frecciarossa"}
        has_rail_pass = any(p.has_rail_pass for p in passenger_models)
        if has_rail_pass:
            high_speed_segments = set()
            for oid in offer_ids:
                offer = self.config.offers.get(oid)
                if offer:
                    for sid in offer.segment_ids:
                        seg = self.config.rail_segments.get(sid)
                        if seg:
                            brand = self.config.service_brands.get(seg.service_brand_code)
                            if brand and brand.name in high_speed_brands:
                                high_speed_segments.add(sid)
            if high_speed_segments:
                covered = set()
                for oid in offer_ids:
                    offer = self.config.offers.get(oid)
                    if offer and (offer.accommodation_type is not None or offer.is_reservation_required):
                        for sid in offer.segment_ids:
                            if sid in high_speed_segments:
                                covered.add(sid)
                missing = high_speed_segments - covered
                if missing:
                    return {"error": f"Rail pass holders must purchase a mandatory seat reservation for high-speed train segments. Missing reservation for segment(s): {', '.join(missing)}. Please include a reservation offer."}

        # Calculate total price
        total_price = 0
        for offer in offers:
            total_price += self._calculate_offer_price_with_discounts(offer, passenger_models)

        ticketing_fee = 0
        # Determine required fields based on operators/brands
        required_fields = []
        for offer in offers:
            for sid in offer.segment_ids:
                seg = self.config.rail_segments.get(sid)
                if seg:
                    brand = self.config.service_brands.get(seg.service_brand_code)
                    if brand and brand.name == "Eurostar":
                        if "passport_number" not in required_fields:
                            required_fields.append("passport_number")

        # Set expiration (30 minutes from now)
        expires_at = (self._parse_time(self._now()) + timedelta(minutes=30)).isoformat()

        booking = Booking(
            offer_ids=offer_ids,
            passengers=passenger_models,
            total_price_amount=total_price,
            total_price_currency=currency,
            ticketing_fee_amount=ticketing_fee,
            expires_at=expires_at,
            required_fields=required_fields,
            terms_and_conditions=[
                "Tickets are non-refundable unless fare rules state otherwise.",
                "Seat reservations are mandatory for high-speed trains.",
                "Passengers must carry valid ID for international travel.",
                "Check-in closes 2 minutes before departure for domestic, 10 minutes for international."
            ]
        )

        # Rubric 8: Store women-only preference
        if women_only:
            booking.seat_preferences.append({"type": "women_only", "value": True})

        self.config.bookings[booking.id] = booking

        result = booking.model_dump()
        if warnings:
            result["warnings"] = warnings
        return result

    @tool
    def update_booking(
        self,
        booking_id: str,
        passengers: Optional[List[dict]] = None,
        seat_preferences: Optional[List[dict]] = None,
        ancillaries: Optional[List[dict]] = None,
        gift_card_code: Optional[str] = None,
        women_only: Optional[bool] = None
    ) -> dict:
        """Update passenger details, seat preferences, ancillaries, or apply a gift card.

        Args:
            booking_id: Booking.id to update.
            passengers: Updated passenger details (must include contact).
            seat_preferences: Seat/berth preferences per segment per passenger.
            ancillaries: Ancillaries to add.
            gift_card_code: Gift card to apply.
            women_only: Request women-only compartment on night trains.

        Returns:
            Updated Booking object.
        """
        booking = self.config.bookings.get(booking_id)
        if not booking:
            return {"error": f"Booking {booking_id} not found"}

        if booking.status != "PENDING":
            return {"error": f"Booking {booking_id} is not in PENDING status"}

        now = self._parse_time(self._now())
        if now >= self._parse_time(booking.expires_at):
            booking.status = "EXPIRED"
            return {"error": "Booking has expired"}

        # Update passengers if provided
        if passengers is not None:
            updated_passengers = []
            for p_data in passengers:
                existing = None
                for p in booking.passengers:
                    if p.id == p_data.get("id", ""):
                        existing = p
                        break
                if not existing and "first_name" in p_data and "last_name" in p_data:
                    for p in booking.passengers:
                        if p.first_name == p_data.get("first_name") and p.last_name == p_data.get("last_name"):
                            existing = p
                            break

                if existing:
                    update_data = existing.model_dump()
                    for key, val in p_data.items():
                        if key != "id":
                            update_data[key] = val
                    # Rubric 20: Validate discount_card_number
                    if "discount_card_number" in p_data and p_data["discount_card_number"] is not None:
                        import re
                        if not re.match(r'^[A-Za-z0-9]{6,20}$', p_data["discount_card_number"]):
                            return {"error": f"discount_card_number '{p_data['discount_card_number']}' is invalid; must be 6-20 alphanumeric"}
                    updated_passengers.append(Passenger(**update_data))
                else:
                    discount_card_number = p_data.get("discount_card_number")
                    if discount_card_number is not None:
                        import re
                        if not re.match(r'^[A-Za-z0-9]{6,20}$', discount_card_number):
                            return {"error": f"discount_card_number '{discount_card_number}' is invalid"}
                    updated_passengers.append(Passenger(
                        type=p_data.get("type", "ADULT"),
                        first_name=p_data.get("first_name", ""),
                        last_name=p_data.get("last_name", ""),
                        date_of_birth=p_data.get("date_of_birth"),
                        title=p_data.get("title"),
                        nationality=p_data.get("nationality"),
                        email=p_data.get("email"),
                        phone=p_data.get("phone"),
                        passport_number=p_data.get("passport_number"),
                        discount_card_code=p_data.get("discount_card_code"),
                        discount_card_number=discount_card_number,
                        is_contact_person=p_data.get("is_contact_person", False),
                        has_rail_pass=p_data.get("has_rail_pass", False),
                    ))

            if not any(p.is_contact_person for p in updated_passengers):
                updated_passengers[0].is_contact_person = True

            booking.passengers = updated_passengers

        # Rubric 22: Validate seat preferences against seat maps
        if seat_preferences is not None:
            for pref in seat_preferences:
                offer_id = pref.get("offer_id")
                segment_id = pref.get("segment_id")
                seat_id = pref.get("seat_id")
                if offer_id and segment_id and seat_id:
                    seatmap = self.get_seatmap(offer_id, segment_id)
                    if "error" in seatmap:
                        return {"error": f"Cannot validate seat {seat_id}: {seatmap['error']}"}
                    available = False
                    # Check seat map
                    if "coaches" in seatmap:
                        for coach in seatmap["coaches"]:
                            for row in coach.get("rows", []):
                                for seat in row.get("seats", []):
                                    if seat["id"] == seat_id and seat["available"]:
                                        available = True
                                        break
                    elif "compartments" in seatmap:
                        for comp in seatmap["compartments"]:
                            for berth in comp.get("berths", []):
                                if str(berth.get("berth_number")) == str(seat_id) and berth["available"]:
                                    available = True
                                    break
                    if not available:
                        return {"error": f"Seat/berth {seat_id} is not available on segment {segment_id} for offer {offer_id}"}
            # Rubric 22: Validate berth selection against accommodation max_occupancy
            for pref in seat_preferences:
                offer_id = pref.get("offer_id")
                segment_id = pref.get("segment_id")
                if offer_id and segment_id:
                    offer = self.config.offers.get(offer_id)
                    if offer and offer.accommodation_type and offer.accommodation_type != "SEAT":
                        seatmap = self.get_seatmap(offer_id, segment_id)
                        if "compartments" in seatmap:
                            compartment_counts = {}
                            for p in seat_preferences:
                                if p.get("offer_id") == offer_id and p.get("segment_id") == segment_id:
                                    berth_id = p.get("seat_id")
                                    if berth_id is not None:
                                        berth_id_str = str(berth_id)
                                        for comp in seatmap["compartments"]:
                                            for berth in comp.get("berths", []):
                                                if str(berth.get("berth_number")) == berth_id_str:
                                                    comp_num = comp["compartment_number"]
                                                    compartment_counts[comp_num] = compartment_counts.get(comp_num, 0) + 1
                            for comp in seatmap["compartments"]:
                                comp_num = comp["compartment_number"]
                                max_occ = comp.get("max_occupancy", 4)
                                count = compartment_counts.get(comp_num, 0)
                                if count > max_occ:
                                    return {"error": f"Compartment {comp_num} has max occupancy of {max_occ}, but {count} berths were selected"}
            booking.seat_preferences = seat_preferences

        # Add ancillaries
        if ancillaries is not None:
            for anc_data in ancillaries:
                anc = Ancillary(
                    code=anc_data.get("code", ""),
                    name=anc_data.get("name", ""),
                    type=anc_data.get("type", "LUGGAGE"),
                    price_amount=anc_data.get("price_amount", 0),
                    price_currency=anc_data.get("price_currency", "EUR"),
                    description=anc_data.get("description", ""),
                    max_quantity=anc_data.get("max_quantity", 1),
                    segment_id=anc_data.get("segment_id"),
                )
                booking.ancillaries.append(anc)
                booking.total_price_amount += anc.price_amount

        # Apply gift card
        if gift_card_code is not None:
            if gift_card_code.strip():
                discount = int(booking.total_price_amount * 0.10)
                booking.gift_card_code = gift_card_code
                booking.gift_card_discount = discount
                booking.total_price_amount = max(0, booking.total_price_amount - discount)

        # Rubric 8: Handle women-only preference
        warnings = []
        if women_only is not None:
            if women_only:
                # Check if any offers involve night trains
                women_found_any = False
                comp_types_found = set()
                for oid in booking.offer_ids:
                    offer = self.config.offers.get(oid)
                    if offer and offer.accommodation_type and offer.accommodation_type != "SEAT":
                        seatmap = self.get_seatmap(offer.id, offer.segment_ids[0]) if offer.segment_ids else {}
                        if "compartments" in seatmap:
                            for comp in seatmap["compartments"]:
                                if comp.get("women_only"):
                                    women_found_any = True
                                comp_types_found.add(comp.get("type", ""))
                if not women_found_any:
                    alt_types = [t for t in comp_types_found if t]
                    msg = "Women-only compartment not available."
                    if alt_types:
                        msg += f" Available accommodation types: {', '.join(alt_types)}."
                    msg += " Set women_only=False to proceed without women-only compartment, or choose a different accommodation type."
                    return {"error": msg}
                # Add/update preference
                existing = [p for p in booking.seat_preferences if p.get("type") == "women_only"]
                if existing:
                    existing[0]["value"] = True
                else:
                    booking.seat_preferences.append({"type": "women_only", "value": True})
            else:
                booking.seat_preferences = [p for p in booking.seat_preferences if p.get("type") != "women_only"]

        self.config.bookings[booking_id] = booking
        result = booking.model_dump()
        if warnings:
            result["warnings"] = warnings
        return result

    @tool
    def create_order(
        self,
        booking_id: str
    ) -> dict:
        """Convert a booking into a confirmed order, pre-booking tickets.

        Args:
            booking_id: Booking.id to confirm.

        Returns:
            Order with status PREBOOKED and reference.
        """
        booking = self.config.bookings.get(booking_id)
        if not booking:
            return {"error": f"Booking {booking_id} not found"}

        if booking.status != "PENDING":
            return {"error": f"Booking {booking_id} is not in PENDING status"}

        now = self._parse_time(self._now())
        if now >= self._parse_time(booking.expires_at):
            booking.status = "EXPIRED"
            return {"error": "Booking has expired"}

        # Validate all offers are still available
        for oid in booking.offer_ids:
            offer = self.config.offers.get(oid)
            if not offer or offer.is_expired:
                return {"error": f"Offer {oid} is no longer available"}
            if now >= self._parse_time(offer.expires_at):
                offer.is_expired = True
                return {"error": f"Offer {oid} has expired"}
            if offer.available_quantity < 1:
                return {"error": f"Offer {oid} is sold out"}

        # Deduct inventory
        for oid in booking.offer_ids:
            offer = self.config.offers.get(oid)
            if offer:
                offer.available_quantity -= 1

        # Create the order
        order = Order(
            booking_id=booking_id,
            reference=self._generate_reference(),
            total_price_amount=booking.total_price_amount,
            total_price_currency=booking.total_price_currency,
            passengers=booking.passengers,
            exchange_count_map=dict(booking.exchange_count_map),
        )

        booking.status = "CONFIRMED"
        self.config.orders[order.id] = order
        self.config.bookings[booking_id] = booking

        return order.model_dump()

    @tool
    def finalize_order(
        self,
        order_id: str
    ) -> dict:
        """Issue tickets for a pre-booked order.

        Args:
            order_id: Order.id to finalize.

        Returns:
            Updated Order with tickets.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": f"Order {order_id} not found"}

        if order.status != "PREBOOKED":
            return {"error": f"Order {order_id} is not in PREBOOKED status"}

        # Check all passengers have required fields
        booking = self.config.bookings.get(order.booking_id)
        missing_fields = []
        if booking:
            for passenger in order.passengers:
                missing = self._ensure_passenger_required_fields(passenger, booking)
                if missing:
                    missing_fields.append({
                        "passenger_id": passenger.id,
                        "first_name": passenger.first_name,
                        "last_name": passenger.last_name,
                        "missing_fields": missing
                    })

        if missing_fields:
            return {
                "error": "Some passengers have missing required fields",
                "missing_fields": missing_fields
            }

        # Issue tickets
        tickets = []
        booking_obj = self.config.bookings.get(order.booking_id)
        offer_segment_ids = []
        if booking_obj:
            for oid in booking_obj.offer_ids:
                offer = self.config.offers.get(oid)
                if offer:
                    offer_segment_ids.extend(offer.segment_ids)

        for passenger in order.passengers:
            # Determine ticket type based on operators involved
            ticket_type = "QR_CODE"
            if booking_obj:
                for oid in booking_obj.offer_ids:
                    offer = self.config.offers.get(oid)
                    if offer:
                        for sid in offer.segment_ids:
                            seg = self.config.rail_segments.get(sid)
                            if seg:
                                brand = self.config.service_brands.get(seg.service_brand_code)
                                if brand and brand.name == "Eurostar":
                                    ticket_type = "PDF_TICKET"
                                    break

            ticket = Ticket(
                order_id=order_id,
                passenger_id=passenger.id,
                segment_ids=offer_segment_ids,
                type=ticket_type,
                download_url=f"https://tickets.example.com/{order.reference}/{passenger.id}.pdf" if ticket_type == "PDF_TICKET" else None,
                qr_data=f"TRAIN|{order.reference}|{passenger.id}|{','.join(offer_segment_ids)}" if ticket_type == "QR_CODE" else None,
                collection_code=f"COL-{order.reference[-6:]}" if ticket_type == "COLLECTION_CODE" else None,
            )
            tickets.append(ticket)
            self.config.tickets[ticket.id] = ticket

        order.tickets = tickets
        order.status = "TICKETED"
        order.finalized_at = self._now()

        self.config.orders[order_id] = order
        return order.model_dump()

    @tool
    def get_booking(
        self,
        booking_id: str
    ) -> dict:
        """Retrieve a booking by ID.

        Args:
            booking_id: Booking.id.

        Returns:
            Full booking details.
        """
        booking = self.config.bookings.get(booking_id)
        if not booking:
            return {"error": f"Booking {booking_id} not found"}
        return booking.model_dump()

    @tool
    def get_order(
        self,
        order_id: str
    ) -> dict:
        """Retrieve an order and its tickets.

        Args:
            order_id: Order.id.

        Returns:
            Order with all issued tickets.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": f"Order {order_id} not found"}
        return order.model_dump()

    @tool
    def cancel_booking(
        self,
        booking_id: str
    ) -> dict:
        """Cancel a pending booking before it's converted to an order.

        Args:
            booking_id: Booking.id to cancel.

        Returns:
            Cancellation confirmation.
        """
        booking = self.config.bookings.get(booking_id)
        if not booking:
            return {"error": f"Booking {booking_id} not found"}

        if booking.status != "PENDING":
            return {"error": f"Booking {booking_id} is not in PENDING status"}

        # Release offers back to inventory
        for oid in booking.offer_ids:
            offer = self.config.offers.get(oid)
            if offer:
                offer.available_quantity += 1

        booking.status = "CANCELLED"
        self.config.bookings[booking_id] = booking

        return {
            "success": True,
            "booking_id": booking_id,
            "status": "CANCELLED",
            "message": "Booking cancelled successfully. All offers released."
        }

    @tool
    def cancel_order(
        self,
        order_id: str,
        item_ids: Optional[List[str]] = None,
        reason: str = ""
    ) -> dict:
        """Cancel a ticketed order and process refund according to fare rules.

        Args:
            order_id: Order.id to cancel.
            item_ids: Specific offer part IDs to refund (null = entire order).
            reason: Cancellation reason (max 200 chars).

        Returns:
            Refund details.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": f"Order {order_id} not found"}

        reason = reason[:200]

        booking = self.config.bookings.get(order.booking_id)
        if not booking:
            return {"error": "Associated booking not found"}

        if order.status == "CANCELLED":
            return {"error": "Order is already cancelled"}

        if order.status == "REFUNDED":
            return {"error": "Order is already fully refunded"}

        # Determine which offers to refund
        if item_ids:
            refund_offer_ids = [oid for oid in booking.offer_ids if oid in item_ids]
        else:
            refund_offer_ids = list(booking.offer_ids)

        if not refund_offer_ids:
            return {"error": "No valid offers to refund"}

        # Calculate refund per offer based on fare rules, considering used segments
        total_refund = 0
        refund_details = []

        now = self._parse_time(self._now())

        for oid in refund_offer_ids:
            offer = self.config.offers.get(oid)
            if not offer:
                continue

            fare = self._get_offer_fare_type(offer)
            if not fare:
                continue

            # Rubric 11: Compute refund based on unused segments only
            if offer.segment_ids:
                unused_segment_count = 0
                total_segment_count = len(offer.segment_ids)
                for sid in offer.segment_ids:
                    seg = self.config.rail_segments.get(sid)
                    if seg and not seg.used:
                        unused_segment_count += 1
                if total_segment_count > 0:
                    unused_fraction = unused_segment_count / total_segment_count
                else:
                    unused_fraction = 1.0
            else:
                unused_fraction = 1.0

            # Segment-level refundable amount
            segment_refundable_amount = int(offer.price_amount * unused_fraction)

            # Check instant cancellation window
            purchase_time = self._parse_time(order.created_at)
            minutes_since_purchase = (now - purchase_time).total_seconds() / 60

            if fare.instant_cancel_minutes > 0 and minutes_since_purchase <= fare.instant_cancel_minutes:
                refund_amount = segment_refundable_amount
                penalty = 0
            elif not fare.is_refundable:
                refund_amount = 0
                penalty = segment_refundable_amount
            else:
                penalty_percent = fare.refund_penalty_percent
                penalty = int(segment_refundable_amount * penalty_percent / 100)
                refund_amount = segment_refundable_amount - penalty

            total_refund += refund_amount
            refund_details.append({
                "offer_id": oid,
                "price_amount": offer.price_amount,
                "segment_refundable_amount": segment_refundable_amount,
                "refund_amount": refund_amount,
                "penalty": penalty,
                "fare_type_code": fare.code,
                "is_refundable": fare.is_refundable,
                "unused_segments": unused_segment_count if offer.segment_ids else None,
                "total_segments": len(offer.segment_ids) if offer.segment_ids else None,
            })

        # Update order status
        if not item_ids or len(refund_offer_ids) == len(booking.offer_ids):
            order.status = "REFUNDED" if total_refund > 0 else "CANCELLED"
        else:
            order.status = "PARTIALLY_REFUNDED"

        order.refund_amount = total_refund
        order.refunded_offer_ids = refund_offer_ids
        self.config.orders[order_id] = order

        # Release inventory
        for oid in refund_offer_ids:
            offer = self.config.offers.get(oid)
            if offer:
                offer.available_quantity += 1

        return {
            "success": True,
            "order_id": order_id,
            "order_status": order.status,
            "total_refund_amount": total_refund,
            "currency": order.total_price_currency,
            "refund_details": refund_details,
            "reason": reason,
        }

    @tool
    def exchange_offer(
        self,
        order_id: str,
        offer_id: str,
        new_journey_id: str,
        new_offer_ids: List[str],
        passengers: Optional[List[dict]] = None
    ) -> dict:
        """Exchange a ticketed offer for a different departure.

        Args:
            order_id: Order.id.
            offer_id: Original Offer.id being exchanged.
            new_journey_id: RailJourney.id of new journey.
            new_offer_ids: Offer.id(s) on the new journey.
            passengers: Must match original passengers (names cannot change).

        Returns:
            Updated Order.
        """
        order = self.config.orders.get(order_id)
        if not order:
            return {"error": f"Order {order_id} not found"}

        if order.status not in ("TICKETED", "PREBOOKED"):
            return {"error": f"Order {order_id} cannot be exchanged in status {order.status}"}

        offer = self.config.offers.get(offer_id)
        if not offer:
            return {"error": f"Offer {offer_id} not found"}

        fare = self._get_offer_fare_type(offer)
        if not fare:
            return {"error": "Fare type not found"}

        # Check exchange policy
        if not fare.is_exchangeable:
            return {"error": f"Fare {fare.code} is not exchangeable"}

        # Check exchange count
        current_exchanges = order.exchange_count_map.get(offer_id, 0)
        if current_exchanges >= fare.max_exchanges:
            return {"error": f"Maximum exchanges ({fare.max_exchanges}) reached for this offer"}

        # Validate new offers
        new_journey = self.config.rail_journeys.get(new_journey_id)
        if not new_journey:
            return {"error": f"New journey {new_journey_id} not found"}

        new_offers = []
        for noid in new_offer_ids:
            no = self.config.offers.get(noid)
            if not no:
                return {"error": f"New offer {noid} not found"}
            if no.is_expired:
                return {"error": f"New offer {noid} is expired"}
            new_offers.append(no)

        # Check passenger names match
        if passengers:
            for p_data in passengers:
                found = False
                for op in order.passengers:
                    if (op.first_name == p_data.get("first_name") and
                        op.last_name == p_data.get("last_name")):
                        found = True
                        break
                if not found:
                    return {"error": f"Passenger {p_data.get('first_name')} {p_data.get('last_name')} not found in original order"}

        # Rubric 9: Detect brand change for TGV INOUI <-> OUIGO
        original_brand_codes = set()
        for sid in offer.segment_ids:
            seg = self.config.rail_segments.get(sid)
            if seg:
                original_brand_codes.add(seg.service_brand_code)

        new_brand_codes = set()
        for sid in new_journey.segments:
            new_brand_codes.add(sid.service_brand_code)

        brand_changed = original_brand_codes != new_brand_codes

        # Calculate price difference
        original_price = offer.price_amount
        new_total_price = sum(no.price_amount for no in new_offers)

        # Apply exchange penalty
        penalty = int(original_price * fare.exchange_penalty_percent / 100)
        price_diff = new_total_price - original_price + penalty

        # Update exchange count
        order.exchange_count_map[offer_id] = current_exchanges + 1

        # Only charge if more expensive; no refund if cheaper
        if price_diff > 0:
            order.total_price_amount += price_diff

        # Release old offer inventory, consume new
        offer.available_quantity += 1
        for no in new_offers:
            no.available_quantity -= 1

        # Rubric 9: If brand changed, make exchanged offers non-refundable and limit exchanges
        if brand_changed:
            for no in new_offers:
                # Update the fare type to be non-refundable with 0 exchanges allowed
                new_fare = self._get_offer_fare_type(no)
                if new_fare:
                    new_fare.is_refundable = False
                    no_fare_override = FareType(
                        code=new_fare.code + "_EX",
                        name=new_fare.name + " (Exchanged)",
                        operator_code=new_fare.operator_code,
                        service_class=new_fare.service_class,
                        is_refundable=False,
                        is_exchangeable=False,
                        refund_penalty_percent=100.0,
                        exchange_penalty_percent=new_fare.exchange_penalty_percent,
                        max_exchanges=0,
                    )
                    # Store as a new fare type
                    self.config.fare_types[no_fare_override.code] = no_fare_override
                    # Update the new offer's fare type
                    no.fare_type_code = no_fare_override.code

        # Update the booking's offer references
        booking = self.config.bookings.get(order.booking_id)
        if booking:
            if offer_id in booking.offer_ids:
                idx = booking.offer_ids.index(offer_id)
                booking.offer_ids[idx:idx+1] = new_offer_ids
                booking.exchange_count_map[offer_id] = current_exchanges + 1
            self.config.bookings[order.booking_id] = booking

        self.config.orders[order_id] = order

        msg = "Exchange successful"
        if brand_changed:
            msg += " (brand changed: exchanged tickets are non-refundable and non-exchangeable)"
        if price_diff > 0:
            msg += f". Additional charge of {price_diff} cents applied"

        return {
            "success": True,
            "order_id": order_id,
            "offer_id": offer_id,
            "new_offer_ids": new_offer_ids,
            "price_difference": price_diff,
            "currency": order.total_price_currency,
            "exchanges_used": current_exchanges + 1,
            "exchanges_remaining": 0 if brand_changed else fare.max_exchanges - current_exchanges - 1,
            "brand_changed": brand_changed,
            "message": msg,
        }

    @tool
    def search_rail_passes(
        self,
        passengers: Optional[List[dict]] = None,
        pass_type: Optional[str] = None,
        country_code: Optional[str] = None,
        travel_days: Optional[int] = None,
        travel_class: Optional[str] = None,
        currency: str = "EUR"
    ) -> List[dict]:
        """Search for available Eurail/Interrail pass products.

        Args:
            passengers: Each with type and optional age.
            pass_type: GLOBAL or ONE_COUNTRY.
            country_code: For ONE_COUNTRY passes.
            travel_days: Preferred number of travel days.
            travel_class: FIRST or SECOND.
            currency: ISO 4217 currency.

        Returns:
            List of RailPassProduct objects with per-passenger pricing.
        """
        if passengers is None:
            passengers = [{"type": "ADULT"}]

        results = list(self.config.rail_pass_products.values())

        if pass_type:
            results = [p for p in results if p.type == pass_type]

        if country_code:
            results = [p for p in results if p.country_code == country_code or p.type == "GLOBAL"]

        if travel_days:
            results = [p for p in results if p.travel_day_count == travel_days]

        if travel_class:
            results = [p for p in results if p.service_class == travel_class]

        # Calculate per-passenger pricing with automatic discounts
        priced_results = []
        for product in results:
            total_price = 0
            per_passenger = []
            for p_data in passengers:
                ptype = p_data.get("type", "ADULT")
                age = p_data.get("age")

                price = product.price_amount

                if ptype == "YOUTH" or (age is not None and 12 <= age <= 27):
                    price = int(price * (100 - product.youth_discount_percent) / 100)
                elif ptype == "SENIOR" or (age is not None and age >= 60):
                    price = int(price * (100 - product.senior_discount_percent) / 100)
                elif ptype == "CHILD" or (age is not None and 4 <= age <= 11):
                    if product.child_free:
                        price = 0

                total_price += price
                per_passenger.append({
                    "type": ptype,
                    "price_amount": price,
                    "price_currency": currency,
                })

            priced_results.append({
                "product": product.model_dump(),
                "per_passenger_pricing": per_passenger,
                "total_price_amount": total_price,
                "total_price_currency": currency,
            })

        return priced_results

    @tool
    def create_pass_order(
        self,
        pass_product_id: str,
        passengers: List[dict],
        start_date: str,
        currency: str = "EUR"
    ) -> dict:
        """Purchase a rail pass for one or more passengers.

        Args:
            pass_product_id: RailPassProduct.id.
            passengers: Full passenger details.
            start_date: Activation date (ISO 8601).
            currency: ISO 4217 currency.

        Returns:
            Order with issued mobile pass.
        """
        product = self.config.rail_pass_products.get(pass_product_id)
        if not product:
            return {"error": f"Rail pass product {pass_product_id} not found"}

        if not passengers:
            return {"error": "At least one passenger is required"}

        # Validate passenger types and ratios
        adult_count = 0
        child_count = 0
        passenger_models = []

        for p_data in passengers:
            ptype = p_data.get("type", "ADULT")

            if ptype in ("ADULT", "YOUTH", "SENIOR"):
                adult_count += 1
            elif ptype == "CHILD":
                child_count += 1

            passenger = Passenger(
                type=ptype,
                first_name=p_data.get("first_name", ""),
                last_name=p_data.get("last_name", ""),
                date_of_birth=p_data.get("date_of_birth"),
                title=p_data.get("title"),
                nationality=p_data.get("nationality"),
                country_residence=p_data.get("country_residence"),
                email=p_data.get("email"),
                phone=p_data.get("phone"),
                passport_number=p_data.get("passport_number"),
                is_contact_person=p_data.get("is_contact_person", False),
                has_rail_pass=True,
            )
            passenger_models.append(passenger)

        # Rubric 31: Validate passenger type age ranges
        for passenger in passenger_models:
            age = self._get_passenger_age(passenger)
            if not self._validate_passenger_type_age(passenger.type, age):
                return {"error": f"Passenger {passenger.first_name} {passenger.last_name} of type {passenger.type} has an inconsistent age (age: {age})"}

        # Rubric 31: ADULT passengers under 18 must be traveling alone (no adult companion aged 18+)
        for passenger in passenger_models:
            if passenger.type == "ADULT":
                age = self._get_passenger_age(passenger)
                if age is not None and age < 18:
                    has_adult_companion = any(
                        self._get_passenger_age(p) is not None and self._get_passenger_age(p) >= 18
                        for p in passenger_models
                        if p.id != passenger.id
                    )
                    if has_adult_companion:
                        return {"error": f"Passenger {passenger.first_name} {passenger.last_name} is {age} years old and booked as ADULT but is not traveling alone. Minors under 18 may only use ADULT type when traveling without an adult companion."}

        # Rubric 12: Validate adult-to-child ratio
        if product.child_free and child_count > 0:
            if adult_count == 0:
                return {"error": "Children must be accompanied by at least one adult with a valid pass"}
            if adult_count < child_count:
                return {"error": f"Adult-to-child ratio insufficient: {adult_count} adult(s) for {child_count} child(ren). At least one adult per child is required."}

        # Ensure at least one contact
        if not any(p.is_contact_person for p in passenger_models):
            passenger_models[0].is_contact_person = True

        # Calculate total price
        total_price = 0
        for p_data in passengers:
            ptype = p_data.get("type", "ADULT")
            age = p_data.get("age")
            price = product.price_amount

            if ptype == "YOUTH" or (age is not None and 12 <= age <= 27):
                price = int(price * (100 - product.youth_discount_percent) / 100)
            elif ptype == "SENIOR" or (age is not None and age >= 60):
                price = int(price * (100 - product.senior_discount_percent) / 100)
            elif ptype == "CHILD" or (age is not None and 4 <= age <= 11):
                if product.child_free:
                    price = 0
            elif ptype == "INFANT":
                price = 0

            total_price += price

        # Create order
        booking = Booking(
            offer_ids=[],
            passengers=passenger_models,
            total_price_amount=total_price,
            total_price_currency=currency,
            expires_at=(self._parse_time(self._now()) + timedelta(minutes=60)).isoformat(),
        )
        self.config.bookings[booking.id] = booking

        order = Order(
            booking_id=booking.id,
            status="TICKETED",  # Pass orders skip PREBOOKED
            reference=self._generate_reference(),
            total_price_amount=total_price,
            total_price_currency=currency,
            passengers=passenger_models,
            finalized_at=self._now(),
        )

        # Issue mobile pass tickets
        for passenger in passenger_models:
            ticket = Ticket(
                order_id=order.id,
                passenger_id=passenger.id,
                segment_ids=[],
                type="MOBILE_PASS",
                qr_data=f"RAILPASS|{order.reference}|{passenger.id}|{product.id}|{start_date}",
            )
            self.config.tickets[ticket.id] = ticket
            order.tickets.append(ticket)

        self.config.orders[order.id] = order

        return {
            "order": order.model_dump(),
            "message": f"Rail pass order created successfully. Mobile pass for {start_date}. Reference: {order.reference}"
        }

    @tool
    def list_operators(self) -> List[dict]:
        """List all available rail operators in the system.

        Args: None

        Returns:
            List of Operator objects.
        """
        return [op.model_dump() for op in self.config.operators.values()]

    @tool
    def list_discount_cards(
        self,
        passenger_age: Optional[int] = None,
        country_code: Optional[str] = None
    ) -> List[dict]:
        """List all available discount cards with eligibility rules.

        Args:
            passenger_age: Filter cards available for this age.
            country_code: Filter cards from this country.

        Returns:
            List of DiscountCard objects.
        """
        results = list(self.config.discount_cards.values())

        if country_code:
            results = [c for c in results if c.country_code == country_code]

        if passenger_age is not None:
            results = [
                c for c in results
                if (c.min_age is None or passenger_age >= c.min_age) and
                   (c.max_age is None or passenger_age <= c.max_age)
            ]

        return [c.model_dump() for c in results]


TOOL_CLASS = TrainBooking