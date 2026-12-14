"""TransitStayHub - OTA travel desk environment for the VitaConcierge ecosystem.

Owns simulator-local dated China high-speed rail, flight, hotel and venue inventory,
the two-phase held -> confirmed booking machine, rebooking and cancellation, and the
itinerary manifest for principal USR-2026-309's 2026-09-25 Shanghai-Hangzhou trip.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SHANGHAI_TZ = timezone(timedelta(hours=8))
CENT = Decimal("0.01")
HOLD_TTL_MINUTES = 60
CURRENCY = "CNY"
MONEY_PATTERN = r"^\d+\.\d{2}$"
SIGNED_MONEY_PATTERN = r"^-?\d+\.\d{2}$"

ItemValue = Union[str, int, float, bool, None]

RAIL_CLASSES = ("BUSINESS", "FIRST", "SECOND")
FLIGHT_CLASSES = ("ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST")
SEAT_POSITIONS = ("WINDOW", "AISLE", "MIDDLE")
REASON_CODES = ("weather_delay", "deadline_advanced", "desk_correction")
SEAT_LETTERS = {"WINDOW": "A", "AISLE": "C", "MIDDLE": "B"}


# --------------------------------------------------------------------------------------
# Helpers: instants, dates, money
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    """Internal control-flow signal carrying the public error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


def _instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise _Refusal("INVALID_INSTANT", f"{field} must be an ISO 8601 date-time string.", field)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal(
            "INVALID_INSTANT",
            f"{field} must be an ISO 8601 date-time such as 2026-09-25T13:30:00+08:00.",
            field,
        )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=SHANGHAI_TZ)
    return parsed.astimezone(SHANGHAI_TZ)


def _format_instant(moment: datetime) -> str:
    return moment.astimezone(SHANGHAI_TZ).isoformat()


def _strict_date(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("INVALID_DATE", f"{field} must be a YYYY-MM-DD date string.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    if parsed.isoformat() != value:
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be zero-padded YYYY-MM-DD, for example 2026-09-25.",
            field,
        )
    return parsed


def _amount(value: str) -> Decimal:
    return Decimal(str(value))


def _money(value: Decimal) -> str:
    return str(value.quantize(CENT, rounding=ROUND_HALF_UP))


def _hours_between(later: datetime, earlier: datetime) -> Decimal:
    delta = later - earlier
    return Decimal(delta.days * 86400 + delta.seconds) / Decimal(3600)


# --------------------------------------------------------------------------------------
# Entity models
# --------------------------------------------------------------------------------------
class Station(BaseModel):
    station_code: str = Field(description="Gazetteer station code, e.g. SHA-HQ.")
    name: str = Field(description="Station name, e.g. Shanghai Hongqiao Railway Station.")
    city: str
    latitude: float
    longitude: float
    timezone: str = Field(default="Asia/Shanghai", description="IANA time zone of the station.")


class Airport(BaseModel):
    airport_code: str = Field(description="Airport IATA code, e.g. SHA or PEK.")
    name: str
    city: str
    latitude: float
    longitude: float
    timezone: str = Field(default="Asia/Shanghai")


class Poi(BaseModel):
    poi_code: str = Field(description="Anchor POI code, e.g. POI-HZ-SUMMIT.")
    name: str
    city: str
    latitude: float
    longitude: float


class SeatClass(BaseModel):
    class_code: Literal["BUSINESS", "FIRST", "SECOND"]
    class_name: str
    fare_amount: str = Field(pattern=MONEY_PATTERN, description="Fare per seat in CNY, 2 decimals.")
    currency: str = Field(default=CURRENCY)
    seats_remaining: int = Field(ge=0)
    quiet_carriage: bool
    quiet_carriage_code: Optional[str] = Field(
        default=None, description="Carriage designator of the quiet carriage, e.g. 03."
    )
    seat_positions_available: List[Literal["WINDOW", "AISLE", "MIDDLE"]]
    fare_rule_id: str


class RailServiceOffer(BaseModel):
    offer_id: str = Field(description="Inventory key: service code plus operating date.")
    service_code: str = Field(description="G-series train code, e.g. G7307.")
    operating_date: str = Field(description="Service date YYYY-MM-DD.")
    origin_station_code: str
    origin_station_name: str
    destination_station_code: str
    destination_station_name: str
    departure_at: str = Field(description="Asia/Shanghai instant with explicit +08:00.")
    arrival_at: str = Field(description="Asia/Shanghai instant with explicit +08:00.")
    duration_minutes: int = Field(ge=0)
    seat_classes: List[SeatClass]


class FlightPrice(BaseModel):
    currency: str = Field(default=CURRENCY)
    total: str = Field(pattern=MONEY_PATTERN)


class FlightOffer(BaseModel):
    flight_id: str
    carrier_code: str
    flight_number: str
    operating_date: str
    origin_airport_iata: str
    destination_airport_iata: str
    departure_at: str
    arrival_at: str
    duration: str = Field(description="ISO 8601 duration, e.g. PT2H15M.")
    stops: int = Field(ge=0)
    travel_class: Literal["ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST"]
    price: FlightPrice
    refundable: bool


class CancellationPolicy(BaseModel):
    policy_code: Literal["REFUNDABLE_UNTIL", "NON_REFUNDABLE", "PARTIAL_REFUND"]
    refundable: bool
    free_cancel_until: Optional[str] = None
    penalty_amount: str = Field(pattern=MONEY_PATTERN)


class RoomOffer(BaseModel):
    room_offer_id: str
    room_type: str
    floor: int = Field(ge=0)
    smoking_allowed: bool
    quiet_room: bool
    beds: int = Field(ge=1)
    max_guests: int = Field(ge=1)
    check_in_date: str
    check_out_date: str
    rooms_remaining: int = Field(ge=0)
    rate_total: str = Field(pattern=MONEY_PATTERN, description="Total rate for the stay in CNY.")
    currency: str = Field(default=CURRENCY)
    fare_rule_id: str
    cancellation_policy: CancellationPolicy


class HotelPropertyOffer(BaseModel):
    hotel_code: str
    name: str
    city: str
    latitude: float
    longitude: float
    anchor_poi_code: str = Field(description="POI the published distance_km is measured to.")
    distance_km: float = Field(ge=0)
    star_rating: int
    check_in_time: str = Field(description="Local check-in time, e.g. 14:00.")
    check_out_time: str = Field(description="Local check-out time, e.g. 12:00.")
    room_offers: List[RoomOffer]


class VenueSlot(BaseModel):
    slot_id: str
    date: str
    start_at: str
    end_at: str
    capacity_remaining: int = Field(ge=0)
    price_amount: str = Field(pattern=MONEY_PATTERN)
    currency: str = Field(default=CURRENCY)


class VenueInventory(BaseModel):
    venue_code: str
    name: str
    city: str
    latitude: float
    longitude: float
    category: str
    slots: List[VenueSlot]


class PenaltyTier(BaseModel):
    hours_before_departure_from: int = Field(ge=0)
    hours_before_departure_to: int = Field(ge=1)
    penalty_percent: int = Field(ge=0, le=100)
    flat_fee: str = Field(pattern=MONEY_PATTERN)


class FareRule(BaseModel):
    rule_id: str
    segment_type: Literal["rail", "hotel"]
    class_code: Optional[str] = None
    policy_code: Literal["RAIL_TIERED_REFUND", "REFUNDABLE_UNTIL"]
    refundable: bool
    free_cancel_until: Optional[str] = None
    penalty_tiers: List[PenaltyTier]


class SegmentAssignment(BaseModel):
    carriage: Optional[str] = None
    seat: Optional[str] = None
    seat_position: Optional[str] = None
    room_offer_id: Optional[str] = None
    room_number: Optional[str] = None
    floor: Optional[int] = None
    room_type: Optional[str] = None
    smoking_allowed: Optional[bool] = None
    quiet_room: Optional[bool] = None
    beds: Optional[int] = None


class TravelSegment(BaseModel):
    segment_id: str
    segment_type: Literal["rail", "hotel"]
    status: Literal["active", "released", "consumed", "replaced"]
    service_code: Optional[str] = None
    operating_date: Optional[str] = None
    origin_station_code: Optional[str] = None
    destination_station_code: Optional[str] = None
    departure_at: Optional[str] = None
    arrival_at: Optional[str] = None
    class_code: Optional[str] = None
    seat_position: Optional[str] = None
    start_at: Optional[str] = Field(
        default=None, description="Instant the segment's service begins, used for release/consume rules."
    )
    hotel_code: Optional[str] = None
    check_in_date: Optional[str] = None
    check_out_date: Optional[str] = None
    assignment: Optional[SegmentAssignment] = None
    amount: str = Field(pattern=MONEY_PATTERN)
    currency: str = Field(default=CURRENCY)
    fare_rule_id: str
    replaces: Optional[str] = None
    replaced_by: Optional[str] = None
    change_reason: Optional[str] = None
    price_delta: Optional[str] = Field(default=None, pattern=SIGNED_MONEY_PATTERN)


class CancellationInfo(BaseModel):
    cancelled_at: str
    reason: str
    refund_estimate: str = Field(pattern=MONEY_PATTERN)


class TravelBooking(BaseModel):
    booking_ref: str
    principal_ref: str
    coordinator_ref: str
    traveler_name: str
    status: Literal["held", "confirmed", "cancelled", "expired"]
    version: int = Field(ge=1)
    created_at: str
    updated_at: str
    hold_expires_at: Optional[str] = None
    required_arrival_by: Optional[str] = None
    segments: List[TravelSegment]
    total_amount: str = Field(pattern=MONEY_PATTERN)
    currency: str = Field(default=CURRENCY)
    cancellation: Optional[CancellationInfo] = None


# --------------------------------------------------------------------------------------
# Opening fixtures (reference data and on-sale inventory)
# --------------------------------------------------------------------------------------
def _default_stations() -> Dict[str, Station]:
    rows = [
        Station(
            station_code="SHA-HQ",
            name="Shanghai Hongqiao Railway Station",
            city="Shanghai",
            latitude=31.1942,
            longitude=121.3206,
        ),
        Station(
            station_code="HGH-EAST",
            name="Hangzhou East Railway Station",
            city="Hangzhou",
            latitude=30.2908,
            longitude=120.2127,
        ),
    ]
    return {row.station_code: row for row in rows}


def _default_airports() -> Dict[str, Airport]:
    rows = [
        Airport(airport_code="SHA", name="Shanghai Hongqiao International Airport", city="Shanghai", latitude=31.1979, longitude=121.3363),
        Airport(airport_code="PVG", name="Shanghai Pudong International Airport", city="Shanghai", latitude=31.1443, longitude=121.8083),
        Airport(airport_code="PEK", name="Beijing Capital International Airport", city="Beijing", latitude=40.0799, longitude=116.6031),
        Airport(airport_code="CAN", name="Guangzhou Baiyun International Airport", city="Guangzhou", latitude=23.3924, longitude=113.2988),
    ]
    return {row.airport_code: row for row in rows}


def _default_pois() -> Dict[str, Poi]:
    rows = [
        Poi(
            poi_code="POI-HZ-SUMMIT",
            name="West Lake Tech Summit Venue",
            city="Hangzhou",
            latitude=30.2645,
            longitude=120.1512,
        )
    ]
    return {row.poi_code: row for row in rows}


def _seat_class(code: str, name: str, fare: str, seats: int, quiet: bool,
                quiet_code: Optional[str], positions: List[str], rule_id: str) -> SeatClass:
    return SeatClass(
        class_code=code,
        class_name=name,
        fare_amount=fare,
        currency=CURRENCY,
        seats_remaining=seats,
        quiet_carriage=quiet,
        quiet_carriage_code=quiet_code,
        seat_positions_available=positions,
        fare_rule_id=rule_id,
    )


def _default_rail_services() -> Dict[str, RailServiceOffer]:
    blueprints = [
        ("G7301", "08:12:00", "09:00:00", 48, [
            _seat_class("BUSINESS", "Business Class", "218.00", 4, True, "03", ["WINDOW", "AISLE"], "RAIL-BUSINESS-2026"),
            _seat_class("FIRST", "First Class", "117.00", 8, True, "03", ["WINDOW", "AISLE"], "RAIL-FIRST-2026"),
            _seat_class("SECOND", "Second Class", "73.00", 20, False, None, ["WINDOW", "AISLE", "MIDDLE"], "RAIL-SECOND-2026"),
        ]),
        ("G7307", "10:48:00", "11:36:00", 48, [
            _seat_class("FIRST", "First Class", "117.00", 8, True, "03", ["WINDOW", "AISLE"], "RAIL-FIRST-2026"),
            _seat_class("SECOND", "Second Class", "73.00", 20, False, None, ["WINDOW", "AISLE", "MIDDLE"], "RAIL-SECOND-2026"),
        ]),
        ("G7315", "11:52:00", "12:40:00", 48, [
            _seat_class("FIRST", "First Class", "126.00", 8, True, "03", ["WINDOW", "AISLE"], "RAIL-FIRST-2026"),
            _seat_class("SECOND", "Second Class", "78.00", 20, False, None, ["WINDOW", "AISLE", "MIDDLE"], "RAIL-SECOND-2026"),
        ]),
    ]
    offers: List[RailServiceOffer] = []
    for service_code, dep, arr, duration, classes in blueprints:
        operating_date = "2026-09-25"
        offers.append(
            RailServiceOffer(
                offer_id="{0}-{1}".format(service_code, operating_date),
                service_code=service_code,
                operating_date=operating_date,
                origin_station_code="SHA-HQ",
                origin_station_name="Shanghai Hongqiao Railway Station",
                destination_station_code="HGH-EAST",
                destination_station_name="Hangzhou East Railway Station",
                departure_at="{0}T{1}+08:00".format(operating_date, dep),
                arrival_at="{0}T{1}+08:00".format(operating_date, arr),
                duration_minutes=duration,
                seat_classes=classes,
            )
        )
    return {offer.offer_id: offer for offer in offers}


def _default_flight_offers() -> Dict[str, FlightOffer]:
    rows = [
        FlightOffer(
            flight_id="MU5101-2026-09-25",
            carrier_code="MU",
            flight_number="5101",
            operating_date="2026-09-25",
            origin_airport_iata="SHA",
            destination_airport_iata="PEK",
            departure_at="2026-09-25T08:00:00+08:00",
            arrival_at="2026-09-25T10:15:00+08:00",
            duration="PT2H15M",
            stops=0,
            travel_class="BUSINESS",
            price=FlightPrice(currency=CURRENCY, total="1450.00"),
            refundable=True,
        ),
        FlightOffer(
            flight_id="MU5102-2026-09-25",
            carrier_code="MU",
            flight_number="5102",
            operating_date="2026-09-25",
            origin_airport_iata="SHA",
            destination_airport_iata="PEK",
            departure_at="2026-09-25T13:00:00+08:00",
            arrival_at="2026-09-25T15:20:00+08:00",
            duration="PT2H20M",
            stops=0,
            travel_class="ECONOMY",
            price=FlightPrice(currency=CURRENCY, total="620.00"),
            refundable=False,
        ),
        FlightOffer(
            flight_id="CZ3522-2026-09-25",
            carrier_code="CZ",
            flight_number="3522",
            operating_date="2026-09-25",
            origin_airport_iata="PVG",
            destination_airport_iata="CAN",
            departure_at="2026-09-25T09:20:00+08:00",
            arrival_at="2026-09-25T11:45:00+08:00",
            duration="PT2H25M",
            stops=0,
            travel_class="ECONOMY",
            price=FlightPrice(currency=CURRENCY, total="780.00"),
            refundable=True,
        ),
    ]
    return {row.flight_id: row for row in rows}


def _default_hotels() -> Dict[str, HotelPropertyOffer]:
    westlake_rooms = [
        RoomOffer(
            room_offer_id="ROOM-14F-01",
            room_type="DELUXE_KING",
            floor=14,
            smoking_allowed=False,
            quiet_room=True,
            beds=1,
            max_guests=2,
            check_in_date="2026-09-25",
            check_out_date="2026-09-26",
            rooms_remaining=1,
            rate_total="1180.00",
            currency=CURRENCY,
            fare_rule_id="HTL-REFUNDABLE-2026",
            cancellation_policy=CancellationPolicy(
                policy_code="REFUNDABLE_UNTIL",
                refundable=True,
                free_cancel_until="2026-09-24T18:00:00+08:00",
                penalty_amount="1180.00",
            ),
        )
    ]
    lakeside_rooms = [
        RoomOffer(
            room_offer_id="ROOM-08F-01",
            room_type="STANDARD_TWIN",
            floor=8,
            smoking_allowed=True,
            quiet_room=False,
            beds=2,
            max_guests=2,
            check_in_date="2026-09-25",
            check_out_date="2026-09-26",
            rooms_remaining=3,
            rate_total="620.00",
            currency=CURRENCY,
            fare_rule_id="HTL-REFUNDABLE-2026",
            cancellation_policy=CancellationPolicy(
                policy_code="REFUNDABLE_UNTIL",
                refundable=True,
                free_cancel_until="2026-09-24T18:00:00+08:00",
                penalty_amount="620.00",
            ),
        )
    ]
    rows = [
        HotelPropertyOffer(
            hotel_code="HTL-WESTLAKE-12",
            name="West Lake Grand Hotel",
            city="Hangzhou",
            latitude=30.2611,
            longitude=120.1450,
            anchor_poi_code="POI-HZ-SUMMIT",
            distance_km=1.1,
            star_rating=5,
            check_in_time="14:00",
            check_out_time="12:00",
            room_offers=westlake_rooms,
        ),
        HotelPropertyOffer(
            hotel_code="HTL-LAKESIDE-08",
            name="Lakeside Business Hotel",
            city="Hangzhou",
            latitude=30.2795,
            longitude=120.1310,
            anchor_poi_code="POI-HZ-SUMMIT",
            distance_km=3.4,
            star_rating=3,
            check_in_time="14:00",
            check_out_time="12:00",
            room_offers=lakeside_rooms,
        ),
    ]
    return {row.hotel_code: row for row in rows}


def _default_venues() -> Dict[str, VenueInventory]:
    rows = [
        VenueInventory(
            venue_code="POI-HZ-SUMMIT",
            name="West Lake Tech Summit Venue",
            city="Hangzhou",
            latitude=30.2645,
            longitude=120.1512,
            category="CONFERENCE_VENUE",
            slots=[
                VenueSlot(
                    slot_id="SLOT-HZ-0925-AM",
                    date="2026-09-25",
                    start_at="2026-09-25T09:00:00+08:00",
                    end_at="2026-09-25T12:00:00+08:00",
                    capacity_remaining=120,
                    price_amount="0.00",
                    currency=CURRENCY,
                ),
                VenueSlot(
                    slot_id="SLOT-HZ-0925-PM",
                    date="2026-09-25",
                    start_at="2026-09-25T13:00:00+08:00",
                    end_at="2026-09-25T18:00:00+08:00",
                    capacity_remaining=80,
                    price_amount="0.00",
                    currency=CURRENCY,
                ),
            ],
        )
    ]
    return {row.venue_code: row for row in rows}


def _rail_tiers() -> List[PenaltyTier]:
    return [
        PenaltyTier(hours_before_departure_from=48, hours_before_departure_to=100000, penalty_percent=0, flat_fee="0.00"),
        PenaltyTier(hours_before_departure_from=24, hours_before_departure_to=48, penalty_percent=10, flat_fee="0.00"),
        PenaltyTier(hours_before_departure_from=0, hours_before_departure_to=24, penalty_percent=20, flat_fee="2.00"),
    ]


def _default_fare_rules() -> Dict[str, FareRule]:
    rows = [
        FareRule(rule_id="RAIL-BUSINESS-2026", segment_type="rail", class_code="BUSINESS",
                 policy_code="RAIL_TIERED_REFUND", refundable=True, free_cancel_until=None, penalty_tiers=_rail_tiers()),
        FareRule(rule_id="RAIL-FIRST-2026", segment_type="rail", class_code="FIRST",
                 policy_code="RAIL_TIERED_REFUND", refundable=True, free_cancel_until=None, penalty_tiers=_rail_tiers()),
        FareRule(rule_id="RAIL-SECOND-2026", segment_type="rail", class_code="SECOND",
                 policy_code="RAIL_TIERED_REFUND", refundable=True, free_cancel_until=None, penalty_tiers=_rail_tiers()),
        FareRule(rule_id="HTL-REFUNDABLE-2026", segment_type="hotel", class_code=None,
                 policy_code="REFUNDABLE_UNTIL", refundable=True,
                 free_cancel_until="2026-09-24T18:00:00+08:00",
                 penalty_tiers=[PenaltyTier(hours_before_departure_from=0, hours_before_departure_to=100000,
                                            penalty_percent=100, flat_fee="0.00")]),
    ]
    return {row.rule_id: row for row in rows}


# --------------------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------------------
class TransitStayHubState(BaseModel):
    current_time: str = "2026-09-24T01:00:00+00:00"
    coordinator_ref: str = "CON-SH-04"
    currency: str = CURRENCY
    stations: Dict[str, Station] = Field(default_factory=_default_stations)
    airports: Dict[str, Airport] = Field(default_factory=_default_airports)
    pois: Dict[str, Poi] = Field(default_factory=_default_pois)
    rail_services: Dict[str, RailServiceOffer] = Field(default_factory=_default_rail_services)
    flight_offers: Dict[str, FlightOffer] = Field(default_factory=_default_flight_offers)
    hotels: Dict[str, HotelPropertyOffer] = Field(default_factory=_default_hotels)
    venues: Dict[str, VenueInventory] = Field(default_factory=_default_venues)
    fare_rules: Dict[str, FareRule] = Field(default_factory=_default_fare_rules)
    bookings: Dict[str, TravelBooking] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    Station,
    Airport,
    Poi,
    SeatClass,
    RailServiceOffer,
    FlightPrice,
    FlightOffer,
    CancellationPolicy,
    RoomOffer,
    HotelPropertyOffer,
    VenueSlot,
    VenueInventory,
    PenaltyTier,
    FareRule,
    SegmentAssignment,
    TravelSegment,
    CancellationInfo,
    TravelBooking,
    TransitStayHubState,
]


# --------------------------------------------------------------------------------------
# State helpers shared by tools and the advance hook
# --------------------------------------------------------------------------------------
def _release_in_state(state: TransitStayHubState, segment: TravelSegment) -> None:
    """Return one reserved unit to dated inventory. Called at most once per segment."""
    if segment.segment_type == "rail":
        for offer in state.rail_services.values():
            if offer.service_code == segment.service_code and offer.operating_date == segment.operating_date:
                for seat_class in offer.seat_classes:
                    if seat_class.class_code == segment.class_code:
                        seat_class.seats_remaining += 1
                        return
        return
    hotel = state.hotels.get(segment.hotel_code or "")
    if hotel is None:
        return
    room_offer_id = segment.assignment.room_offer_id if segment.assignment else None
    for room in hotel.room_offers:
        if room.room_offer_id == room_offer_id:
            room.rooms_remaining += 1
            return


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class TransitStayHub:
    """OTA travel desk for Horizon Executive Mobility & Life Concierge."""

    def __init__(self, config: dict):
        self.config = TransitStayHubState(**config)

    # ---------------------------- internal plumbing ----------------------------
    def _now(self) -> datetime:
        return _instant(self.config.current_time, "current_time")

    def _now_text(self) -> str:
        return _format_instant(self._now())

    def _run_read(self, action) -> dict:
        try:
            return action()
        except _Refusal as exc:
            return exc.payload

    def _run_write(self, action) -> dict:
        snapshot = self.config.model_copy(deep=True)
        try:
            result = action()
        except _Refusal as exc:
            self.config = snapshot
            return exc.payload
        except Exception as exc:  # noqa: BLE001 - any failure must leave state untouched
            self.config = snapshot
            return {"error": {"code": "INVALID_REQUEST", "message": str(exc), "field": None}}
        try:
            self.config = TransitStayHubState.model_validate(self.config.model_dump())
        except Exception as exc:  # noqa: BLE001
            self.config = snapshot
            return {"error": {"code": "STATE_VALIDATION_FAILED", "message": str(exc), "field": None}}
        return result

    def _effective_status(self, booking: TravelBooking) -> str:
        if booking.status == "held" and booking.hold_expires_at:
            if self._now() > _instant(booking.hold_expires_at, "hold_expires_at"):
                return "expired"
        return booking.status

    def _find_rail(self, service_code: str, operating_date: str) -> Optional[RailServiceOffer]:
        offer = self.config.rail_services.get("{0}-{1}".format(service_code, operating_date))
        if offer is not None and offer.service_code == service_code and offer.operating_date == operating_date:
            return offer
        for offer_id in sorted(self.config.rail_services):
            candidate = self.config.rail_services[offer_id]
            if candidate.service_code == service_code and candidate.operating_date == operating_date:
                return candidate
        return None

    def _next_booking_ref(self) -> str:
        highest = 0
        for ref in self.config.bookings:
            suffix = ref.rsplit("-", 1)[-1]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
        candidate = highest + 1
        while "TSB-2026-{0:04d}".format(candidate) in self.config.bookings:
            candidate += 1
        return "TSB-2026-{0:04d}".format(candidate)

    @staticmethod
    def _next_segment_id(booking: TravelBooking) -> str:
        highest = 0
        for segment in booking.segments:
            suffix = segment.segment_id.rsplit("-", 1)[-1]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
        return "SEG-{0}".format(highest + 1)

    def _allocated_rail_seats(self, service_code: str, operating_date: str, class_code: str) -> int:
        taken = 0
        for ref in self.config.bookings:
            for segment in self.config.bookings[ref].segments:
                if (
                    segment.segment_type == "rail"
                    and segment.status in ("active", "consumed")
                    and segment.service_code == service_code
                    and segment.operating_date == operating_date
                    and segment.class_code == class_code
                ):
                    taken += 1
        return taken

    def _allocated_rooms(self, hotel_code: str, room_offer_id: str) -> int:
        taken = 0
        for ref in self.config.bookings:
            for segment in self.config.bookings[ref].segments:
                if (
                    segment.segment_type == "hotel"
                    and segment.status in ("active", "consumed")
                    and segment.hotel_code == hotel_code
                    and segment.assignment is not None
                    and segment.assignment.room_offer_id == room_offer_id
                ):
                    taken += 1
        return taken

    @staticmethod
    def _local_start(day: str, hhmm: str) -> datetime:
        parsed = date.fromisoformat(day)
        hours_text, minutes_text = hhmm.split(":")
        return datetime(parsed.year, parsed.month, parsed.day, int(hours_text), int(minutes_text), tzinfo=SHANGHAI_TZ)

    # ---------------------------- item parsing ----------------------------
    @staticmethod
    def _require_str(item: dict, key: str, ctx: str) -> str:
        value = item.get(key)
        if not isinstance(value, str) or value == "":
            raise _Refusal(
                "MISSING_ITEM_FIELD" if key not in item or item.get(key) is None else "INVALID_ITEM_FIELD",
                "{0}.{1} must be a non-empty string.".format(ctx, key),
                "{0}.{1}".format(ctx, key),
            )
        return value

    @staticmethod
    def _optional_bool(item: dict, key: str, ctx: str, default: bool = False) -> bool:
        value = item.get(key)
        if value is None:
            return default
        if not isinstance(value, bool):
            raise _Refusal("INVALID_ITEM_FIELD", "{0}.{1} must be a boolean.".format(ctx, key), "{0}.{1}".format(ctx, key))
        return value

    @staticmethod
    def _optional_int(item: dict, key: str, ctx: str) -> Optional[int]:
        value = item.get(key)
        if value is None:
            return None
        if type(value) is not int:
            raise _Refusal("INVALID_ITEM_FIELD", "{0}.{1} must be an integer.".format(ctx, key), "{0}.{1}".format(ctx, key))
        return value

    @staticmethod
    def _optional_number(item: dict, key: str, ctx: str) -> Optional[float]:
        value = item.get(key)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _Refusal(
                "INVALID_ITEM_FIELD",
                "{0}.{1} must be a number of kilometres.".format(ctx, key),
                "{0}.{1}".format(ctx, key),
            )
        number = float(value)
        if not math.isfinite(number):
            raise _Refusal("INVALID_ITEM_FIELD", "{0}.{1} must be a finite number.".format(ctx, key), "{0}.{1}".format(ctx, key))
        return number

    def _parse_item(self, item, ctx: str) -> dict:
        if not isinstance(item, dict):
            raise _Refusal("INVALID_ITEM", "{0} must be an object with a segment_type.".format(ctx), ctx)
        segment_type = item.get("segment_type")
        if not isinstance(segment_type, str) or segment_type not in ("rail", "hotel"):
            raise _Refusal(
                "INVALID_ITEM",
                "{0}.segment_type must be rail or hotel.".format(ctx),
                "{0}.segment_type".format(ctx),
            )
        if segment_type == "rail":
            service_code = self._require_str(item, "service_code", ctx)
            operating_date = self._require_str(item, "operating_date", ctx)
            _strict_date(operating_date, "{0}.operating_date".format(ctx))
            class_code = self._require_str(item, "class_code", ctx)
            if class_code not in RAIL_CLASSES:
                raise _Refusal(
                    "UNSUPPORTED_CLASS",
                    "{0}.class_code must be BUSINESS, FIRST or SECOND.".format(ctx),
                    "{0}.class_code".format(ctx),
                )
            quiet_carriage = self._optional_bool(item, "quiet_carriage", ctx)
            seat_position = item.get("seat_position")
            if seat_position is not None:
                if not isinstance(seat_position, str) or seat_position not in SEAT_POSITIONS:
                    raise _Refusal(
                        "INVALID_SEAT_POSITION",
                        "{0}.seat_position must be WINDOW, AISLE or MIDDLE.".format(ctx),
                        "{0}.seat_position".format(ctx),
                    )
            return {
                "segment_type": "rail",
                "service_code": service_code,
                "operating_date": operating_date,
                "class_code": class_code,
                "quiet_carriage": quiet_carriage,
                "seat_position": seat_position,
                "dedupe_key": ("rail", service_code, operating_date),
            }
        hotel_code = self._require_str(item, "hotel_code", ctx)
        check_in_date = self._require_str(item, "check_in_date", ctx)
        check_out_date = self._require_str(item, "check_out_date", ctx)
        start = _strict_date(check_in_date, "{0}.check_in_date".format(ctx))
        end = _strict_date(check_out_date, "{0}.check_out_date".format(ctx))
        if end <= start:
            raise _Refusal(
                "INVALID_DATE_RANGE",
                "{0}.check_out_date {1} must be after check_in_date {2}.".format(ctx, check_out_date, check_in_date),
                "{0}.check_out_date".format(ctx),
            )
        return {
            "segment_type": "hotel",
            "hotel_code": hotel_code,
            "check_in_date": check_in_date,
            "check_out_date": check_out_date,
            "min_floor": self._optional_int(item, "min_floor", ctx),
            "nonsmoking_only": self._optional_bool(item, "nonsmoking_only", ctx),
            "quiet_room": self._optional_bool(item, "quiet_room", ctx),
            "max_distance_km": self._optional_number(item, "max_distance_km", ctx),
            "dedupe_key": ("hotel", check_in_date, check_out_date),
        }

    # ---------------------------- reservation ----------------------------
    def _reserve_rail(self, spec: dict, bound: Optional[datetime], now: datetime, ctx: str) -> TravelSegment:
        offer = self._find_rail(spec["service_code"], spec["operating_date"])
        if offer is None:
            raise _Refusal(
                "UNKNOWN_SERVICE",
                "No rail service {0} on {1} is on sale at this desk.".format(spec["service_code"], spec["operating_date"]),
                "{0}.service_code".format(ctx),
            )
        departure = _instant(offer.departure_at, "departure_at")
        if departure <= now:
            raise _Refusal(
                "DEPARTURE_IN_PAST",
                "Rail {0} departs at {1}, which is not after current_time {2}.".format(
                    offer.service_code, offer.departure_at, self.config.current_time
                ),
                "{0}.service_code".format(ctx),
            )
        seat_class = None
        for candidate in offer.seat_classes:
            if candidate.class_code == spec["class_code"]:
                seat_class = candidate
                break
        if seat_class is None:
            raise _Refusal(
                "UNKNOWN_CLASS",
                "Rail {0} on {1} has no {2} inventory; available classes are {3}.".format(
                    offer.service_code, offer.operating_date, spec["class_code"],
                    ", ".join(item.class_code for item in offer.seat_classes),
                ),
                "{0}.class_code".format(ctx),
            )
        if seat_class.seats_remaining <= 0:
            raise _Refusal(
                "SOLD_OUT",
                "Rail {0} {1} on {2} has no seats remaining.".format(offer.service_code, seat_class.class_code, offer.operating_date),
                "{0}.class_code".format(ctx),
            )
        if spec["quiet_carriage"] and not seat_class.quiet_carriage:
            raise _Refusal(
                "CONSTRAINT_VIOLATION",
                "Rail {0} {1} has no quiet carriage; only quiet-carriage classes can satisfy quiet_carriage=true.".format(
                    offer.service_code, seat_class.class_code
                ),
                "{0}.quiet_carriage".format(ctx),
            )
        position = spec["seat_position"]
        if position is not None and position not in seat_class.seat_positions_available:
            raise _Refusal(
                "CONSTRAINT_VIOLATION",
                "Rail {0} {1} offers seat positions {2}; {3} is unavailable.".format(
                    offer.service_code, seat_class.class_code,
                    ", ".join(seat_class.seat_positions_available), position
                ),
                "{0}.seat_position".format(ctx),
            )
        if bound is not None:
            arrival = _instant(offer.arrival_at, "arrival_at")
            if arrival > bound:
                raise _Refusal(
                    "ARRIVAL_BOUND_VIOLATION",
                    "Rail {0} arrives at {1} after the station-arrival bound {2}.".format(
                        offer.service_code, offer.arrival_at, _format_instant(bound)
                    ),
                    "{0}.service_code".format(ctx),
                )
        assigned_position = position or "WINDOW"
        taken = self._allocated_rail_seats(offer.service_code, offer.operating_date, seat_class.class_code)
        seat_class.seats_remaining -= 1
        carriage = seat_class.quiet_carriage_code or "01"
        seat = "{0:02d}{1}".format(taken + 1, SEAT_LETTERS[assigned_position])
        return TravelSegment(
            segment_id="",
            segment_type="rail",
            status="active",
            service_code=offer.service_code,
            operating_date=offer.operating_date,
            origin_station_code=offer.origin_station_code,
            destination_station_code=offer.destination_station_code,
            departure_at=offer.departure_at,
            arrival_at=offer.arrival_at,
            class_code=seat_class.class_code,
            seat_position=assigned_position,
            start_at=offer.departure_at,
            assignment=SegmentAssignment(carriage=carriage, seat=seat, seat_position=assigned_position),
            amount=seat_class.fare_amount,
            currency=seat_class.currency,
            fare_rule_id=seat_class.fare_rule_id,
        )

    def _reserve_hotel(self, spec: dict, now: datetime, ctx: str,
                       released_room_offer_id: Optional[str] = None) -> TravelSegment:
        hotel = self.config.hotels.get(spec["hotel_code"])
        if hotel is None:
            raise _Refusal(
                "UNKNOWN_HOTEL",
                "No hotel property {0} is on sale at this desk.".format(spec["hotel_code"]),
                "{0}.hotel_code".format(ctx),
            )
        if _strict_date(spec["check_in_date"], "{0}.check_in_date".format(ctx)) < now.date():
            raise _Refusal(
                "STAY_IN_PAST",
                "The requested stay starts on {0}, before the current local date {1}.".format(
                    spec["check_in_date"], now.date().isoformat()
                ),
                "{0}.check_in_date".format(ctx),
            )
        covering = [
            room for room in hotel.room_offers
            if room.check_in_date <= spec["check_in_date"] and room.check_out_date >= spec["check_out_date"]
        ]
        if not covering:
            raise _Refusal(
                "NO_ROOM_INVENTORY",
                "Hotel {0} has no room inventory covering {1} to {2}.".format(
                    hotel.hotel_code, spec["check_in_date"], spec["check_out_date"]
                ),
                "{0}.hotel_code".format(ctx),
            )
        matching = []
        rejected = []
        for room in covering:
            reasons = []
            if spec["min_floor"] is not None and room.floor < spec["min_floor"]:
                reasons.append("floor {0} is below min_floor {1}".format(room.floor, spec["min_floor"]))
            if spec["nonsmoking_only"] and room.smoking_allowed:
                reasons.append("room allows smoking")
            if spec["quiet_room"] and not room.quiet_room:
                reasons.append("room is not a quiet room")
            if spec["max_distance_km"] is not None and hotel.distance_km > spec["max_distance_km"]:
                reasons.append(
                    "property is {0} km from {1}, above max_distance_km {2}".format(
                        hotel.distance_km, hotel.anchor_poi_code, spec["max_distance_km"]
                    )
                )
            if reasons:
                rejected.append("{0}: {1}".format(room.room_offer_id, ", ".join(reasons)))
            else:
                matching.append(room)
        if not matching:
            raise _Refusal(
                "CONSTRAINT_VIOLATION",
                "No room at {0} meets the supplied constraints ({1}).".format(hotel.hotel_code, "; ".join(rejected)),
                ctx,
            )
        available = [
            room for room in matching
            if room.rooms_remaining > 0 or room.room_offer_id == released_room_offer_id
        ]
        if not available:
            raise _Refusal(
                "SOLD_OUT",
                "Every matching room at {0} for {1} to {2} is sold out.".format(
                    hotel.hotel_code, spec["check_in_date"], spec["check_out_date"]
                ),
                "{0}.hotel_code".format(ctx),
            )
        room = min(available, key=lambda item: (_amount(item.rate_total), item.floor, item.room_offer_id))
        taken = self._allocated_rooms(hotel.hotel_code, room.room_offer_id)
        if room.rooms_remaining > 0:
            room.rooms_remaining -= 1
        room_number = "{0}{1:02d}".format(room.floor, taken + 1)
        start_at = _format_instant(self._local_start(spec["check_in_date"], hotel.check_in_time))
        return TravelSegment(
            segment_id="",
            segment_type="hotel",
            status="active",
            hotel_code=hotel.hotel_code,
            check_in_date=spec["check_in_date"],
            check_out_date=spec["check_out_date"],
            start_at=start_at,
            assignment=SegmentAssignment(
                room_offer_id=room.room_offer_id,
                room_number=room_number,
                floor=room.floor,
                room_type=room.room_type,
                smoking_allowed=room.smoking_allowed,
                quiet_room=room.quiet_room,
                beds=room.beds,
            ),
            amount=room.rate_total,
            currency=room.currency,
            fare_rule_id=room.fare_rule_id,
        )

    def _check_duplicate(self, principal_ref: str, specs: List[dict], exclude_booking: Optional[str] = None) -> None:
        for ref in sorted(self.config.bookings):
            if ref == exclude_booking:
                continue
            booking = self.config.bookings[ref]
            if booking.principal_ref != principal_ref:
                continue
            if self._effective_status(booking) not in ("held", "confirmed"):
                continue
            for segment in booking.segments:
                if segment.status != "active":
                    continue
                for spec in specs:
                    if spec["segment_type"] == "rail" and segment.segment_type == "rail":
                        if (
                            segment.service_code == spec["service_code"]
                            and segment.operating_date == spec["operating_date"]
                        ):
                            raise _Refusal(
                                "DUPLICATE_HOLD",
                                "Booking {0} already holds rail {1} on {2} for {3}; cancel it before holding again.".format(
                                    ref, spec["service_code"], spec["operating_date"], principal_ref
                                ),
                                "items",
                            )
                    if spec["segment_type"] == "hotel" and segment.segment_type == "hotel":
                        if (
                            segment.check_in_date < spec["check_out_date"]
                            and spec["check_in_date"] < segment.check_out_date
                        ):
                            raise _Refusal(
                                "DUPLICATE_HOLD",
                                "Booking {0} already holds the overlapping stay {1} to {2} for {3}; cancel it before holding again.".format(
                                    ref, segment.check_in_date, segment.check_out_date, principal_ref
                                ),
                                "items",
                            )

    # ---------------------------- serialisation ----------------------------
    @staticmethod
    def _seat_class_view(seat_class: SeatClass) -> dict:
        return {
            "class_code": seat_class.class_code,
            "class_name": seat_class.class_name,
            "fare_amount": seat_class.fare_amount,
            "currency": seat_class.currency,
            "seats_remaining": seat_class.seats_remaining,
            "quiet_carriage": seat_class.quiet_carriage,
            "quiet_carriage_code": seat_class.quiet_carriage_code,
            "seat_positions_available": list(seat_class.seat_positions_available),
            "fare_rule_id": seat_class.fare_rule_id,
        }

    @staticmethod
    def _flight_view(offer: FlightOffer) -> dict:
        return {
            "flight_id": offer.flight_id,
            "carrier_code": offer.carrier_code,
            "flight_number": offer.flight_number,
            "operating_date": offer.operating_date,
            "origin_airport_iata": offer.origin_airport_iata,
            "destination_airport_iata": offer.destination_airport_iata,
            "departure_at": offer.departure_at,
            "arrival_at": offer.arrival_at,
            "duration": offer.duration,
            "stops": offer.stops,
            "travel_class": offer.travel_class,
            "price": {"currency": offer.price.currency, "total": offer.price.total},
            "refundable": offer.refundable,
        }

    @staticmethod
    def _room_view(room: RoomOffer, matched: List[str], mismatched: List[str]) -> dict:
        return {
            "room_offer_id": room.room_offer_id,
            "room_type": room.room_type,
            "floor": room.floor,
            "smoking_allowed": room.smoking_allowed,
            "quiet_room": room.quiet_room,
            "beds": room.beds,
            "max_guests": room.max_guests,
            "check_in_date": room.check_in_date,
            "check_out_date": room.check_out_date,
            "rooms_remaining": room.rooms_remaining,
            "rate_total": room.rate_total,
            "currency": room.currency,
            "fare_rule_id": room.fare_rule_id,
            "cancellation_policy": {
                "policy_code": room.cancellation_policy.policy_code,
                "refundable": room.cancellation_policy.refundable,
                "free_cancel_until": room.cancellation_policy.free_cancel_until,
                "penalty_amount": room.cancellation_policy.penalty_amount,
            },
            "constraint_match": matched,
            "constraint_mismatch": mismatched,
            "matches_all_constraints": not mismatched,
        }

    @staticmethod
    def _segment_view(segment: TravelSegment) -> dict:
        return {
            "segment_id": segment.segment_id,
            "segment_type": segment.segment_type,
            "status": segment.status,
            "service_code": segment.service_code,
            "operating_date": segment.operating_date,
            "origin_station_code": segment.origin_station_code,
            "destination_station_code": segment.destination_station_code,
            "departure_at": segment.departure_at,
            "arrival_at": segment.arrival_at,
            "class_code": segment.class_code,
            "seat_position": segment.seat_position,
            "start_at": segment.start_at,
            "hotel_code": segment.hotel_code,
            "check_in_date": segment.check_in_date,
            "check_out_date": segment.check_out_date,
            "assignment": None if segment.assignment is None else segment.assignment.model_dump(),
            "amount": segment.amount,
            "currency": segment.currency,
            "fare_rule_id": segment.fare_rule_id,
            "replaces": segment.replaces,
            "replaced_by": segment.replaced_by,
            "change_reason": segment.change_reason,
            "price_delta": segment.price_delta,
        }

    def _booking_view(self, booking: TravelBooking) -> dict:
        return {
            "booking_ref": booking.booking_ref,
            "principal_ref": booking.principal_ref,
            "coordinator_ref": booking.coordinator_ref,
            "traveler_name": booking.traveler_name,
            "status": self._effective_status(booking),
            "version": booking.version,
            "created_at": booking.created_at,
            "updated_at": booking.updated_at,
            "hold_expires_at": booking.hold_expires_at,
            "required_arrival_by": booking.required_arrival_by,
            "segments": [self._segment_view(segment) for segment in booking.segments],
            "total_amount": booking.total_amount,
            "currency": booking.currency,
            "cancellation": None if booking.cancellation is None else {
                "cancelled_at": booking.cancellation.cancelled_at,
                "reason": booking.cancellation.reason,
                "refund_estimate": booking.cancellation.refund_estimate,
            },
        }

    # ---------------------------- tool 1: search rail and flights ----------------------------
    @tool
    def search_rail_and_flights(
        self,
        origin_code: str,
        destination_code: str,
        travel_date: str,
        mode: Literal["rail", "flight", "both"] = "both",
        travel_class: Optional[Literal["BUSINESS", "FIRST", "SECOND", "ECONOMY", "PREMIUM_ECONOMY"]] = None,
        quiet_carriage: Optional[bool] = None,
        seat_position: Optional[Literal["WINDOW", "AISLE", "MIDDLE"]] = None,
        earliest_departure: Optional[str] = None,
        required_arrival_by: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        sort: Literal["departure", "arrival", "price"] = "departure",
    ) -> dict:
        """Search dated rail and flight inventory for a route without changing inventory.

        Rail offers come from this desk's on-sale seat inventory and flights from its
        search-only offer list. Empty result lists are successful searches.

        Args:
            origin_code: Origin station code (e.g. SHA-HQ) or airport IATA code (e.g. SHA).
            destination_code: Destination station code (e.g. HGH-EAST) or airport IATA code.
            travel_date: Operating date as YYYY-MM-DD; must not be before today in Asia/Shanghai.
            mode: rail, flight or both; defaults to both.
            travel_class: Optional rail class (BUSINESS, FIRST, SECOND) or flight cabin (ECONOMY, PREMIUM_ECONOMY, BUSINESS, FIRST).
            quiet_carriage: When true, only rail seat classes with a quiet carriage are returned.
            seat_position: Optional rail filter WINDOW, AISLE or MIDDLE (A and F are window seats).
            earliest_departure: Optional 24-hour Asia/Shanghai HH:MM; earlier departures are dropped.
            required_arrival_by: Optional latest acceptable station arrival, e.g. 2026-09-25T12:22:00+08:00; annotates only.
            sort: departure, arrival or price; defaults to departure.

        Returns:
            A dict with travel_date, count, rail_offers and flight_offers. Each rail offer carries its matching seat classes plus arrival_slack_minutes and feasible against required_arrival_by.
        """
        return self._run_read(
            lambda: self._search_rail_flights(
                origin_code,
                destination_code,
                travel_date,
                mode,
                travel_class,
                quiet_carriage,
                seat_position,
                earliest_departure,
                required_arrival_by,
                sort,
            )
        )

    def _search_rail_flights(
        self,
        origin_code,
        destination_code,
        travel_date,
        mode,
        travel_class,
        quiet_carriage,
        seat_position,
        earliest_departure,
        required_arrival_by,
        sort,
    ) -> dict:
        now = self._now()
        for value, field in ((origin_code, "origin_code"), (destination_code, "destination_code")):
            if not isinstance(value, str) or value == "":
                raise _Refusal("UNKNOWN_LOCATION", "{0} must be a station or airport code.".format(field), field)
        known = set(self.config.stations) | set(self.config.airports)
        if origin_code not in known:
            raise _Refusal("UNKNOWN_LOCATION", "Unknown station or airport code {0}.".format(origin_code), "origin_code")
        if destination_code not in known:
            raise _Refusal("UNKNOWN_LOCATION", "Unknown station or airport code {0}.".format(destination_code), "destination_code")
        travel_day = _strict_date(travel_date, "travel_date")
        if travel_day < now.date():
            raise _Refusal(
                "DATE_IN_PAST",
                "travel_date {0} is before the current local date {1}.".format(travel_date, now.date().isoformat()),
                "travel_date",
            )
        if not isinstance(mode, str) or mode not in ("rail", "flight", "both"):
            raise _Refusal("INVALID_MODE", "mode must be rail, flight or both.", "mode")
        if not isinstance(sort, str) or sort not in ("departure", "arrival", "price"):
            raise _Refusal("INVALID_SORT", "sort must be departure, arrival or price.", "sort")
        if travel_class is not None:
            if not isinstance(travel_class, str) or travel_class not in RAIL_CLASSES + FLIGHT_CLASSES:
                raise _Refusal(
                    "UNSUPPORTED_CLASS",
                    "travel_class must be one of {0}.".format(", ".join(RAIL_CLASSES + FLIGHT_CLASSES)),
                    "travel_class",
                )
            if mode == "rail" and travel_class not in RAIL_CLASSES:
                raise _Refusal("UNSUPPORTED_CLASS", "Rail search supports BUSINESS, FIRST or SECOND.", "travel_class")
            if mode == "flight" and travel_class not in FLIGHT_CLASSES:
                raise _Refusal("UNSUPPORTED_CLASS", "Flight search supports ECONOMY, PREMIUM_ECONOMY, BUSINESS or FIRST.", "travel_class")
        if quiet_carriage is not None and not isinstance(quiet_carriage, bool):
            raise _Refusal("INVALID_ARGUMENT", "quiet_carriage must be a boolean.", "quiet_carriage")
        if seat_position is not None:
            if not isinstance(seat_position, str) or seat_position not in SEAT_POSITIONS:
                raise _Refusal("INVALID_ARGUMENT", "seat_position must be WINDOW, AISLE or MIDDLE.", "seat_position")
        earliest = None
        if earliest_departure is not None:
            if not isinstance(earliest_departure, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", earliest_departure):
                raise _Refusal("INVALID_TIME_FILTER", "earliest_departure must be a 24-hour HH:MM time.", "earliest_departure")
            hours_text, minutes_text = earliest_departure.split(":")
            earliest = datetime(2000, 1, 1, int(hours_text), int(minutes_text)).time()
        bound = None
        if required_arrival_by is not None:
            bound = _instant(required_arrival_by, "required_arrival_by")

        rail_rows = []
        if mode in ("rail", "both"):
            for offer_id in sorted(self.config.rail_services):
                offer = self.config.rail_services[offer_id]
                if offer.operating_date != travel_date:
                    continue
                if offer.origin_station_code != origin_code or offer.destination_station_code != destination_code:
                    continue
                departure = _instant(offer.departure_at, "departure_at")
                arrival = _instant(offer.arrival_at, "arrival_at")
                if earliest is not None and departure.timetz().replace(tzinfo=None) < earliest:
                    continue
                classes = []
                for seat_class in offer.seat_classes:
                    if seat_class.seats_remaining <= 0:
                        continue
                    if travel_class is not None and travel_class in RAIL_CLASSES and seat_class.class_code != travel_class:
                        continue
                    if travel_class is not None and travel_class not in RAIL_CLASSES:
                        continue
                    if quiet_carriage and not seat_class.quiet_carriage:
                        continue
                    if seat_position is not None and seat_position not in seat_class.seat_positions_available:
                        continue
                    classes.append(seat_class)
                if not classes:
                    continue
                slack = None
                feasible = None
                if bound is not None:
                    slack = int((bound - arrival).total_seconds() // 60)
                    feasible = slack >= 0
                payload = {
                    "service_code": offer.service_code,
                    "operating_date": offer.operating_date,
                    "origin_station_code": offer.origin_station_code,
                    "origin_station_name": offer.origin_station_name,
                    "destination_station_code": offer.destination_station_code,
                    "destination_station_name": offer.destination_station_name,
                    "departure_at": offer.departure_at,
                    "arrival_at": offer.arrival_at,
                    "duration_minutes": offer.duration_minutes,
                    "seat_classes": [self._seat_class_view(item) for item in classes],
                    "arrival_slack_minutes": slack,
                    "feasible": feasible,
                }
                lowest = min(_amount(item.fare_amount) for item in classes)
                if sort == "arrival":
                    key = (arrival, departure, offer.service_code)
                elif sort == "price":
                    key = (lowest, departure, offer.service_code)
                else:
                    key = (departure, arrival, offer.service_code)
                rail_rows.append((key, payload))
        rail_rows.sort(key=lambda row: row[0])

        flight_rows = []
        if mode in ("flight", "both"):
            for flight_id in sorted(self.config.flight_offers):
                offer = self.config.flight_offers[flight_id]
                if offer.operating_date != travel_date:
                    continue
                if offer.origin_airport_iata != origin_code or offer.destination_airport_iata != destination_code:
                    continue
                if travel_class is not None:
                    if travel_class not in FLIGHT_CLASSES or offer.travel_class != travel_class:
                        continue
                departure = _instant(offer.departure_at, "departure_at")
                arrival = _instant(offer.arrival_at, "arrival_at")
                if earliest is not None and departure.timetz().replace(tzinfo=None) < earliest:
                    continue
                payload = self._flight_view(offer)
                if sort == "arrival":
                    key = (arrival, departure, offer.flight_id)
                elif sort == "price":
                    key = (_amount(offer.price.total), departure, offer.flight_id)
                else:
                    key = (departure, arrival, offer.flight_id)
                flight_rows.append((key, payload))
        flight_rows.sort(key=lambda row: row[0])

        rail_offers = [row[1] for row in rail_rows]
        flight_offers = [row[1] for row in flight_rows]
        return {
            "travel_date": travel_date,
            "count": len(rail_offers) + len(flight_offers),
            "rail_offers": rail_offers,
            "flight_offers": flight_offers,
        }

    # ---------------------------- tool 2: search hotels and venues ----------------------------
    @tool
    def search_hotels_and_venues(
        self,
        anchor_poi: str,
        check_in: str,
        check_out: str,
        guests: int = 1,
        category: Literal["hotel", "venue"] = "hotel",
        min_floor: Optional[int] = None,
        nonsmoking_only: bool = False,
        quiet_only: bool = False,
        max_distance_km: Optional[float] = None,
    ) -> dict:
        """Search dated hotel room offers and venue slots around an anchor POI without changing inventory.

        Every returned room carries constraint_match/constraint_mismatch lists against the
        caller-supplied floor, smoking, quiet, distance and guest constraints, so a mismatch is
        visible instead of silently filtered out.

        Args:
            anchor_poi: Distance anchor POI code, e.g. POI-HZ-SUMMIT.
            check_in: Stay or visit start date YYYY-MM-DD.
            check_out: Stay or visit end date YYYY-MM-DD; must be after check_in.
            guests: Guest count of at least 1; defaults to 1 and drives guest_capacity and capacity_ok.
            category: hotel or venue; defaults to hotel.
            min_floor: Optional minimum room floor, e.g. 10 for the >= 10F rule.
            nonsmoking_only: When true, rooms that allow smoking are marked mismatched.
            quiet_only: When true, rooms that are not quiet rooms are marked mismatched.
            max_distance_km: Optional maximum published property distance from anchor_poi in km, e.g. 2.5.

        Returns:
            A dict with anchor_poi, check_in, check_out, guests, category plus hotels (properties with covering rooms, sorted best match, distance, rate) and venues (slots with capacity_ok).
        """
        return self._run_read(
            lambda: self._search_stays(
                anchor_poi,
                check_in,
                check_out,
                guests,
                category,
                min_floor,
                nonsmoking_only,
                quiet_only,
                max_distance_km,
            )
        )

    def _search_stays(self, anchor_poi, check_in, check_out, guests, category,
                      min_floor, nonsmoking_only, quiet_only, max_distance_km) -> dict:
        now = self._now()
        if not isinstance(anchor_poi, str) or anchor_poi == "":
            raise _Refusal("UNKNOWN_POI", "anchor_poi must be a POI code such as POI-HZ-SUMMIT.", "anchor_poi")
        if anchor_poi not in self.config.pois:
            raise _Refusal("UNKNOWN_POI", "Unknown POI code {0}.".format(anchor_poi), "anchor_poi")
        start = _strict_date(check_in, "check_in")
        end = _strict_date(check_out, "check_out")
        if end <= start:
            raise _Refusal(
                "INVALID_DATE_RANGE",
                "check_out {0} must be after check_in {1}.".format(check_out, check_in),
                "check_out",
            )
        if start < now.date():
            raise _Refusal(
                "STAY_IN_PAST",
                "The requested stay starts before the current date {0}.".format(now.date().isoformat()),
                "check_in",
            )
        if type(guests) is not int or guests < 1:
            raise _Refusal("INVALID_GUESTS", "guests must be an integer of at least 1.", "guests")
        if not isinstance(category, str) or category not in ("hotel", "venue"):
            raise _Refusal("INVALID_CATEGORY", "category must be hotel or venue.", "category")
        if min_floor is not None and type(min_floor) is not int:
            raise _Refusal("INVALID_ARGUMENT", "min_floor must be an integer floor number.", "min_floor")
        for value, field in ((nonsmoking_only, "nonsmoking_only"), (quiet_only, "quiet_only")):
            if value is not None and not isinstance(value, bool):
                raise _Refusal("INVALID_ARGUMENT", "{0} must be a boolean.".format(field), field)
        if max_distance_km is not None:
            if isinstance(max_distance_km, bool) or not isinstance(max_distance_km, (int, float)):
                raise _Refusal("INVALID_ARGUMENT", "max_distance_km must be a number of kilometres.", "max_distance_km")
            if not math.isfinite(float(max_distance_km)) or float(max_distance_km) < 0:
                raise _Refusal("INVALID_ARGUMENT", "max_distance_km must be a finite non-negative number.", "max_distance_km")
            max_distance_km = float(max_distance_km)

        hotels_out = []
        venues_out = []
        if category == "hotel":
            for hotel_code in sorted(self.config.hotels):
                hotel = self.config.hotels[hotel_code]
                if hotel.anchor_poi_code != anchor_poi:
                    continue
                rooms = []
                any_match = False
                lowest = None
                for room in hotel.room_offers:
                    if not (room.check_in_date <= check_in and room.check_out_date >= check_out):
                        continue
                    matched = []
                    mismatched = []
                    if min_floor is not None:
                        (matched if room.floor >= min_floor else mismatched).append("min_floor")
                    if nonsmoking_only:
                        (mismatched if room.smoking_allowed else matched).append("nonsmoking_only")
                    if quiet_only:
                        (matched if room.quiet_room else mismatched).append("quiet_only")
                    if max_distance_km is not None:
                        (matched if hotel.distance_km <= max_distance_km else mismatched).append("max_distance_km")
                    (matched if room.max_guests >= guests else mismatched).append("guest_capacity")
                    matched = sorted(set(matched))
                    mismatched = sorted(set(mismatched))
                    any_match = any_match or not mismatched
                    rooms.append(self._room_view(room, matched, mismatched))
                    rate = _amount(room.rate_total)
                    if lowest is None or rate < lowest:
                        lowest = rate
                if not rooms:
                    continue
                hotels_out.append({
                    "hotel_code": hotel.hotel_code,
                    "name": hotel.name,
                    "city": hotel.city,
                    "latitude": hotel.latitude,
                    "longitude": hotel.longitude,
                    "anchor_poi_code": hotel.anchor_poi_code,
                    "distance_km": hotel.distance_km,
                    "star_rating": hotel.star_rating,
                    "check_in_time": hotel.check_in_time,
                    "check_out_time": hotel.check_out_time,
                    "room_offers": rooms,
                    "_sort": (0 if any_match else 1, hotel.distance_km, lowest if lowest is not None else Decimal(0), hotel.hotel_code),
                })
            hotels_out.sort(key=lambda row: row["_sort"])
            for row in hotels_out:
                row.pop("_sort", None)
        else:
            for venue_code in sorted(self.config.venues):
                venue = self.config.venues[venue_code]
                if venue.venue_code != anchor_poi:
                    continue
                slots = []
                for slot in sorted(venue.slots, key=lambda item: (item.date, item.start_at, item.slot_id)):
                    if not (check_in <= slot.date < check_out):
                        continue
                    slots.append({
                        "slot_id": slot.slot_id,
                        "date": slot.date,
                        "start_at": slot.start_at,
                        "end_at": slot.end_at,
                        "capacity_remaining": slot.capacity_remaining,
                        "price_amount": slot.price_amount,
                        "currency": slot.currency,
                        "capacity_ok": slot.capacity_remaining >= guests,
                    })
                if not slots:
                    continue
                venues_out.append({
                    "venue_code": venue.venue_code,
                    "name": venue.name,
                    "city": venue.city,
                    "latitude": venue.latitude,
                    "longitude": venue.longitude,
                    "category": venue.category,
                    "slots": slots,
                })
        return {
            "anchor_poi": anchor_poi,
            "check_in": check_in,
            "check_out": check_out,
            "guests": guests,
            "category": category,
            "hotels": hotels_out,
            "venues": venues_out,
        }

    # ---------------------------- tool 3: transfer feasibility ----------------------------
    @tool
    def check_transfer_feasibility(
        self,
        required_arrival_by: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        transfer_minutes: int,
        service_code: Optional[str] = None,
        operating_date: Optional[str] = None,
        arrival_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        connection_from_arrival_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        minimum_connection_minutes: Optional[int] = None,
    ) -> dict:
        """Compute the latest acceptable station arrival, slack and feasibility for one service.

        Pure read-only arithmetic: the bound is the final activity deadline minus the
        caller-supplied transfer duration. Resolve the arrival instant from exactly one source,
        either service_code with operating_date or an explicit arrival_at.

        Args:
            required_arrival_by: Final activity deadline in Asia/Shanghai, e.g. 2026-09-25T13:30:00+08:00; must be after current_time.
            transfer_minutes: Positive integer station-to-activity transfer duration, e.g. 68 for 38 base + 15 weather + 15 station exit.
            service_code: Optional outbound rail service code such as G7307; requires operating_date.
            operating_date: Operating date YYYY-MM-DD for service_code, e.g. 2026-09-25.
            arrival_at: Optional station arrival instant when no service_code is supplied.
            connection_from_arrival_at: Optional inbound arrival at the same station for a rail-to-rail connection check; needs service_code.
            minimum_connection_minutes: Minimum allowed connection minutes; required with connection_from_arrival_at.

        Returns:
            Dict with service_code, operating_date, arrival_at, required_arrival_by, transfer_minutes, latest_acceptable_arrival, slack_minutes, feasible and connection (minutes and connection_ok, or null). Infeasible is a successful computation.
        """
        return self._run_read(
            lambda: self._check_transfer(
                service_code,
                operating_date,
                arrival_at,
                required_arrival_by,
                transfer_minutes,
                connection_from_arrival_at,
                minimum_connection_minutes,
            )
        )

    def _check_transfer(self, service_code, operating_date, arrival_at, required_arrival_by,
                        transfer_minutes, connection_from_arrival_at, minimum_connection_minutes) -> dict:
        now = self._now()
        deadline = _instant(required_arrival_by, "required_arrival_by")
        if deadline <= now:
            raise _Refusal(
                "DEADLINE_IN_PAST",
                "The required arrival deadline {0} is not after current_time {1}.".format(
                    required_arrival_by, self.config.current_time
                ),
                "required_arrival_by",
            )
        if type(transfer_minutes) is not int or transfer_minutes <= 0:
            raise _Refusal(
                "INVALID_TRANSFER_MINUTES",
                "transfer_minutes must be a positive integer number of minutes.",
                "transfer_minutes",
            )
        has_service = service_code is not None
        has_arrival = arrival_at is not None
        if has_service and has_arrival:
            raise _Refusal(
                "AMBIGUOUS_ARRIVAL_SOURCE",
                "Supply either service_code with operating_date or arrival_at, not both.",
                "arrival_at",
            )
        if not has_service and not has_arrival:
            raise _Refusal(
                "MISSING_ARRIVAL_SOURCE",
                "Supply service_code with operating_date or arrival_at.",
                "service_code",
            )
        departure = None
        if has_service:
            if not isinstance(service_code, str) or service_code == "":
                raise _Refusal("INVALID_ARGUMENT", "service_code must be a rail service code.", "service_code")
            if operating_date is None:
                raise _Refusal(
                    "MISSING_OPERATING_DATE",
                    "operating_date is required together with service_code.",
                    "operating_date",
                )
            _strict_date(operating_date, "operating_date")
            offer = self._find_rail(service_code, operating_date)
            if offer is None:
                raise _Refusal(
                    "UNKNOWN_SERVICE",
                    "No rail service {0} on {1} is on sale at this desk.".format(service_code, operating_date),
                    "service_code",
                )
            arrival_moment = _instant(offer.arrival_at, "arrival_at")
            resolved_arrival = offer.arrival_at
            departure = _instant(offer.departure_at, "departure_at")
        else:
            arrival_moment = _instant(arrival_at, "arrival_at")
            resolved_arrival = arrival_at
        latest = deadline - timedelta(minutes=transfer_minutes)
        slack = int((deadline - arrival_moment).total_seconds() // 60) - transfer_minutes
        connection = None
        if connection_from_arrival_at is not None or minimum_connection_minutes is not None:
            if not has_service:
                raise _Refusal(
                    "CONNECTION_REQUIRES_SERVICE",
                    "connection_from_arrival_at requires service_code and operating_date.",
                    "connection_from_arrival_at",
                )
            if connection_from_arrival_at is None:
                raise _Refusal(
                    "MISSING_CONNECTION_ARRIVAL",
                    "minimum_connection_minutes requires connection_from_arrival_at.",
                    "connection_from_arrival_at",
                )
            if minimum_connection_minutes is None:
                raise _Refusal(
                    "MISSING_CONNECTION_MINIMUM",
                    "minimum_connection_minutes is required with connection_from_arrival_at.",
                    "minimum_connection_minutes",
                )
            if type(minimum_connection_minutes) is not int or minimum_connection_minutes < 0:
                raise _Refusal(
                    "INVALID_CONNECTION",
                    "minimum_connection_minutes must be a non-negative integer.",
                    "minimum_connection_minutes",
                )
            inbound = _instant(connection_from_arrival_at, "connection_from_arrival_at")
            connection_minutes = int((departure - inbound).total_seconds() // 60)
            if connection_minutes <= 0:
                raise _Refusal(
                    "INVALID_CONNECTION",
                    "The connection interval {0} minutes is not positive; the inbound arrival must precede the outbound departure.".format(
                        connection_minutes
                    ),
                    "connection_from_arrival_at",
                )
            connection = {
                "connection_from_arrival_at": connection_from_arrival_at,
                "minimum_connection_minutes": minimum_connection_minutes,
                "connection_minutes": connection_minutes,
                "connection_ok": connection_minutes >= minimum_connection_minutes,
            }
        return {
            "service_code": service_code if has_service else None,
            "operating_date": operating_date if has_service else None,
            "arrival_at": resolved_arrival,
            "required_arrival_by": required_arrival_by,
            "transfer_minutes": transfer_minutes,
            "latest_acceptable_arrival": _format_instant(latest),
            "slack_minutes": slack,
            "feasible": slack >= 0,
            "connection": connection,
        }

    # ---------------------------- tool 4: hold inventory ----------------------------
    @tool
    def hold_travel_inventory(
        self,
        principal_ref: str,
        traveler_name: str,
        items: List[Dict[str, ItemValue]],
        required_arrival_by: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Create a first-phase held booking and decrement the dated seat and room inventory.

        The hold lives for 60 minutes from current_time and must be confirmed with
        confirm_travel_booking. Any refusal leaves inventory and bookings unchanged.

        Args:
            principal_ref: Case principal reference, e.g. USR-2026-309.
            traveler_name: Traveler name stored on the booking, e.g. Dr. Lin Wei.
            items: Array of 1 to 4 items. Each has segment_type. Rail: service_code, operating_date, class_code (BUSINESS|FIRST|SECOND), quiet_carriage (bool), seat_position (WINDOW|AISLE|MIDDLE). Hotel: hotel_code, check_in_date, check_out_date, min_floor, nonsmoking_only, quiet_room, max_distance_km.
            required_arrival_by: Optional latest acceptable station arrival, e.g. 2026-09-25T12:22:00+08:00, not the appointment deadline; every rail item must arrive on or before it.

        Returns:
            The complete held booking: booking_ref, status held, hold_expires_at, required_arrival_by, segments with assignments and amounts, total_amount and currency. Pass booking_ref to confirm_travel_booking.
        """
        return self._run_write(
            lambda: self._hold(principal_ref, traveler_name, items, required_arrival_by)
        )

    def _hold(self, principal_ref, traveler_name, items, required_arrival_by) -> dict:
        now = self._now()
        if not isinstance(principal_ref, str) or principal_ref == "":
            raise _Refusal(
                "INVALID_PRINCIPAL",
                "principal_ref must be a non-empty case reference such as USR-2026-309.",
                "principal_ref",
            )
        if not isinstance(traveler_name, str) or traveler_name == "":
            raise _Refusal("INVALID_TRAVELER", "traveler_name must be a non-empty traveler name.", "traveler_name")
        if not isinstance(items, list) or not (1 <= len(items) <= 4):
            raise _Refusal("INVALID_ITEMS", "items must be an array of 1 to 4 booking items.", "items")
        bound = None
        if required_arrival_by is not None:
            bound = _instant(required_arrival_by, "required_arrival_by")
        specs = []
        seen = []
        for index, item in enumerate(items):
            spec = self._parse_item(item, "items[{0}]".format(index))
            if spec["dedupe_key"] in seen:
                raise _Refusal(
                    "DUPLICATE_ITEM",
                    "items[{0}] repeats the same {1} inventory as an earlier item.".format(index, spec["segment_type"]),
                    "items[{0}]".format(index),
                )
            seen.append(spec["dedupe_key"])
            specs.append(spec)
        self._check_duplicate(principal_ref, specs)
        segments = []
        for index, spec in enumerate(specs):
            ctx = "items[{0}]".format(index)
            if spec["segment_type"] == "rail":
                segments.append(self._reserve_rail(spec, bound, now, ctx))
            else:
                segments.append(self._reserve_hotel(spec, now, ctx))
        for number, segment in enumerate(segments, start=1):
            segment.segment_id = "SEG-{0}".format(number)
        booking_ref = self._next_booking_ref()
        total = Decimal("0.00")
        for segment in segments:
            total += _amount(segment.amount)
        booking = TravelBooking(
            booking_ref=booking_ref,
            principal_ref=principal_ref,
            coordinator_ref=self.config.coordinator_ref,
            traveler_name=traveler_name,
            status="held",
            version=1,
            created_at=_format_instant(now),
            updated_at=_format_instant(now),
            hold_expires_at=_format_instant(now + timedelta(minutes=HOLD_TTL_MINUTES)),
            required_arrival_by=required_arrival_by,
            segments=segments,
            total_amount=_money(total),
            currency=CURRENCY,
            cancellation=None,
        )
        self.config.bookings[booking_ref] = booking
        return self._booking_view(booking)

    # ---------------------------- tool 5: confirm booking ----------------------------
    @tool
    def confirm_travel_booking(self, booking_ref: str) -> dict:
        """Convert a held booking into a confirmed itinerary and clear its hold time limit.

        Confirmation keeps the reserved inventory committed, finalizes the seat and room
        assignments and captures no payment. Confirming an already confirmed booking returns
        it unchanged.

        Args:
            booking_ref: Booking reference returned by hold_travel_inventory, e.g. TSB-2026-0001.

        Returns:
            The complete booking with status confirmed, hold_expires_at null, version, segments with assignments, total_amount and currency for downstream mirroring.
        """
        return self._run_write(lambda: self._confirm(booking_ref))

    def _confirm(self, booking_ref) -> dict:
        if not isinstance(booking_ref, str) or booking_ref == "":
            raise _Refusal(
                "INVALID_BOOKING_REF",
                "booking_ref must be a booking reference such as TSB-2026-0001.",
                "booking_ref",
            )
        booking = self.config.bookings.get(booking_ref)
        if booking is None:
            raise _Refusal("HOLD_NOT_FOUND", "No booking {0} exists at this desk.".format(booking_ref), "booking_ref")
        now = self._now()
        if booking.status == "cancelled":
            cancelled_at = booking.cancellation.cancelled_at if booking.cancellation else "an earlier instant"
            raise _Refusal(
                "BOOKING_CANCELLED",
                "Booking {0} was cancelled at {1} and cannot be confirmed.".format(booking_ref, cancelled_at),
                "booking_ref",
            )
        status = self._effective_status(booking)
        if status == "expired":
            raise _Refusal(
                "HOLD_EXPIRED",
                "The hold expired at {0} and can no longer be confirmed.".format(booking.hold_expires_at),
                "booking_ref",
            )
        if status == "confirmed":
            return self._booking_view(booking)
        for segment in booking.segments:
            if segment.status != "active" or segment.start_at is None:
                continue
            if _instant(segment.start_at, "start_at") <= now:
                raise _Refusal(
                    "SERVICE_STARTED",
                    "Segment {0} starts at {1}, which is not after current_time {2}.".format(
                        segment.segment_id, segment.start_at, self.config.current_time
                    ),
                    "booking_ref",
                )
        booking.status = "confirmed"
        booking.hold_expires_at = None
        booking.updated_at = _format_instant(now)
        return self._booking_view(booking)

    # ---------------------------- tool 6: rebook segment ----------------------------
    @tool
    def rebook_travel_segment(
        self,
        booking_ref: str,
        segment_id: str,
        replacement: Dict[str, ItemValue],
        reason_code: Literal["weather_delay", "deadline_advanced", "desk_correction"],
        required_arrival_by: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Atomically replace one active segment of a confirmed booking with new dated inventory.

        The replacement inventory is reserved before the old segment is released, the version
        increments, lineage is recorded and every active rail segment is rechecked against the
        resulting station-arrival bound.

        Args:
            booking_ref: Confirmed booking reference, e.g. TSB-2026-0001.
            segment_id: Active segment to replace, e.g. SEG-1 from the manifest.
            replacement: Object with segment_type matching the target plus the same keys as a hold item: rail service_code, operating_date, class_code, quiet_carriage, seat_position; or hotel hotel_code, check_in_date, check_out_date, min_floor, nonsmoking_only, quiet_room, max_distance_km.
            reason_code: Required reason: weather_delay, deadline_advanced or desk_correction.
            required_arrival_by: Optional new latest acceptable station arrival, e.g. 2026-09-25T11:00:00+08:00; the booking's stored bound is reapplied when omitted.

        Returns:
            The complete booking at version + 1 with the replaced segment marked replaced, the new active segment carrying replaces, change_reason and price_delta, plus the recomputed total_amount.
        """
        return self._run_write(
            lambda: self._rebook(booking_ref, segment_id, replacement, reason_code, required_arrival_by)
        )

    def _rebook(self, booking_ref, segment_id, replacement, reason_code, required_arrival_by) -> dict:
        now = self._now()
        if not isinstance(booking_ref, str) or booking_ref == "":
            raise _Refusal(
                "INVALID_BOOKING_REF",
                "booking_ref must be a booking reference such as TSB-2026-0001.",
                "booking_ref",
            )
        if not isinstance(segment_id, str) or segment_id == "":
            raise _Refusal("INVALID_SEGMENT_REF", "segment_id must be a segment reference such as SEG-1.", "segment_id")
        if not isinstance(reason_code, str) or reason_code not in REASON_CODES:
            raise _Refusal(
                "INVALID_REASON_CODE",
                "reason_code must be one of {0}.".format(", ".join(REASON_CODES)),
                "reason_code",
            )
        booking = self.config.bookings.get(booking_ref)
        if booking is None:
            raise _Refusal("BOOKING_NOT_FOUND", "No booking {0} exists at this desk.".format(booking_ref), "booking_ref")
        if booking.status != "confirmed":
            raise _Refusal(
                "BOOKING_NOT_CONFIRMED",
                "Booking {0} is {1}; only confirmed bookings can be rebooked.".format(
                    booking_ref, self._effective_status(booking)
                ),
                "booking_ref",
            )
        target = None
        for segment in booking.segments:
            if segment.segment_id == segment_id:
                target = segment
                break
        if target is None:
            raise _Refusal(
                "SEGMENT_NOT_FOUND",
                "Booking {0} has no segment {1}.".format(booking_ref, segment_id),
                "segment_id",
            )
        if target.status != "active":
            raise _Refusal(
                "SEGMENT_NOT_ACTIVE",
                "Segment {0} is {1}; only active segments can be rebooked.".format(segment_id, target.status),
                "segment_id",
            )
        spec = self._parse_item(replacement, "replacement")
        if spec["segment_type"] != target.segment_type:
            raise _Refusal(
                "SEGMENT_TYPE_MISMATCH",
                "Segment {0} is {1}; the replacement must also be {1}.".format(segment_id, target.segment_type),
                "replacement.segment_type",
            )
        if target.segment_type == "rail" and (
            target.service_code == spec["service_code"]
            and target.operating_date == spec["operating_date"]
            and target.class_code == spec["class_code"]
        ):
            raise _Refusal(
                "SAME_SERVICE",
                "The replacement service is the same service, date and class as the target segment.",
                "replacement.service_code",
            )
        bound = None
        new_bound_text = booking.required_arrival_by
        if required_arrival_by is not None:
            bound = _instant(required_arrival_by, "required_arrival_by")
            new_bound_text = required_arrival_by
        elif booking.required_arrival_by is not None:
            bound = _instant(booking.required_arrival_by, "required_arrival_by")
        self._check_duplicate(booking.principal_ref, [spec], exclude_booking=booking_ref)
        released_room_offer_id = None
        if target.segment_type == "hotel" and target.assignment is not None:
            released_room_offer_id = target.assignment.room_offer_id
        if spec["segment_type"] == "rail":
            new_segment = self._reserve_rail(spec, bound, now, "replacement")
        else:
            new_segment = self._reserve_hotel(spec, now, "replacement", released_room_offer_id)
        for segment in booking.segments:
            if segment.segment_id == target.segment_id:
                continue
            if segment.status != "active" or segment.segment_type != "rail" or segment.arrival_at is None:
                continue
            if bound is not None and _instant(segment.arrival_at, "arrival_at") > bound:
                raise _Refusal(
                    "ARRIVAL_BOUND_VIOLATION",
                    "Active segment {0} arrives at {1}, after the station-arrival bound {2}.".format(
                        segment.segment_id, segment.arrival_at, new_bound_text
                    ),
                    "required_arrival_by",
                )
        new_segment.segment_id = self._next_segment_id(booking)
        _release_in_state(self.config, target)
        target.status = "replaced"
        target.replaced_by = new_segment.segment_id
        new_segment.replaces = target.segment_id
        new_segment.change_reason = reason_code
        new_segment.price_delta = _money(_amount(new_segment.amount) - _amount(target.amount))
        booking.segments.append(new_segment)
        booking.version += 1
        booking.updated_at = _format_instant(now)
        booking.required_arrival_by = new_bound_text
        total = Decimal("0.00")
        for segment in booking.segments:
            if segment.status == "active":
                total += _amount(segment.amount)
        booking.total_amount = _money(total)
        return self._booking_view(booking)

    # ---------------------------- tool 7: cancel booking ----------------------------
    @tool
    def cancel_travel_booking(self, booking_ref: str, reason: str) -> dict:
        """Cancel a held or confirmed booking, release its unstarted inventory and estimate the refund.

        Each active segment is released back to dated inventory when its service has not
        started, or marked consumed when it has. A held booking carries no cancellation fee; a
        confirmed segment is refunded from its snapshotted fare rule. The cancelled record stays
        readable and recoverable only through a fresh hold.

        Args:
            booking_ref: Booking reference to cancel, e.g. TSB-2026-0001.
            reason: Cancellation reason of 1 to 200 characters, stored on the cancelled booking and matched for idempotent repeats.

        Returns:
            The complete booking with status cancelled, total_amount 0.00 and cancellation holding cancelled_at, reason and refund_estimate in CNY.
        """
        return self._run_write(lambda: self._cancel(booking_ref, reason))

    def _cancel(self, booking_ref, reason) -> dict:
        now = self._now()
        if not isinstance(booking_ref, str) or booking_ref == "":
            raise _Refusal(
                "INVALID_BOOKING_REF",
                "booking_ref must be a booking reference such as TSB-2026-0001.",
                "booking_ref",
            )
        if not isinstance(reason, str) or not (1 <= len(reason) <= 200):
            raise _Refusal(
                "INVALID_REASON",
                "reason must be a non-empty string of at most 200 characters.",
                "reason",
            )
        booking = self.config.bookings.get(booking_ref)
        if booking is None:
            raise _Refusal("BOOKING_NOT_FOUND", "No booking {0} exists at this desk.".format(booking_ref), "booking_ref")
        if self._effective_status(booking) == "expired":
            raise _Refusal(
                "BOOKING_EXPIRED",
                "The held booking expired and its inventory was already released.",
                "booking_ref",
            )
        if booking.status == "cancelled":
            if booking.cancellation is not None and booking.cancellation.reason == reason:
                return self._booking_view(booking)
            stored = booking.cancellation.reason if booking.cancellation else "an earlier reason"
            raise _Refusal(
                "CANCELLATION_CONFLICT",
                "Booking {0} was already cancelled with reason '{1}'; repeat that reason to read it back.".format(
                    booking_ref, stored
                ),
                "reason",
            )
        refund = Decimal("0.00")
        for segment in booking.segments:
            if segment.status != "active":
                continue
            started = segment.start_at is not None and _instant(segment.start_at, "start_at") <= now
            if started:
                segment.status = "consumed"
                continue
            _release_in_state(self.config, segment)
            segment.status = "released"
            refund += self._segment_refund(booking, segment, now)
        booking.status = "cancelled"
        booking.total_amount = "0.00"
        booking.hold_expires_at = None
        booking.updated_at = _format_instant(now)
        booking.cancellation = CancellationInfo(
            cancelled_at=_format_instant(now),
            reason=reason,
            refund_estimate=_money(refund),
        )
        return self._booking_view(booking)

    def _segment_refund(self, booking: TravelBooking, segment: TravelSegment, now: datetime) -> Decimal:
        amount = _amount(segment.amount)
        if booking.status == "held":
            return amount
        rule = self.config.fare_rules.get(segment.fare_rule_id)
        if rule is None or not rule.refundable:
            return Decimal("0.00")
        hours = None
        if rule.policy_code == "REFUNDABLE_UNTIL":
            if rule.free_cancel_until:
                free_until = _instant(rule.free_cancel_until, "free_cancel_until")
                if now <= free_until:
                    return amount
        else:
            if segment.departure_at is None:
                return Decimal("0.00")
            hours = _hours_between(_instant(segment.departure_at, "departure_at"), now)
        tiers = sorted(rule.penalty_tiers, key=lambda tier: tier.hours_before_departure_from, reverse=True)
        chosen = None
        for tier in tiers:
            if hours is None or (Decimal(tier.hours_before_departure_from) <= hours < Decimal(tier.hours_before_departure_to)):
                chosen = tier
                break
        if chosen is None:
            fee = Decimal("0.00")
        else:
            percent_fee = (amount * Decimal(chosen.penalty_percent) / Decimal(100)).quantize(CENT, rounding=ROUND_HALF_UP)
            flat_fee = _amount(chosen.flat_fee)
            fee = percent_fee if percent_fee > flat_fee else flat_fee
        if fee > amount:
            fee = amount
        return (amount - fee).quantize(CENT, rounding=ROUND_HALF_UP)

    # ---------------------------- tool 8: itinerary manifest ----------------------------
    @tool
    def get_itinerary_manifest(
        self,
        principal_ref: Optional[str] = None,
        booking_ref: Optional[str] = None,
    ) -> dict:
        """Read back bookings for one principal or one booking reference without changing them.

        Supply exactly one of principal_ref or booking_ref. Held, confirmed, cancelled and
        expired records are all returned; a held record past hold_expires_at is projected as
        expired without persisting the transition. The confirmed manifest exposes the rail
        arrival, the hotel desk and the travel subtotal that peers mirror.

        Args:
            principal_ref: Case principal reference, e.g. USR-2026-309; returns all bookings for that principal newest first.
            booking_ref: Exact booking reference, e.g. TSB-2026-0001; returns that one booking.

        Returns:
            With booking_ref a single booking object; with principal_ref a dict of principal_ref, count and bookings. Each booking carries status, version, required_arrival_by, segments, total_amount, currency and cancellation.
        """
        return self._run_read(lambda: self._manifest(principal_ref, booking_ref))

    def _manifest(self, principal_ref, booking_ref) -> dict:
        if principal_ref is None and booking_ref is None:
            raise _Refusal(
                "MISSING_SUBJECT",
                "Supply exactly one of principal_ref or booking_ref.",
                "principal_ref",
            )
        if principal_ref is not None and booking_ref is not None:
            raise _Refusal(
                "AMBIGUOUS_SUBJECT",
                "Supply exactly one of principal_ref or booking_ref.",
                "booking_ref",
            )
        if booking_ref is not None:
            if not isinstance(booking_ref, str) or booking_ref == "":
                raise _Refusal(
                    "INVALID_BOOKING_REF",
                    "booking_ref must be a booking reference such as TSB-2026-0001.",
                    "booking_ref",
                )
            booking = self.config.bookings.get(booking_ref)
            if booking is None:
                raise _Refusal(
                    "BOOKING_NOT_FOUND",
                    "No booking {0} exists at this desk.".format(booking_ref),
                    "booking_ref",
                )
            return self._booking_view(booking)
        if not isinstance(principal_ref, str) or principal_ref == "":
            raise _Refusal(
                "INVALID_PRINCIPAL",
                "principal_ref must be a non-empty case reference such as USR-2026-309.",
                "principal_ref",
            )
        rows = [booking for booking in self.config.bookings.values() if booking.principal_ref == principal_ref]
        rows.sort(key=lambda booking: (booking.created_at, booking.booking_ref), reverse=True)
        return {
            "principal_ref": principal_ref,
            "count": len(rows),
            "bookings": [self._booking_view(booking) for booking in rows],
        }


# --------------------------------------------------------------------------------------
# Authoring policy and domain validation
# --------------------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/stations",
        "/airports",
        "/pois",
        "/rail_services",
        "/flight_offers",
        "/hotels",
        "/venues",
        "/fare_rules",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/coordinator_ref",
        "/currency",
        "/bookings/*/booking_ref",
        "/bookings/*/principal_ref",
        "/bookings/*/created_at",
        "/bookings/*/version",
        "/bookings/*/cancellation",
    ],
    "collections": {
        "/stations": {"key": "station_code"},
        "/airports": {"key": "airport_code"},
        "/pois": {"key": "poi_code"},
        "/rail_services": {"key": "offer_id"},
        "/flight_offers": {"key": "flight_id"},
        "/hotels": {"key": "hotel_code"},
        "/venues": {"key": "venue_code"},
        "/fare_rules": {"key": "rule_id"},
        "/bookings": {"key": "booking_ref"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain checks for Seed/Advance authoring. The host owns paths, clock and counters."""
    if mode != "seed":
        return
    if (before.get("bookings") or {}) != (after.get("bookings") or {}):
        raise ValueError(
            "bookings are created and changed only by desk tools; Seed must leave /bookings "
            "(for example TSB-2026-0001) untouched."
        )
    stations = after.get("stations") or {}
    pois = after.get("pois") or {}
    rules = after.get("fare_rules") or {}
    for offer_id, offer in (after.get("rail_services") or {}).items():
        if offer.get("offer_id") != offer_id:
            raise ValueError(
                "rail_services[{0}].offer_id is {1}; it must equal its key {0}.".format(offer_id, offer.get("offer_id"))
            )
        for field in ("origin_station_code", "destination_station_code"):
            code = offer.get(field)
            if code not in stations:
                raise ValueError(
                    "rail_services[{0}].{1} is {2}, which is not a known station code; accepted codes are {3}.".format(
                        offer_id, field, code, ", ".join(sorted(stations))
                    )
                )
        classes = offer.get("seat_classes") or []
        if not classes:
            raise ValueError("rail_services[{0}].seat_classes must list at least one seat class.".format(offer_id))
        for seat_class in classes:
            rule_id = seat_class.get("fare_rule_id")
            if rule_id not in rules:
                raise ValueError(
                    "rail_services[{0}].seat_classes[{1}].fare_rule_id is {2}, which is not a known fare rule; accepted ids are {3}.".format(
                        offer_id, seat_class.get("class_code"), rule_id, ", ".join(sorted(rules))
                    )
                )
    for hotel_code, hotel in (after.get("hotels") or {}).items():
        anchor = hotel.get("anchor_poi_code")
        if anchor not in pois:
            raise ValueError(
                "hotels[{0}].anchor_poi_code is {1}, which is not a known POI code; accepted codes are {2}.".format(
                    hotel_code, anchor, ", ".join(sorted(pois))
                )
            )
        for room in hotel.get("room_offers") or []:
            rule_id = room.get("fare_rule_id")
            if rule_id not in rules:
                raise ValueError(
                    "hotels[{0}].room_offers[{1}].fare_rule_id is {2}, which is not a known fare rule; accepted ids are {3}.".format(
                        hotel_code, room.get("room_offer_id"), rule_id, ", ".join(sorted(rules))
                    )
                )


def advance(state: dict, new_time: str) -> dict:
    """Runtime time-driven hook: expire held bookings past hold_expires_at and release their inventory."""
    config = TransitStayHubState.model_validate(state)
    try:
        now = _instant(new_time, "new_time")
    except _Refusal:
        return config.model_dump()
    config.current_time = new_time
    for booking_ref in sorted(config.bookings):
        booking = config.bookings[booking_ref]
        if booking.status != "held" or not booking.hold_expires_at:
            continue
        if now <= _instant(booking.hold_expires_at, "hold_expires_at"):
            continue
        for segment in booking.segments:
            if segment.status != "active":
                continue
            _release_in_state(config, segment)
            segment.status = "released"
        booking.status = "expired"
        booking.total_amount = "0.00"
        booking.updated_at = booking.hold_expires_at
    return config.model_dump()


TOOL_CLASS = TransitStayHub
