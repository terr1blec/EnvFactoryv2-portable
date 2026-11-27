"""TravelBook: rail-and-lodging booking desk for the Kettler Hall keynote visit."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, Iterable, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


LOCAL_TZ = timezone(timedelta(hours=-4))
LOCAL_TZ_NAME = "America/Indiana/Indianapolis"
STEP_FREE_ACCESS = ("STEP_FREE", "WHEELCHAIR_SPACE")
LIVE_RAIL_STATUSES = ("BOOKED", "CHANGE_PENDING")
LIVE_LODGING_STATUSES = ("BOOKED", "LATE_ARRIVAL_NOTED")
REVALIDATION_WINDOW_MINUTES = 15
OFFER_TTL_MINUTES = 30
SEED_INSTANT = "2026-07-20T14:00:00Z"
COACH_FARE_RULE_BY_TRIP = {"TRN-408": "COACH-SAVER", "TRN-418": "COACH-SAVER"}


# --------------------------------------------------------------------------- helpers


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _iso_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_dt(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("local wall clock must be a string")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S")


def _date_only(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be a string")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("date must be YYYY-MM-DD")
    return parsed


def _local_to_utc_iso(local_text: str) -> str:
    return _iso_utc(_local_dt(local_text).replace(tzinfo=LOCAL_TZ))


def _money(value) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _cents(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _err(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _id_suffix(identifier: str) -> int:
    tail = identifier.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else 0


# --------------------------------------------------------------------------- models


class MeetingNeed(BaseModel):
    meeting_kind: Literal["KEYNOTE", "ROUNDTABLE", "BRIEFING"]
    date: str
    start_local: str
    end_local: str
    room_name: str


class VisitMirror(BaseModel):
    mirror_id: str
    visit_reference: str
    version: int
    supersedes_version: Optional[int] = None
    superseded_by_version: Optional[int] = None
    status: Literal["ACTIVE", "SUPERSEDED"] = "ACTIVE"
    speaker_name: str
    origin_city: str
    arrival_after_local: str
    departure_before_local: str
    dietary_code: Literal["NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE"]
    accessibility_code: Literal["NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER"]
    meeting_needs: List[MeetingNeed] = Field(default_factory=list)
    required_nights: List[str] = Field(default_factory=list)
    received_at: str


class RailStation(BaseModel):
    station_code: str
    name: str
    city: str
    state: str
    timezone: str
    step_free_platform: bool = False


class StopTime(BaseModel):
    stop_sequence: int
    station_code: str
    arrival_time_local: str
    departure_time_local: str
    pickup: bool = True
    drop_off: bool = True


class TimetableVersion(BaseModel):
    version: str
    published_at: str
    status: Literal["CURRENT", "SUPERSEDED"] = "CURRENT"
    supersedes: Optional[str] = None
    cancelled: bool = False
    stop_times: List[StopTime] = Field(default_factory=list)


class ServiceCalendar(BaseModel):
    days_of_week: List[int] = Field(default_factory=list)
    start_date: str
    end_date: str


class RailService(BaseModel):
    trip_id: str
    route_id: str
    origin_station_code: str
    destination_station_code: str
    service_calendar: ServiceCalendar
    coach_capacity: int
    business_capacity: int
    reservation_required: bool = True
    accessible: bool = True
    timetable_versions: List[TimetableVersion] = Field(default_factory=list)


class FareRule(BaseModel):
    fare_rule_code: str
    label: str
    amount_usd: float
    currency: str = "USD"
    refundable: bool = True
    changeable: bool = True
    free_cancellation_hours_before_departure: int = 24
    refund_percent_outside_window: int = 100
    refund_percent_inside_window: int = 50
    change_fee_usd: float = 0.0


class RailRevalidation(BaseModel):
    status: Literal["VALID", "INVALID"]
    checked_at: str
    reason_code: Optional[str] = None
    expected_price_usd: float
    confirmed_price_usd: float
    confirmed_places_remaining: int
    timetable_version: str


class RailFareOffer(BaseModel):
    offer_id: str
    visit_reference: str
    trip_id: str
    service_date: str
    fare_class: Literal["COACH", "BUSINESS"]
    travellers: int
    price_usd: float
    fare_rule_code: str
    timetable_version: str
    free_cancellation_deadline_local: str
    free_cancellation_deadline_utc: str
    expires_at: str
    places_remaining: int
    status: Literal["ISSUED", "EXPIRED", "WITHDRAWN", "CONSUMED"] = "ISSUED"
    withdrawal_reason: Optional[str] = None
    revalidation: Optional[RailRevalidation] = None
    issued_at: str


class RailBooking(BaseModel):
    rail_booking_reference: str
    visit_reference: str
    direction: Literal["OUTBOUND", "RETURN"]
    offer_id: str
    trip_id: str
    route_id: str
    service_date: str
    origin_station_code: str
    destination_station_code: str
    scheduled_departure_local: str
    scheduled_departure_utc: str
    scheduled_arrival_local: str
    scheduled_arrival_utc: str
    booked_arrival_local: str
    booked_arrival_utc: str
    fare_class: Literal["COACH", "BUSINESS"]
    travellers: int = 1
    passenger_name: str = ""
    fare_paid_usd: float
    fare_rule_code: str
    timetable_version_at_booking: str
    status: Literal["BOOKED", "CHANGE_PENDING", "REBOOKED", "CANCELLED"] = "BOOKED"
    revision: int = 1
    supersedes: Optional[str] = None
    superseded_by: Optional[str] = None
    change_notice_id: Optional[str] = None
    window_compliance: Literal["OK", "BREACH"] = "OK"
    window_compliance_reason: Optional[str] = None
    cancelled_at: Optional[str] = None
    refund_due_usd: Optional[float] = None
    cancellation_charge_usd: Optional[float] = None
    created_at: str
    updated_at: str


class HotelAddress(BaseModel):
    lines: List[str] = Field(default_factory=list)
    city_name: str
    state_code: str
    postal_code: str
    country_code: str


class GeoCode(BaseModel):
    latitude: float
    longitude: float


class Distance(BaseModel):
    value: float
    unit: str = "KM"


class RoomType(BaseModel):
    room_type_code: Literal["KING", "QUEEN-2", "ACCESSIBLE-KING"]
    bed_type: str
    category: str
    max_occupancy: int
    step_free: bool = False


class Hotel(BaseModel):
    hotel_id: str
    name: str
    address: HotelAddress
    geo_code: GeoCode
    distance: Distance
    timezone: str = LOCAL_TZ_NAME
    check_in_time: str = "15:00"
    check_out_time: str = "12:00"
    front_desk_24h: bool = True
    step_free_entrance: bool = False
    room_types: List[RoomType] = Field(default_factory=list)
    status: Literal["ACTIVE", "INACTIVE"] = "ACTIVE"


class RatePlan(BaseModel):
    rate_plan_code: str
    version: int = 1
    label: str
    board_type: Literal["ROOM_ONLY", "BREAKFAST"]
    refundable: bool = True
    nightly_rate_usd: float
    free_cancellation_hours_before_check_in: int = 48
    cancellation_penalty_usd: float = 0.0
    min_nights: int = 1
    max_nights: int = 14
    status: Literal["CURRENT", "SUPERSEDED"] = "CURRENT"
    hotel_ids: List[str] = Field(default_factory=list)


class RoomAvailability(BaseModel):
    observation_id: str
    hotel_id: str
    room_type_code: Literal["KING", "QUEEN-2", "ACCESSIBLE-KING"]
    stay_date: str
    rooms_delta: int
    rooms_remaining: int
    reason: Literal[
        "SEED", "BOOKING_HELD", "BOOKING_RELEASED", "CANCELLED_RELEASE", "CORRECTED_OBSERVATION"
    ]
    as_of: str


class NightRate(BaseModel):
    stay_date: str
    rate_usd: float


class RoomRevalidation(BaseModel):
    status: Literal["VALID", "INVALID"]
    checked_at: str
    reason_code: Optional[str] = None
    expected_price_usd: float
    confirmed_price_usd: float
    confirmed_rooms_remaining: Dict[str, int] = Field(default_factory=dict)
    rate_plan_version: int


class RoomOffer(BaseModel):
    offer_id: str
    visit_reference: str
    hotel_id: str
    room_type_code: Literal["KING", "QUEEN-2", "ACCESSIBLE-KING"]
    rate_plan_code: str
    rate_plan_version: int
    board_type: Literal["ROOM_ONLY", "BREAKFAST"]
    check_in_date: str
    check_out_date: str
    nights: int
    guests: int
    rooms: int
    nightly_breakdown: List[NightRate] = Field(default_factory=list)
    total_usd: float
    free_cancellation_deadline_local: Optional[str] = None
    expires_at: str
    available: bool = True
    status: Literal["ISSUED", "EXPIRED", "WITHDRAWN", "CONSUMED"] = "ISSUED"
    withdrawal_reason: Optional[str] = None
    revalidation: Optional[RoomRevalidation] = None
    issued_at: str


class LodgingBooking(BaseModel):
    lodging_booking_reference: str
    visit_reference: str
    offer_id: str
    hotel_id: str
    hotel_address: HotelAddress
    room_type_code: Literal["KING", "QUEEN-2", "ACCESSIBLE-KING"]
    rate_plan_code: str
    rate_plan_version: int
    check_in_date: str
    check_out_date: str
    nights: int
    rooms: int
    guest_name: str
    total_usd: float
    free_cancellation_deadline_local: Optional[str] = None
    status: Literal["BOOKED", "LATE_ARRIVAL_NOTED", "SUPERSEDED", "CANCELLED"] = "BOOKED"
    revision: int = 1
    supersedes: Optional[str] = None
    superseded_by: Optional[str] = None
    replacement_reason: Optional[str] = None
    rooms_released: bool = False
    window_compliance: Literal["OK", "BREACH"] = "OK"
    window_compliance_reason: Optional[str] = None
    late_arrival_expected_local: Optional[str] = None
    late_arrival_note: Optional[str] = None
    cancelled_at: Optional[str] = None
    refund_due_usd: Optional[float] = None
    cancellation_charge_usd: Optional[float] = None
    created_at: str
    updated_at: str


class RailScheduleChange(BaseModel):
    notice_id: str
    trip_id: str
    service_date: str
    previous_timetable_version: str
    new_timetable_version: str
    schedule_relationship: Literal["SCHEDULED", "SKIPPED", "CANCELED", "NO_DATA", "UNSCHEDULED"]
    effect: Literal[
        "SIGNIFICANT_DELAYS", "MODIFIED_SERVICE", "NO_SERVICE", "DETOUR", "OTHER_EFFECT"
    ]
    cause: Literal["CONSTRUCTION", "MAINTENANCE", "WEATHER", "TECHNICAL_PROBLEM", "OTHER_CAUSE"]
    severity_level: Literal["UNKNOWN_SEVERITY", "INFO", "WARNING", "SEVERE"]
    header_text: str
    description_text: str
    active_period_start: str
    active_period_end: Optional[str] = None
    revised_arrival_local: Optional[str] = None
    published_at: str
    status: Literal["PUBLISHED", "CORRECTED", "RETRACTED"] = "PUBLISHED"
    supersedes_notice_id: Optional[str] = None
    matched_rail_booking_references: List[str] = Field(default_factory=list)
    change_case_status: Literal["OPEN", "CLOSED"] = "OPEN"


class TravelBookingReference(BaseModel):
    travel_booking_reference: str
    visit_reference: str
    revision: int = 1
    rail_booking_reference: str
    lodging_booking_reference: str
    booked_arrival_local: str
    booked_arrival_utc: str
    hotel_address: HotelAddress
    status: Literal["ISSUED", "REVISED", "CANCELLED"] = "ISSUED"
    change_summary: str
    issued_at: str
    updated_at: str


class TravelReferenceRevision(BaseModel):
    revision_id: str
    travel_booking_reference: str
    visit_reference: str
    revision: int
    rail_booking_reference: str
    lodging_booking_reference: str
    booked_arrival_local: str
    booked_arrival_utc: str
    hotel_address: HotelAddress
    status: Literal["ISSUED", "REVISED", "CANCELLED"] = "ISSUED"
    change_summary: str
    recorded_at: str


# --------------------------------------------------------------------------- fixtures


def _calendar() -> ServiceCalendar:
    return ServiceCalendar(
        days_of_week=[0, 1, 2, 3, 4, 5, 6], start_date="2026-06-01", end_date="2026-09-30"
    )


def _stops(rows) -> List[StopTime]:
    return [
        StopTime(
            stop_sequence=seq,
            station_code=code,
            arrival_time_local=arr,
            departure_time_local=dep,
            pickup=pickup,
            drop_off=drop,
        )
        for seq, code, arr, dep, pickup, drop in rows
    ]


def _version(name: str, stops: List[StopTime], published: str = "2026-06-15T00:00:00Z") -> TimetableVersion:
    return TimetableVersion(version=name, published_at=published, stop_times=stops)


def _seed_stations() -> Dict[str, RailStation]:
    return {
        "CHI": RailStation(
            station_code="CHI",
            name="Chicago Union Station",
            city="Chicago",
            state="IL",
            timezone="America/Chicago",
            step_free_platform=True,
        ),
        "BLM": RailStation(
            station_code="BLM",
            name="Bloomington Kettler",
            city="Bloomington",
            state="IN",
            timezone=LOCAL_TZ_NAME,
            step_free_platform=True,
        ),
    }


def _seed_rail_services() -> Dict[str, RailService]:
    return {
        "TRN-406": RailService(
            trip_id="TRN-406",
            route_id="R-CHI-BLM",
            origin_station_code="CHI",
            destination_station_code="BLM",
            service_calendar=_calendar(),
            coach_capacity=40,
            business_capacity=12,
            accessible=True,
            timetable_versions=[
                _version(
                    "2026-SUMMER",
                    _stops(
                        [
                            (1, "CHI", "15:55:00", "15:55:00", True, False),
                            (2, "BLM", "18:40:00", "18:40:00", False, True),
                        ]
                    ),
                )
            ],
        ),
        "TRN-408": RailService(
            trip_id="TRN-408",
            route_id="R-CHI-BLM",
            origin_station_code="CHI",
            destination_station_code="BLM",
            service_calendar=_calendar(),
            coach_capacity=40,
            business_capacity=12,
            accessible=True,
            timetable_versions=[
                _version(
                    "2026-SUMMER",
                    _stops(
                        [
                            (1, "CHI", "13:20:00", "13:20:00", True, False),
                            (2, "BLM", "16:05:00", "16:05:00", False, True),
                        ]
                    ),
                )
            ],
        ),
        "TRN-410": RailService(
            trip_id="TRN-410",
            route_id="R-CHI-BLM",
            origin_station_code="CHI",
            destination_station_code="BLM",
            service_calendar=_calendar(),
            coach_capacity=30,
            business_capacity=0,
            accessible=False,
            timetable_versions=[
                _version(
                    "2026-SUMMER",
                    _stops(
                        [
                            (1, "CHI", "17:30:00", "17:30:00", True, False),
                            (2, "BLM", "20:30:00", "20:30:00", False, True),
                        ]
                    ),
                )
            ],
        ),
        "TRN-412": RailService(
            trip_id="TRN-412",
            route_id="R-BLM-CHI",
            origin_station_code="BLM",
            destination_station_code="CHI",
            service_calendar=_calendar(),
            coach_capacity=40,
            business_capacity=12,
            accessible=True,
            timetable_versions=[
                _version(
                    "2026-SUMMER",
                    _stops(
                        [
                            (1, "BLM", "10:20:00", "10:20:00", True, False),
                            (2, "CHI", "13:05:00", "13:05:00", False, True),
                        ]
                    ),
                )
            ],
        ),
        "TRN-418": RailService(
            trip_id="TRN-418",
            route_id="R-BLM-CHI",
            origin_station_code="BLM",
            destination_station_code="CHI",
            service_calendar=_calendar(),
            coach_capacity=40,
            business_capacity=12,
            accessible=True,
            timetable_versions=[
                _version(
                    "2026-SUMMER",
                    _stops(
                        [
                            (1, "BLM", "15:40:00", "15:40:00", True, False),
                            (2, "CHI", "18:25:00", "18:25:00", False, True),
                        ]
                    ),
                )
            ],
        ),
    }


def _seed_fare_rules() -> Dict[str, FareRule]:
    return {
        "COACH-FLEX": FareRule(
            fare_rule_code="COACH-FLEX",
            label="Coach Flex",
            amount_usd=64.0,
            refundable=True,
            changeable=True,
            free_cancellation_hours_before_departure=24,
            refund_percent_outside_window=100,
            refund_percent_inside_window=50,
            change_fee_usd=0.0,
        ),
        "COACH-SAVER": FareRule(
            fare_rule_code="COACH-SAVER",
            label="Coach Saver",
            amount_usd=44.0,
            refundable=True,
            changeable=True,
            free_cancellation_hours_before_departure=24,
            refund_percent_outside_window=100,
            refund_percent_inside_window=50,
            change_fee_usd=25.0,
        ),
        "BUSINESS-FLEX": FareRule(
            fare_rule_code="BUSINESS-FLEX",
            label="Business Flex",
            amount_usd=112.0,
            refundable=True,
            changeable=True,
            free_cancellation_hours_before_departure=24,
            refund_percent_outside_window=100,
            refund_percent_inside_window=50,
            change_fee_usd=0.0,
        ),
    }


def _seed_hotels() -> Dict[str, Hotel]:
    def address(line: str, postal: str) -> HotelAddress:
        return HotelAddress(
            lines=[line], city_name="Bloomington", state_code="IN", postal_code=postal, country_code="US"
        )

    return {
        "HTL-KETTLER-INN": Hotel(
            hotel_id="HTL-KETTLER-INN",
            name="Kettler Hall Inn",
            address=address("900 E 7th St", "47405"),
            geo_code=GeoCode(latitude=39.1682, longitude=-86.5231),
            distance=Distance(value=0.4, unit="KM"),
            front_desk_24h=True,
            step_free_entrance=True,
            room_types=[
                RoomType(
                    room_type_code="ACCESSIBLE-KING",
                    bed_type="KING",
                    category="SUPERIOR_ROOM",
                    max_occupancy=2,
                    step_free=True,
                ),
                RoomType(
                    room_type_code="KING",
                    bed_type="KING",
                    category="STANDARD_ROOM",
                    max_occupancy=2,
                    step_free=False,
                ),
                RoomType(
                    room_type_code="QUEEN-2",
                    bed_type="QUEEN",
                    category="STANDARD_ROOM",
                    max_occupancy=4,
                    step_free=False,
                ),
            ],
        ),
        "HTL-FARTHING-GARDEN": Hotel(
            hotel_id="HTL-FARTHING-GARDEN",
            name="Farthing Garden Hotel",
            address=address("210 S College Ave", "47401"),
            geo_code=GeoCode(latitude=39.1639, longitude=-86.5188),
            distance=Distance(value=1.2, unit="KM"),
            front_desk_24h=False,
            step_free_entrance=False,
            room_types=[
                RoomType(
                    room_type_code="KING",
                    bed_type="KING",
                    category="STANDARD_ROOM",
                    max_occupancy=2,
                    step_free=False,
                ),
                RoomType(
                    room_type_code="QUEEN-2",
                    bed_type="QUEEN",
                    category="STANDARD_ROOM",
                    max_occupancy=4,
                    step_free=False,
                ),
            ],
        ),
        "HTL-CASCADES": Hotel(
            hotel_id="HTL-CASCADES",
            name="Cascades Lodge",
            address=address("4500 N Walnut St", "47404"),
            geo_code=GeoCode(latitude=39.2011, longitude=-86.5312),
            distance=Distance(value=2.8, unit="KM"),
            front_desk_24h=True,
            step_free_entrance=True,
            room_types=[
                RoomType(
                    room_type_code="KING",
                    bed_type="KING",
                    category="STANDARD_ROOM",
                    max_occupancy=2,
                    step_free=False,
                ),
                RoomType(
                    room_type_code="ACCESSIBLE-KING",
                    bed_type="KING",
                    category="SUPERIOR_ROOM",
                    max_occupancy=2,
                    step_free=True,
                ),
            ],
        ),
        "HTL-WELLS": Hotel(
            hotel_id="HTL-WELLS",
            name="Wells House Suites",
            address=address("100 E Kirkwood Ave", "47408"),
            geo_code=GeoCode(latitude=39.1665, longitude=-86.5316),
            distance=Distance(value=0.9, unit="KM"),
            front_desk_24h=True,
            step_free_entrance=True,
            room_types=[
                RoomType(
                    room_type_code="QUEEN-2",
                    bed_type="QUEEN",
                    category="STANDARD_ROOM",
                    max_occupancy=4,
                    step_free=False,
                ),
                RoomType(
                    room_type_code="ACCESSIBLE-KING",
                    bed_type="KING",
                    category="SUPERIOR_ROOM",
                    max_occupancy=2,
                    step_free=True,
                ),
            ],
        ),
    }


def _seed_rate_plans() -> Dict[str, RatePlan]:
    all_hotels = ["HTL-KETTLER-INN", "HTL-FARTHING-GARDEN", "HTL-CASCADES", "HTL-WELLS"]
    return {
        "FLEX-RO": RatePlan(
            rate_plan_code="FLEX-RO",
            version=1,
            label="Flexible room only",
            board_type="ROOM_ONLY",
            refundable=True,
            nightly_rate_usd=189.0,
            free_cancellation_hours_before_check_in=48,
            cancellation_penalty_usd=0.0,
            min_nights=1,
            max_nights=14,
            hotel_ids=list(all_hotels),
        ),
        "FLEX-BB": RatePlan(
            rate_plan_code="FLEX-BB",
            version=1,
            label="Flexible with breakfast",
            board_type="BREAKFAST",
            refundable=True,
            nightly_rate_usd=219.0,
            free_cancellation_hours_before_check_in=48,
            cancellation_penalty_usd=0.0,
            min_nights=1,
            max_nights=14,
            hotel_ids=list(all_hotels),
        ),
        "SAVER-RO": RatePlan(
            rate_plan_code="SAVER-RO",
            version=1,
            label="Non-refundable saver",
            board_type="ROOM_ONLY",
            refundable=False,
            nightly_rate_usd=159.0,
            free_cancellation_hours_before_check_in=0,
            cancellation_penalty_usd=0.0,
            min_nights=2,
            max_nights=14,
            hotel_ids=["HTL-FARTHING-GARDEN", "HTL-WELLS"],
        ),
    }


def _seed_room_availability() -> Dict[str, RoomAvailability]:
    rows = [
        ("HTL-KETTLER-INN", "ACCESSIBLE-KING", 2),
        ("HTL-KETTLER-INN", "KING", 3),
        ("HTL-KETTLER-INN", "QUEEN-2", 4),
        ("HTL-FARTHING-GARDEN", "KING", 3),
        ("HTL-FARTHING-GARDEN", "QUEEN-2", 3),
        ("HTL-CASCADES", "KING", 2),
        ("HTL-CASCADES", "ACCESSIBLE-KING", 1),
        ("HTL-WELLS", "QUEEN-2", 3),
        ("HTL-WELLS", "ACCESSIBLE-KING", 2),
    ]
    out: Dict[str, RoomAvailability] = {}
    counter = 0
    for hotel_id, room_type_code, rooms in rows:
        for stay_date in ("2026-08-06", "2026-08-07"):
            counter += 1
            observation_id = f"OBS-{counter:04d}"
            out[observation_id] = RoomAvailability(
                observation_id=observation_id,
                hotel_id=hotel_id,
                room_type_code=room_type_code,
                stay_date=stay_date,
                rooms_delta=rooms,
                rooms_remaining=rooms,
                reason="SEED",
                as_of=SEED_INSTANT,
            )
    return out


class TravelBookState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    stations: Dict[str, RailStation] = Field(default_factory=_seed_stations)
    rail_services: Dict[str, RailService] = Field(default_factory=_seed_rail_services)
    fare_rules: Dict[str, FareRule] = Field(default_factory=_seed_fare_rules)
    hotels: Dict[str, Hotel] = Field(default_factory=_seed_hotels)
    rate_plans: Dict[str, RatePlan] = Field(default_factory=_seed_rate_plans)
    room_availability: Dict[str, RoomAvailability] = Field(default_factory=_seed_room_availability)
    visits: Dict[str, VisitMirror] = Field(default_factory=dict)
    rail_offers: Dict[str, RailFareOffer] = Field(default_factory=dict)
    room_offers: Dict[str, RoomOffer] = Field(default_factory=dict)
    rail_bookings: Dict[str, RailBooking] = Field(default_factory=dict)
    lodging_bookings: Dict[str, LodgingBooking] = Field(default_factory=dict)
    notices: Dict[str, RailScheduleChange] = Field(default_factory=dict)
    travel_references: Dict[str, TravelBookingReference] = Field(default_factory=dict)
    travel_reference_revisions: Dict[str, TravelReferenceRevision] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": [
        "/stations",
        "/rail_services",
        "/fare_rules",
        "/hotels",
        "/rate_plans",
        "/room_availability",
    ],
    "advance": [
        "/rail_services",
        "/notices",
        "/room_availability",
    ],
    "protected": ["/current_time"],
    "collections": {
        "/visits": {"key": "mirror_id"},
        "/stations": {"key": "station_code"},
        "/rail_services": {"key": "trip_id"},
        "/fare_rules": {"key": "fare_rule_code"},
        "/hotels": {"key": "hotel_id"},
        "/rate_plans": {"key": "rate_plan_code"},
        "/room_availability": {"key": "observation_id"},
        "/rail_offers": {"key": "offer_id"},
        "/room_offers": {"key": "offer_id"},
        "/rail_bookings": {"key": "rail_booking_reference"},
        "/lodging_bookings": {"key": "lodging_booking_reference"},
        "/notices": {"key": "notice_id"},
        "/travel_references": {"key": "travel_booking_reference"},
        "/travel_reference_revisions": {"key": "revision_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: record links and conserved room-nights."""
    visits = after.get("visits") or {}
    services = after.get("rail_services") or {}
    hotels = after.get("hotels") or {}
    visit_refs = {row.get("visit_reference") for row in visits.values()}

    for key, booking in (after.get("rail_bookings") or {}).items():
        if booking.get("visit_reference") not in visit_refs:
            raise ValueError(
                f"rail booking {key}: visit_reference {booking.get('visit_reference')} has no mirrored visit; "
                f"accepted values are the mirrored references {sorted(v for v in visit_refs if v)}."
            )
        if booking.get("trip_id") not in services:
            raise ValueError(
                f"rail booking {key}: trip_id {booking.get('trip_id')} is not in rail_services; "
                f"accepted values are {sorted(services)}."
            )

    for key, offer in (after.get("rail_offers") or {}).items():
        if offer.get("trip_id") not in services:
            raise ValueError(
                f"rail offer {key}: trip_id {offer.get('trip_id')} is not in rail_services; "
                f"accepted values are {sorted(services)}."
            )

    for key, booking in (after.get("lodging_bookings") or {}).items():
        if booking.get("visit_reference") not in visit_refs:
            raise ValueError(
                f"lodging booking {key}: visit_reference {booking.get('visit_reference')} has no mirrored visit."
            )
        if booking.get("hotel_id") not in hotels:
            raise ValueError(
                f"lodging booking {key}: hotel_id {booking.get('hotel_id')} is not in hotels; "
                f"accepted values are {sorted(hotels)}."
            )

    for key, offer in (after.get("room_offers") or {}).items():
        if offer.get("hotel_id") not in hotels:
            raise ValueError(
                f"room offer {key}: hotel_id {offer.get('hotel_id')} is not in hotels; "
                f"accepted values are {sorted(hotels)}."
            )

    for key, reference in (after.get("travel_references") or {}).items():
        if reference.get("visit_reference") not in visit_refs:
            raise ValueError(
                f"travel reference {key}: visit_reference {reference.get('visit_reference')} has no mirrored visit."
            )

    groups: Dict[tuple, List[dict]] = {}
    for row in (after.get("room_availability") or {}).values():
        groups.setdefault((row["hotel_id"], row["room_type_code"], row["stay_date"]), []).append(row)
    for key, rows in groups.items():
        total = sum(int(row["rooms_delta"]) for row in rows)
        if total < 0:
            raise ValueError(
                f"room-nights for {key[0]}/{key[1]}/{key[2]} balance to {total}; observations must never "
                f"oversell the property (accepted balance is 0 or more)."
            )
        latest = max(rows, key=lambda row: _id_suffix(str(row["observation_id"])))
        if int(latest["rooms_remaining"]) != total:
            raise ValueError(
                f"room-nights for {key[0]}/{key[1]}/{key[2]}: latest observation "
                f"{latest['observation_id']} reports {latest['rooms_remaining']} remaining but the deltas "
                f"balance to {total}; accepted rooms_remaining is {total}."
            )


class TravelBook:
    def __init__(self, config: dict):
        self.config = TravelBookState(**config)

    # ---------------------------------------------------------------- clock helpers

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_iso(self) -> str:
        return _iso_utc(self._now())

    def _plus_minutes_iso(self, minutes: int) -> str:
        return _iso_utc(self._now() + timedelta(minutes=minutes))

    # ---------------------------------------------------------------- lookups

    def _active_visit(self, visit_reference: str) -> Optional[VisitMirror]:
        for visit in self.config.visits.values():
            if visit.visit_reference == visit_reference and visit.status == "ACTIVE":
                return visit
        return None

    def _visit_version(self, visit_reference: str, version: int) -> Optional[VisitMirror]:
        return self.config.visits.get(f"{visit_reference}#v{version}")

    def _version_in_force(self, service: RailService) -> Optional[TimetableVersion]:
        current = [row for row in service.timetable_versions if row.status == "CURRENT"]
        return current[-1] if current else None

    @staticmethod
    def _timetable_version(service: RailService, name: str) -> Optional[TimetableVersion]:
        for row in service.timetable_versions:
            if row.version == name:
                return row
        return None

    def _stop_time(self, version: TimetableVersion, station_code: str) -> Optional[StopTime]:
        for stop in version.stop_times:
            if stop.station_code == station_code:
                return stop
        return None

    def _operates(self, service: RailService, service_date: str) -> bool:
        try:
            day = _date_only(service_date)
        except ValueError:
            return False
        cal = service.service_calendar
        if service_date < cal.start_date or service_date > cal.end_date:
            return False
        return day.weekday() in cal.days_of_week

    def _seats_taken(self, trip_id: str, service_date: str, fare_class: str) -> int:
        total = 0
        for booking in self.config.rail_bookings.values():
            if (
                booking.trip_id == trip_id
                and booking.service_date == service_date
                and booking.fare_class == fare_class
                and booking.status in LIVE_RAIL_STATUSES
            ):
                total += booking.travellers
        return total

    def _seats_remaining(self, service: RailService, service_date: str, fare_class: str) -> int:
        capacity = service.coach_capacity if fare_class == "COACH" else service.business_capacity
        return capacity - self._seats_taken(service.trip_id, service_date, fare_class)

    def _rooms_remaining(self, hotel_id: str, room_type_code: str, stay_date: str) -> int:
        total = 0
        for row in self.config.room_availability.values():
            if (
                row.hotel_id == hotel_id
                and row.room_type_code == room_type_code
                and row.stay_date == stay_date
            ):
                total += row.rooms_delta
        return total

    def _rooms_held(self, hotel_id: str, room_type_code: str, stay_date: str) -> int:
        total = 0
        for booking in self.config.lodging_bookings.values():
            if (
                booking.hotel_id == hotel_id
                and booking.room_type_code == room_type_code
                and booking.status in LIVE_LODGING_STATUSES
            ):
                nights = self._nights(booking.check_in_date, booking.check_out_date)
                if stay_date in nights:
                    total += booking.rooms
        return total

    def _append_observation(
        self, hotel_id: str, room_type_code: str, stay_date: str, delta: int, reason: str
    ) -> RoomAvailability:
        current = self._rooms_remaining(hotel_id, room_type_code, stay_date)
        observation_id = self._next_id("OBS-", self.config.room_availability.keys())
        row = RoomAvailability(
            observation_id=observation_id,
            hotel_id=hotel_id,
            room_type_code=room_type_code,
            stay_date=stay_date,
            rooms_delta=delta,
            rooms_remaining=current + delta,
            reason=reason,
            as_of=self._now_iso(),
        )
        self.config.room_availability[observation_id] = row
        return row

    @staticmethod
    def _next_id(prefix: str, existing: Iterable[str]) -> str:
        highest = 0
        for key in existing:
            if isinstance(key, str) and key.startswith(prefix):
                suffix = key[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        return f"{prefix}{highest + 1:04d}"

    @staticmethod
    def _nights(check_in: str, check_out: str) -> List[str]:
        start = _date_only(check_in)
        end = _date_only(check_out)
        nights: List[str] = []
        cursor = start
        while cursor < end:
            nights.append(cursor.isoformat())
            cursor = cursor + timedelta(days=1)
        return nights

    def _room_type(self, hotel: Hotel, code: str) -> Optional[RoomType]:
        for room_type in hotel.room_types:
            if room_type.room_type_code == code:
                return room_type
        return None

    # ---------------------------------------------------------------- compliance

    def _rail_compliance(self, booking: RailBooking, visit: VisitMirror) -> tuple:
        service = self.config.rail_services.get(booking.trip_id)
        if (
            visit.accessibility_code in STEP_FREE_ACCESS
            and service is not None
            and not service.accessible
        ):
            return (
                "BREACH",
                f"visit version {visit.version} requires {visit.accessibility_code} rail but "
                f"{booking.trip_id} is not step-free accessible.",
            )
        if booking.direction == "OUTBOUND":
            if not booking.booked_arrival_local > visit.arrival_after_local:
                return (
                    "BREACH",
                    f"visit version {visit.version} arrival_after_local {visit.arrival_after_local}: "
                    f"booked arrival {booking.booked_arrival_local} is not after it.",
                )
        else:
            if not booking.scheduled_departure_local < visit.departure_before_local:
                return (
                    "BREACH",
                    f"visit version {visit.version} departure_before_local {visit.departure_before_local}: "
                    f"scheduled departure {booking.scheduled_departure_local} is not before it.",
                )
        return ("OK", None)

    def _lodging_compliance(self, booking: LodgingBooking, visit: VisitMirror) -> tuple:
        nights = visit.required_nights
        if nights:
            expected_out = (_date_only(nights[-1]) + timedelta(days=1)).isoformat()
            if booking.check_in_date != nights[0] or booking.check_out_date != expected_out:
                return (
                    "BREACH",
                    f"visit version {visit.version} requires the nights {nights[0]} to {nights[-1]}; "
                    f"the booking covers {booking.check_in_date} to {booking.check_out_date}.",
                )
        hotel = self.config.hotels.get(booking.hotel_id)
        if visit.accessibility_code in STEP_FREE_ACCESS and hotel is not None:
            room_type = self._room_type(hotel, booking.room_type_code)
            if room_type is None or not room_type.step_free:
                return (
                    "BREACH",
                    f"visit version {visit.version} requires {visit.accessibility_code} lodging but "
                    f"{booking.hotel_id}/{booking.room_type_code} is not a step-free room type.",
                )
        return ("OK", None)

    def _recompute_compliance(self, visit_reference: str) -> None:
        visit = self._active_visit(visit_reference)
        if visit is None:
            return
        for booking in self.config.rail_bookings.values():
            if booking.visit_reference == visit_reference and booking.status in LIVE_RAIL_STATUSES:
                status, reason = self._rail_compliance(booking, visit)
                booking.window_compliance = status
                booking.window_compliance_reason = reason
        for booking in self.config.lodging_bookings.values():
            if booking.visit_reference == visit_reference and booking.status in LIVE_LODGING_STATUSES:
                status, reason = self._lodging_compliance(booking, visit)
                booking.window_compliance = status
                booking.window_compliance_reason = reason

    # ---------------------------------------------------------------- travel reference

    def _travel_reference_for_visit(self, visit_reference: str) -> Optional[TravelBookingReference]:
        for reference in self.config.travel_references.values():
            if reference.visit_reference == visit_reference:
                return reference
        return None

    def _snapshot_travel_reference(self, reference: TravelBookingReference) -> None:
        revision_id = f"{reference.travel_booking_reference}#{reference.revision}"
        self.config.travel_reference_revisions[revision_id] = TravelReferenceRevision(
            revision_id=revision_id,
            travel_booking_reference=reference.travel_booking_reference,
            visit_reference=reference.visit_reference,
            revision=reference.revision,
            rail_booking_reference=reference.rail_booking_reference,
            lodging_booking_reference=reference.lodging_booking_reference,
            booked_arrival_local=reference.booked_arrival_local,
            booked_arrival_utc=reference.booked_arrival_utc,
            hotel_address=reference.hotel_address.model_copy(deep=True),
            status=reference.status,
            change_summary=reference.change_summary,
            recorded_at=reference.updated_at,
        )

    def _refresh_travel_reference(
        self,
        reference: TravelBookingReference,
        rail_reference: str,
        lodging_reference: str,
        summary: str,
    ) -> TravelBookingReference:
        rail = self.config.rail_bookings[rail_reference]
        lodging = self.config.lodging_bookings[lodging_reference]
        reference.rail_booking_reference = rail_reference
        reference.lodging_booking_reference = lodging_reference
        reference.booked_arrival_local = rail.booked_arrival_local
        reference.booked_arrival_utc = rail.booked_arrival_utc
        reference.hotel_address = lodging.hotel_address.model_copy(deep=True)
        reference.revision += 1
        reference.status = "REVISED"
        reference.change_summary = summary
        reference.updated_at = self._now_iso()
        self._snapshot_travel_reference(reference)
        return reference

    def _auto_revise_for_rail(self, visit_reference: str, old_ref: str, new_ref: str, summary: str) -> None:
        reference = self._travel_reference_for_visit(visit_reference)
        if reference is None or reference.status == "CANCELLED":
            return
        if reference.rail_booking_reference != old_ref:
            return
        self._refresh_travel_reference(
            reference, new_ref, reference.lodging_booking_reference, summary
        )

    def _auto_revise_for_lodging(
        self, visit_reference: str, old_ref: str, new_ref: str, summary: str
    ) -> None:
        reference = self._travel_reference_for_visit(visit_reference)
        if reference is None or reference.status == "CANCELLED":
            return
        if reference.lodging_booking_reference != old_ref:
            return
        self._refresh_travel_reference(
            reference, reference.rail_booking_reference, new_ref, summary
        )

    def _cancel_cited_reference(self, visit_reference: str, rail_ref: Optional[str], lodging_ref: Optional[str], summary: str) -> None:
        reference = self._travel_reference_for_visit(visit_reference)
        if reference is None or reference.status == "CANCELLED":
            return
        if rail_ref is not None and reference.rail_booking_reference != rail_ref:
            return
        if lodging_ref is not None and reference.lodging_booking_reference != lodging_ref:
            return
        reference.revision += 1
        reference.status = "CANCELLED"
        reference.change_summary = summary
        reference.updated_at = self._now_iso()
        self._snapshot_travel_reference(reference)

    def _close_change_cases(self) -> None:
        for notice in self.config.notices.values():
            if notice.change_case_status == "CLOSED":
                continue
            open_rows = False
            for booking_ref in notice.matched_rail_booking_references:
                booking = self.config.rail_bookings.get(booking_ref)
                if booking is not None and booking.status in LIVE_RAIL_STATUSES:
                    open_rows = True
            if not open_rows:
                notice.change_case_status = "CLOSED"

    # ---------------------------------------------------------------- serializers

    def _visit_view(self, visit: VisitMirror) -> dict:
        return {
            "visit_reference": visit.visit_reference,
            "version": visit.version,
            "supersedes_version": visit.supersedes_version,
            "superseded_by_version": visit.superseded_by_version,
            "status": visit.status,
            "speaker_name": visit.speaker_name,
            "origin_city": visit.origin_city,
            "arrival_after_local": visit.arrival_after_local,
            "departure_before_local": visit.departure_before_local,
            "dietary_code": visit.dietary_code,
            "accessibility_code": visit.accessibility_code,
            "meeting_needs": [need.model_dump() for need in visit.meeting_needs],
            "required_nights": list(visit.required_nights),
            "received_at": visit.received_at,
        }

    def _rail_summary(self, booking: RailBooking) -> dict:
        return {
            "rail_booking_reference": booking.rail_booking_reference,
            "direction": booking.direction,
            "trip_id": booking.trip_id,
            "route_id": booking.route_id,
            "service_date": booking.service_date,
            "origin_station_code": booking.origin_station_code,
            "destination_station_code": booking.destination_station_code,
            "scheduled_departure_local": booking.scheduled_departure_local,
            "scheduled_departure_utc": booking.scheduled_departure_utc,
            "scheduled_arrival_local": booking.scheduled_arrival_local,
            "scheduled_arrival_utc": booking.scheduled_arrival_utc,
            "booked_arrival_local": booking.booked_arrival_local,
            "booked_arrival_utc": booking.booked_arrival_utc,
            "fare_class": booking.fare_class,
            "travellers": booking.travellers,
            "passenger_name": booking.passenger_name,
            "fare_paid_usd": booking.fare_paid_usd,
            "fare_rule_code": booking.fare_rule_code,
            "timetable_version_at_booking": booking.timetable_version_at_booking,
            "status": booking.status,
            "revision": booking.revision,
            "supersedes": booking.supersedes,
            "superseded_by": booking.superseded_by,
            "change_notice_id": booking.change_notice_id,
            "window_compliance": booking.window_compliance,
            "window_compliance_reason": booking.window_compliance_reason,
            "cancelled_at": booking.cancelled_at,
            "refund_due_usd": booking.refund_due_usd,
            "cancellation_charge_usd": booking.cancellation_charge_usd,
            "created_at": booking.created_at,
            "updated_at": booking.updated_at,
        }

    def _lodging_summary(self, booking: LodgingBooking) -> dict:
        return {
            "lodging_booking_reference": booking.lodging_booking_reference,
            "hotel_id": booking.hotel_id,
            "hotel_address": booking.hotel_address.model_dump(),
            "room_type_code": booking.room_type_code,
            "rate_plan_code": booking.rate_plan_code,
            "rate_plan_version": booking.rate_plan_version,
            "check_in_date": booking.check_in_date,
            "check_out_date": booking.check_out_date,
            "nights": booking.nights,
            "rooms": booking.rooms,
            "guest_name": booking.guest_name,
            "total_usd": booking.total_usd,
            "free_cancellation_deadline_local": booking.free_cancellation_deadline_local,
            "status": booking.status,
            "revision": booking.revision,
            "supersedes": booking.supersedes,
            "superseded_by": booking.superseded_by,
            "replacement_reason": booking.replacement_reason,
            "rooms_released": booking.rooms_released,
            "late_arrival_expected_local": booking.late_arrival_expected_local,
            "late_arrival_note": booking.late_arrival_note,
            "window_compliance": booking.window_compliance,
            "window_compliance_reason": booking.window_compliance_reason,
            "cancelled_at": booking.cancelled_at,
            "refund_due_usd": booking.refund_due_usd,
            "cancellation_charge_usd": booking.cancellation_charge_usd,
            "created_at": booking.created_at,
            "updated_at": booking.updated_at,
        }

    def _travel_summary(self, reference: TravelBookingReference) -> dict:
        return {
            "travel_booking_reference": reference.travel_booking_reference,
            "revision": reference.revision,
            "status": reference.status,
            "booked_arrival_local": reference.booked_arrival_local,
            "hotel_address": reference.hotel_address.model_dump(),
        }

    def _visit_bookings(self, visit_reference: str) -> tuple:
        rail = [
            self._rail_summary(row)
            for row in sorted(
                self.config.rail_bookings.values(), key=lambda row: row.rail_booking_reference
            )
            if row.visit_reference == visit_reference
        ]
        lodging = [
            self._lodging_summary(row)
            for row in sorted(
                self.config.lodging_bookings.values(), key=lambda row: row.lodging_booking_reference
            )
            if row.visit_reference == visit_reference
        ]
        return rail, lodging

    def _validate_meeting_needs(self, meeting_needs) -> tuple:
        if not isinstance(meeting_needs, list):
            return None, _err(
                "INVALID_MEETING_NEEDS", "meeting_needs must be a list of meeting objects.", "meeting_needs"
            )
        rows: List[MeetingNeed] = []
        for index, item in enumerate(meeting_needs):
            if not isinstance(item, dict):
                return None, _err(
                    "INVALID_MEETING_NEEDS",
                    f"meeting_needs[{index}] must be an object with meeting_kind, date, start_local, end_local and room_name.",
                    "meeting_needs",
                )
            kind = item.get("meeting_kind")
            if kind not in ("KEYNOTE", "ROUNDTABLE", "BRIEFING"):
                return None, _err(
                    "UNKNOWN_MEETING_KIND",
                    f"meeting_needs[{index}].meeting_kind {kind!r} is not one of KEYNOTE, ROUNDTABLE or BRIEFING.",
                    "meeting_needs",
                )
            try:
                _date_only(item.get("date"))
            except (ValueError, TypeError):
                return None, _err(
                    "INVALID_MEETING_DATE",
                    f"meeting_needs[{index}].date must be a YYYY-MM-DD date.",
                    "meeting_needs",
                )
            start_local = item.get("start_local")
            end_local = item.get("end_local")
            for label, value in (("start_local", start_local), ("end_local", end_local)):
                if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
                    return None, _err(
                        "INVALID_MEETING_TIME",
                        f"meeting_needs[{index}].{label} must be HH:MM local time.",
                        "meeting_needs",
                    )
                try:
                    datetime.strptime(value, "%H:%M")
                except ValueError:
                    return None, _err(
                        "INVALID_MEETING_TIME",
                        f"meeting_needs[{index}].{label} must be HH:MM local time.",
                        "meeting_needs",
                    )
            room_name = item.get("room_name")
            if not isinstance(room_name, str):
                return None, _err(
                    "INVALID_MEETING_NEEDS",
                    f"meeting_needs[{index}].room_name must be a string.",
                    "meeting_needs",
                )
            rows.append(
                MeetingNeed(
                    meeting_kind=kind,
                    date=item["date"],
                    start_local=start_local,
                    end_local=end_local,
                    room_name=room_name,
                )
            )
        return rows, None

    # ---------------------------------------------------------------- visit tools

    @tool
    def record_visit_mirror(
        self,
        visit_reference: str,
        speaker_name: str,
        origin_city: str,
        arrival_after_local: str,
        departure_before_local: str,
        dietary_code: str,
        accessibility_code: str,
        meeting_needs: List[Dict[str, str]],
    ) -> dict:
        """Mirror the SpeakerDesk visit handoff that gates every search, offer, booking and travel reference.

        Args:
            visit_reference: Opaque SpeakerDesk reference; TravelBook never mints it.
            speaker_name: Speaker named on the accepted invitation.
            origin_city: Speaker's origin city (e.g. Chicago); its station is the OUTBOUND origin.
            arrival_after_local: Earliest permitted local arrival, wall clock YYYY-MM-DDTHH:MM:SS, strict.
            departure_before_local: Latest permitted local departure, wall clock YYYY-MM-DDTHH:MM:SS, strict.
            dietary_code: NONE, VEGETARIAN, VEGAN, GLUTEN_FREE or NUT_FREE; carried, never acted on here.
            accessibility_code: NONE, STEP_FREE, WHEELCHAIR_SPACE or SIGN_INTERPRETER.
            meeting_needs: Objects with meeting_kind (KEYNOTE, ROUNDTABLE, BRIEFING), date (YYYY-MM-DD),
                start_local and end_local (HH:MM) and room_name.

        Returns:
            The new mirror version, the visit's rail and lodging bookings with window compliance, and the
            cited travel booking reference. Changed values create a superseding version; identical values
            are refused and change nothing.
        """
        if not isinstance(visit_reference, str) or not visit_reference.strip():
            return _err(
                "VISIT_REFERENCE_REQUIRED",
                "A non-empty SpeakerDesk visit_reference is required; TravelBook never mints one.",
                "visit_reference",
            )
        if not isinstance(speaker_name, str) or not speaker_name.strip():
            return _err("SPEAKER_NAME_REQUIRED", "speaker_name must be a non-empty string.", "speaker_name")
        if not isinstance(origin_city, str) or not origin_city.strip():
            return _err("ORIGIN_CITY_REQUIRED", "origin_city must be a non-empty string.", "origin_city")
        try:
            arrival = _local_dt(arrival_after_local)
            departure = _local_dt(departure_before_local)
        except (ValueError, TypeError):
            return _err(
                "INVALID_WINDOW",
                "arrival_after_local and departure_before_local must be local wall clock "
                "YYYY-MM-DDTHH:MM:SS without offset.",
                "arrival_after_local",
            )
        if not arrival < departure:
            return _err(
                "INVALID_WINDOW",
                f"arrival_after_local {arrival_after_local} must be strictly before "
                f"departure_before_local {departure_before_local}.",
                "arrival_after_local",
            )
        if dietary_code not in ("NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE"):
            return _err(
                "UNKNOWN_DIETARY_CODE",
                f"dietary_code {dietary_code!r} is not one of NONE, VEGETARIAN, VEGAN, GLUTEN_FREE, NUT_FREE.",
                "dietary_code",
            )
        if accessibility_code not in (
            "NONE",
            "STEP_FREE",
            "WHEELCHAIR_SPACE",
            "SIGN_INTERPRETER",
        ):
            return _err(
                "UNKNOWN_ACCESSIBILITY_CODE",
                f"accessibility_code {accessibility_code!r} is not one of NONE, STEP_FREE, "
                "WHEELCHAIR_SPACE, SIGN_INTERPRETER.",
                "accessibility_code",
            )
        needs, error = self._validate_meeting_needs(meeting_needs)
        if error is not None:
            return error

        nights: List[str] = []
        cursor = arrival.date()
        while cursor < departure.date():
            nights.append(cursor.isoformat())
            cursor = cursor + timedelta(days=1)

        existing = [
            row for row in self.config.visits.values() if row.visit_reference == visit_reference
        ]
        active = self._active_visit(visit_reference)
        if active is not None:
            same = (
                active.arrival_after_local == arrival_after_local
                and active.departure_before_local == departure_before_local
                and active.dietary_code == dietary_code
                and active.accessibility_code == accessibility_code
                and active.speaker_name == speaker_name
                and active.origin_city == origin_city
                and [need.model_dump() for need in active.meeting_needs]
                == [need.model_dump() for need in needs]
            )
            if same:
                return _err(
                    "DUPLICATE_VISIT_VERSION",
                    f"Visit {visit_reference} version {active.version} already holds these exact values; "
                    "nothing was recorded.",
                    "visit_reference",
                )
        next_version = max((row.version for row in existing), default=0) + 1
        if active is not None:
            active.status = "SUPERSEDED"
            active.superseded_by_version = next_version

        mirror = VisitMirror(
            mirror_id=f"{visit_reference}#v{next_version}",
            visit_reference=visit_reference,
            version=next_version,
            supersedes_version=active.version if active is not None else None,
            superseded_by_version=None,
            status="ACTIVE",
            speaker_name=speaker_name,
            origin_city=origin_city,
            arrival_after_local=arrival_after_local,
            departure_before_local=departure_before_local,
            dietary_code=dietary_code,
            accessibility_code=accessibility_code,
            meeting_needs=needs,
            required_nights=nights,
            received_at=self._now_iso(),
        )
        self.config.visits[mirror.mirror_id] = mirror
        self._recompute_compliance(visit_reference)

        rail, lodging = self._visit_bookings(visit_reference)
        reference = self._travel_reference_for_visit(visit_reference)
        return {
            "visit": self._visit_view(mirror),
            "rail_bookings": rail,
            "lodging_bookings": lodging,
            "travel_booking_reference": self._travel_summary(reference) if reference else None,
        }

    @tool
    def get_visit(self, visit_reference: str, version: Optional[int] = None) -> dict:
        """Read a mirrored visit with its windows, bookings, compliance flags and cited travel reference.

        Args:
            visit_reference: Visit reference previously mirrored from SpeakerDesk.
            version: Specific mirror version to read; omit for the ACTIVE version.

        Returns:
            The mirror version, every rail and lodging booking for the visit with status, revision,
            window_compliance, passenger or guest name, fare or total and any late-arrival note, plus the
            travel reference summary and attention items. Never writes.
        """
        if not isinstance(visit_reference, str) or not visit_reference.strip():
            return _err("VISIT_REFERENCE_REQUIRED", "A non-empty visit_reference is required.", "visit_reference")
        rows = [row for row in self.config.visits.values() if row.visit_reference == visit_reference]
        if not rows:
            return _err(
                "VISIT_NOT_FOUND",
                f"No visit mirror exists for visit_reference {visit_reference}.",
                "visit_reference",
            )
        if version is None:
            mirror = self._active_visit(visit_reference)
            if mirror is None:
                mirror = max(rows, key=lambda row: row.version)
        else:
            if not isinstance(version, int) or isinstance(version, bool):
                return _err("INVALID_VERSION", "version must be an integer.", "version")
            mirror = self._visit_version(visit_reference, version)
            if mirror is None:
                available = sorted(row.version for row in rows)
                return _err(
                    "VISIT_VERSION_NOT_FOUND",
                    f"Visit {visit_reference} has no version {version}; recorded versions are {available}.",
                    "version",
                )
        rail, lodging = self._visit_bookings(visit_reference)
        reference = self._travel_reference_for_visit(visit_reference)
        attention: List[str] = []
        for row in rail + lodging:
            if row["window_compliance"] == "BREACH":
                attention.append(f"{row.get('rail_booking_reference') or row.get('lodging_booking_reference')} BREACH")
        for row in rail:
            if row["status"] == "CHANGE_PENDING":
                attention.append(f"{row['rail_booking_reference']} CHANGE_PENDING")
        return {
            "visit": self._visit_view(mirror),
            "rail_bookings": rail,
            "lodging_bookings": lodging,
            "travel_booking_reference": self._travel_summary(reference) if reference else None,
            "attention": attention,
        }

    @tool
    def list_visits(self, status: Optional[str] = None) -> dict:
        """List mirrored visits with active version, speaker, windows and booking counts.

        Args:
            status: Optional filter on the active visit version status: ACTIVE or SUPERSEDED.

        Returns:
            One row per visit_reference with its active version, windows, accessibility code, active rail and
            lodging booking counts, travel reference status and a needs_attention flag, plus the count.
        """
        if status is not None and status not in ("ACTIVE", "SUPERSEDED"):
            return _err(
                "UNKNOWN_STATUS",
                f"status {status!r} is not ACTIVE or SUPERSEDED.",
                "status",
            )
        rows: List[dict] = []
        references = sorted({row.visit_reference for row in self.config.visits.values()})
        for visit_reference in references:
            active = self._active_visit(visit_reference)
            if active is None:
                versions = sorted(
                    (row for row in self.config.visits.values() if row.visit_reference == visit_reference),
                    key=lambda row: row.version,
                )
                active = versions[-1]
            if status is not None and active.status != status:
                continue
            rail = [
                row
                for row in self.config.rail_bookings.values()
                if row.visit_reference == visit_reference and row.status in LIVE_RAIL_STATUSES
            ]
            lodging = [
                row
                for row in self.config.lodging_bookings.values()
                if row.visit_reference == visit_reference and row.status in LIVE_LODGING_STATUSES
            ]
            reference = self._travel_reference_for_visit(visit_reference)
            needs_attention = any(
                row.window_compliance == "BREACH" or row.status == "CHANGE_PENDING" for row in rail
            ) or any(row.window_compliance == "BREACH" for row in lodging)
            rows.append(
                {
                    "visit_reference": visit_reference,
                    "active_version": active.version,
                    "speaker_name": active.speaker_name,
                    "arrival_after_local": active.arrival_after_local,
                    "departure_before_local": active.departure_before_local,
                    "accessibility_code": active.accessibility_code,
                    "rail_bookings_active": len(rail),
                    "lodging_bookings_active": len(lodging),
                    "travel_booking_reference_status": reference.status if reference else None,
                    "needs_attention": needs_attention,
                }
            )
        return {"visits": rows, "count": len(rows)}

    # ---------------------------------------------------------------- rail discovery

    def _class_rule(self, service: RailService, fare_class: str) -> FareRule:
        if fare_class == "BUSINESS":
            return self.config.fare_rules["BUSINESS-FLEX"]
        code = COACH_FARE_RULE_BY_TRIP.get(service.trip_id, "COACH-FLEX")
        return self.config.fare_rules[code]

    def _rail_offer_view(self, offer: RailFareOffer) -> dict:
        rule = self.config.fare_rules[offer.fare_rule_code]
        service = self.config.rail_services[offer.trip_id]
        version = self._timetable_version(service, offer.timetable_version)
        departure = self._stop_time(version, service.origin_station_code) if version else None
        arrival = self._stop_time(version, service.destination_station_code) if version else None
        effective = offer.status
        if offer.status == "ISSUED" and self._now() > _parse_instant(offer.expires_at):
            effective = "EXPIRED"
        return {
            "offer_id": offer.offer_id,
            "visit_reference": offer.visit_reference,
            "trip_id": offer.trip_id,
            "service_date": offer.service_date,
            "fare_class": offer.fare_class,
            "travellers": offer.travellers,
            "price_usd": offer.price_usd,
            "fare_rule_code": offer.fare_rule_code,
            "fare_rule": {
                "refundable": rule.refundable,
                "changeable": rule.changeable,
                "free_cancellation_hours_before_departure": rule.free_cancellation_hours_before_departure,
                "refund_percent_outside_window": rule.refund_percent_outside_window,
                "refund_percent_inside_window": rule.refund_percent_inside_window,
                "change_fee_usd": rule.change_fee_usd,
            },
            "timetable_version": offer.timetable_version,
            "departure_local": departure.departure_time_local if departure else None,
            "arrival_local": arrival.arrival_time_local if arrival else None,
            "free_cancellation_deadline_local": offer.free_cancellation_deadline_local,
            "free_cancellation_deadline_utc": offer.free_cancellation_deadline_utc,
            "expires_at": offer.expires_at,
            "places_remaining": offer.places_remaining,
            "status": offer.status,
            "effective_status": effective,
            "withdrawal_reason": offer.withdrawal_reason,
            "revalidation": offer.revalidation.model_dump() if offer.revalidation else None,
            "issued_at": offer.issued_at,
        }

    @tool
    def search_rail_offers(
        self,
        visit_reference: str,
        origin_station_code: str,
        destination_station_code: str,
        service_date: str,
        travellers: int,
        fare_class: Optional[str] = None,
        earliest_departure_local: Optional[str] = None,
        latest_arrival_local: Optional[str] = None,
    ) -> dict:
        """Issue time-limited priced rail offers for corridor services inside the visit windows.

        Args:
            visit_reference: Mirrored visit the offers are issued for.
            origin_station_code: Boarding station code: CHI for the outbound, BLM for the return.
            destination_station_code: Alighting station code: BLM for the outbound, CHI for the return.
            service_date: Local service date, YYYY-MM-DD.
            travellers: Party size, at least 1; also checked against seats left.
            fare_class: Optional COACH or BUSINESS filter; omit for one offer per class.
            earliest_departure_local: Optional local HH:MM:SS lower bound on departure.
            latest_arrival_local: Optional local HH:MM:SS upper bound on arrival.

        Returns:
            One ISSUED offer per operating service and fare class with local departure and arrival, seats
            remaining, timetable version and expiry, plus the count and the versions in force. An empty
            result is explained by get_rail_service. Never books anything.
        """
        visit = self._active_visit(visit_reference)
        if visit is None:
            return _err(
                "VISIT_NOT_FOUND",
                f"No active visit mirror exists for visit_reference {visit_reference}; mirror the "
                "SpeakerDesk handoff first.",
                "visit_reference",
            )
        for field_name, code in (
            ("origin_station_code", origin_station_code),
            ("destination_station_code", destination_station_code),
        ):
            if code not in self.config.stations:
                return _err(
                    "UNKNOWN_STATION",
                    f"Station code {code} is not in the corridor catalogue; known codes are "
                    f"{sorted(self.config.stations)}.",
                    field_name,
                )
        if origin_station_code == destination_station_code:
            return _err(
                "SAME_STATION",
                "origin_station_code and destination_station_code must differ.",
                "destination_station_code",
            )
        if fare_class is not None and fare_class not in ("COACH", "BUSINESS"):
            return _err(
                "UNKNOWN_FARE_CLASS",
                f"fare_class {fare_class!r} is not COACH or BUSINESS.",
                "fare_class",
            )
        if not isinstance(travellers, int) or isinstance(travellers, bool) or travellers < 1:
            return _err("INVALID_TRAVELLERS", "travellers must be an integer of at least 1.", "travellers")
        try:
            _date_only(service_date)
        except (ValueError, TypeError):
            return _err(
                "INVALID_SERVICE_DATE", "service_date must be a YYYY-MM-DD date.", "service_date"
            )
        for label, value in (
            ("earliest_departure_local", earliest_departure_local),
            ("latest_arrival_local", latest_arrival_local),
        ):
            if value is None:
                continue
            if not isinstance(value, str) or len(value) != 8 or value.count(":") != 2:
                return _err(
                    "INVALID_LOCAL_TIME",
                    f"{label} must be local wall clock HH:MM:SS.",
                    label,
                )
            try:
                datetime.strptime(value, "%H:%M:%S")
            except ValueError:
                return _err(
                    "INVALID_LOCAL_TIME",
                    f"{label} must be local wall clock HH:MM:SS.",
                    label,
                )
        calendars = [
            service.service_calendar
            for service in self.config.rail_services.values()
            if service.origin_station_code == origin_station_code
            and service.destination_station_code == destination_station_code
        ]
        if not calendars:
            return _err(
                "NO_CORRIDOR",
                f"No corridor service runs from {origin_station_code} to {destination_station_code}.",
                "origin_station_code",
            )
        if not any(cal.start_date <= service_date <= cal.end_date for cal in calendars):
            return _err(
                "SERVICE_DATE_OUTSIDE_CALENDAR",
                f"service_date {service_date} is outside every corridor service calendar "
                f"({calendars[0].start_date} to {calendars[0].end_date}).",
                "service_date",
            )

        classes = [fare_class] if fare_class else ["COACH", "BUSINESS"]
        offers: List[dict] = []
        versions_in_force: List[str] = []
        for trip_id in sorted(self.config.rail_services):
            service = self.config.rail_services[trip_id]
            if (
                service.origin_station_code != origin_station_code
                or service.destination_station_code != destination_station_code
                or not self._operates(service, service_date)
            ):
                continue
            version = self._version_in_force(service)
            if version is None or version.cancelled:
                continue
            departure_stop = self._stop_time(version, origin_station_code)
            arrival_stop = self._stop_time(version, destination_station_code)
            if departure_stop is None or arrival_stop is None:
                continue
            if version.version not in versions_in_force:
                versions_in_force.append(version.version)
            if earliest_departure_local is not None and departure_stop.departure_time_local < earliest_departure_local:
                continue
            if latest_arrival_local is not None and arrival_stop.arrival_time_local > latest_arrival_local:
                continue
            for class_code in classes:
                capacity = (
                    service.coach_capacity if class_code == "COACH" else service.business_capacity
                )
                if capacity <= 0:
                    continue
                remaining = self._seats_remaining(service, service_date, class_code)
                if remaining < travellers:
                    continue
                rule = self._class_rule(service, class_code)
                departure_local = f"{service_date}T{departure_stop.departure_time_local}"
                deadline_local_dt = _local_dt(departure_local) - timedelta(
                    hours=rule.free_cancellation_hours_before_departure
                )
                offer_id = self._next_id("ROF-", self.config.rail_offers.keys())
                offer = RailFareOffer(
                    offer_id=offer_id,
                    visit_reference=visit_reference,
                    trip_id=trip_id,
                    service_date=service_date,
                    fare_class=class_code,
                    travellers=travellers,
                    price_usd=_money(_cents(rule.amount_usd) * travellers),
                    fare_rule_code=rule.fare_rule_code,
                    timetable_version=version.version,
                    free_cancellation_deadline_local=deadline_local_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                    free_cancellation_deadline_utc=_local_to_utc_iso(
                        deadline_local_dt.strftime("%Y-%m-%dT%H:%M:%S")
                    ),
                    expires_at=self._plus_minutes_iso(OFFER_TTL_MINUTES),
                    places_remaining=remaining,
                    status="ISSUED",
                    issued_at=self._now_iso(),
                )
                self.config.rail_offers[offer_id] = offer
                offers.append(
                    {
                        "offer_id": offer.offer_id,
                        "trip_id": offer.trip_id,
                        "service_date": offer.service_date,
                        "fare_class": offer.fare_class,
                        "travellers": offer.travellers,
                        "price_usd": offer.price_usd,
                        "fare_rule_code": offer.fare_rule_code,
                        "timetable_version": offer.timetable_version,
                        "departure_local": departure_stop.departure_time_local,
                        "arrival_local": arrival_stop.arrival_time_local,
                        "places_remaining": offer.places_remaining,
                        "free_cancellation_deadline_local": offer.free_cancellation_deadline_local,
                        "free_cancellation_deadline_utc": offer.free_cancellation_deadline_utc,
                        "expires_at": offer.expires_at,
                        "status": offer.status,
                    }
                )
        return {
            "offers": offers,
            "count": len(offers),
            "timetable_versions_in_force": versions_in_force,
        }

    @tool
    def get_rail_offer(self, offer_id: str) -> dict:
        """Read one rail offer in full with its fare rule terms and stored revalidation verdict.

        Args:
            offer_id: Offer identifier returned by search_rail_offers.

        Returns:
            The offer with fare rule terms, local departure and arrival, cancellation deadlines, expiry,
            seats remaining, stored status and effective_status (EXPIRED once the clock passes expiry).
            Never changes state.
        """
        offer = self.config.rail_offers.get(offer_id) if isinstance(offer_id, str) else None
        if offer is None:
            return _err(
                "OFFER_NOT_FOUND", "No rail offer exists with the supplied offer_id.", "offer_id"
            )
        return {"offer": self._rail_offer_view(offer)}

    @tool
    def revalidate_rail_offer(self, visit_reference: str, offer_id: str) -> dict:
        """Re-check a rail offer against the clock, inventory and timetable version, storing the verdict.

        Args:
            visit_reference: Mirrored visit the offer was issued for.
            offer_id: Rail offer to revalidate.

        Returns:
            The stored verdict with status VALID or INVALID, checked_at, reason_code, expected and confirmed
            price and seats, plus booking_ready. A failed verdict is a normal outcome and blocks booking.
        """
        offer = self.config.rail_offers.get(offer_id) if isinstance(offer_id, str) else None
        if offer is None:
            return _err(
                "OFFER_NOT_FOUND", "No rail offer exists with the supplied offer_id.", "offer_id"
            )
        if offer.visit_reference != visit_reference:
            return _err(
                "OFFER_VISIT_MISMATCH",
                f"Offer {offer_id} belongs to visit {offer.visit_reference}, not {visit_reference}.",
                "visit_reference",
            )
        service = self.config.rail_services[offer.trip_id]
        rule = self.config.fare_rules[offer.fare_rule_code]
        version = self._version_in_force(service)
        remaining = self._seats_remaining(service, offer.service_date, offer.fare_class)
        expected = _money(_cents(rule.amount_usd) * offer.travellers)
        reason: Optional[str] = None
        if offer.status != "ISSUED":
            reason = "OFFER_NOT_ISSUED"
        elif self._now() > _parse_instant(offer.expires_at):
            reason = "OFFER_EXPIRED"
        elif version is None or version.version != offer.timetable_version:
            reason = "TIMETABLE_VERSION_SUPERSEDED"
        elif remaining < offer.travellers:
            reason = "INSUFFICIENT_PLACES"
        elif _cents(offer.price_usd) != expected:
            reason = "PRICE_CHANGED"
        verdict = RailRevalidation(
            status="VALID" if reason is None else "INVALID",
            checked_at=self._now_iso(),
            reason_code=reason,
            expected_price_usd=expected,
            confirmed_price_usd=expected,
            confirmed_places_remaining=remaining,
            timetable_version=version.version if version is not None else offer.timetable_version,
        )
        offer.revalidation = verdict
        return {
            "offer_id": offer.offer_id,
            "revalidation": verdict.model_dump(),
            "booking_ready": verdict.status == "VALID",
        }

    @tool
    def get_rail_service(self, trip_id: str, service_date: str) -> dict:
        """Read a service's stop times under the timetable version in force, plus any governing notice.

        Args:
            trip_id: Trip identifier, e.g. TRN-406.
            service_date: Local service date, YYYY-MM-DD; determines the version in force and any notice.

        Returns:
            Route, calendar, capacities, accessibility, every published timetable version with status and stop
            times, the version in force, seats remaining per class and the governing change notice if any.
        """
        service = self.config.rail_services.get(trip_id) if isinstance(trip_id, str) else None
        if service is None:
            return _err(
                "TRIP_NOT_FOUND",
                f"No corridor service exists with trip_id {trip_id}; known trips are "
                f"{sorted(self.config.rail_services)}.",
                "trip_id",
            )
        try:
            _date_only(service_date)
        except (ValueError, TypeError):
            return _err(
                "INVALID_SERVICE_DATE", "service_date must be a YYYY-MM-DD date.", "service_date"
            )
        if not self._operates(service, service_date):
            return _err(
                "SERVICE_NOT_OPERATING",
                f"{trip_id} does not operate on {service_date}; its calendar runs "
                f"{service.service_calendar.start_date} to {service.service_calendar.end_date} on days "
                f"{service.service_calendar.days_of_week}.",
                "service_date",
            )
        version = self._version_in_force(service)
        compact = service_date.replace("-", "")
        notice = None
        for row in self.config.notices.values():
            if row.trip_id == trip_id and row.service_date == compact and row.status != "RETRACTED":
                notice = {
                    "notice_id": row.notice_id,
                    "previous_timetable_version": row.previous_timetable_version,
                    "new_timetable_version": row.new_timetable_version,
                    "effect": row.effect,
                    "cause": row.cause,
                    "severity_level": row.severity_level,
                    "header_text": row.header_text,
                    "revised_arrival_local": row.revised_arrival_local,
                    "change_case_status": row.change_case_status,
                }
                break
        return {
            "trip_id": service.trip_id,
            "route_id": service.route_id,
            "origin_station_code": service.origin_station_code,
            "destination_station_code": service.destination_station_code,
            "accessible": service.accessible,
            "coach_capacity": service.coach_capacity,
            "business_capacity": service.business_capacity,
            "service_date": service_date,
            "timetable_version_in_force": version.version if version else None,
            "stop_times": [stop.model_dump() for stop in (version.stop_times if version else [])],
            "timetable_versions": [
                {
                    "version": row.version,
                    "status": row.status,
                    "published_at": row.published_at,
                    "supersedes": row.supersedes,
                    "cancelled": row.cancelled,
                }
                for row in service.timetable_versions
            ],
            "seats_remaining": {
                "COACH": self._seats_remaining(service, service_date, "COACH"),
                "BUSINESS": self._seats_remaining(service, service_date, "BUSINESS"),
            },
            "governing_notice": notice,
        }

    # ---------------------------------------------------------------- rail booking

    def _fresh_revalidation(self, offer: RailFareOffer) -> Optional[str]:
        verdict = offer.revalidation
        if verdict is None:
            return "REVALIDATION_REQUIRED"
        if verdict.status != "VALID":
            return "REVALIDATION_INVALID"
        if verdict.checked_at < offer.issued_at:
            return "REVALIDATION_REQUIRED"
        if self._now() - _parse_instant(verdict.checked_at) > timedelta(minutes=REVALIDATION_WINDOW_MINUTES):
            return "REVALIDATION_STALE"
        return None

    def _rail_booking_view(self, booking: RailBooking) -> dict:
        rule = self.config.fare_rules.get(booking.fare_rule_code)
        view = {
            "rail_booking_reference": booking.rail_booking_reference,
            "visit_reference": booking.visit_reference,
            "direction": booking.direction,
            "offer_id": booking.offer_id,
            "trip_id": booking.trip_id,
            "route_id": booking.route_id,
            "service_date": booking.service_date,
            "origin_station_code": booking.origin_station_code,
            "destination_station_code": booking.destination_station_code,
            "scheduled_departure_local": booking.scheduled_departure_local,
            "scheduled_departure_utc": booking.scheduled_departure_utc,
            "scheduled_arrival_local": booking.scheduled_arrival_local,
            "scheduled_arrival_utc": booking.scheduled_arrival_utc,
            "booked_arrival_local": booking.booked_arrival_local,
            "booked_arrival_utc": booking.booked_arrival_utc,
            "fare_class": booking.fare_class,
            "travellers": booking.travellers,
            "passenger_name": booking.passenger_name,
            "fare_paid_usd": booking.fare_paid_usd,
            "fare_rule_code": booking.fare_rule_code,
            "timetable_version_at_booking": booking.timetable_version_at_booking,
            "status": booking.status,
            "revision": booking.revision,
            "supersedes": booking.supersedes,
            "superseded_by": booking.superseded_by,
            "change_notice_id": booking.change_notice_id,
            "window_compliance": booking.window_compliance,
            "window_compliance_reason": booking.window_compliance_reason,
            "cancelled_at": booking.cancelled_at,
            "refund_due_usd": booking.refund_due_usd,
            "cancellation_charge_usd": booking.cancellation_charge_usd,
            "created_at": booking.created_at,
            "updated_at": booking.updated_at,
        }
        if rule is not None:
            view["free_cancellation_deadline_local"] = None
            view["free_cancellation_deadline_utc"] = None
            departure = _local_dt(booking.scheduled_departure_local)
            deadline = departure - timedelta(hours=rule.free_cancellation_hours_before_departure)
            view["free_cancellation_deadline_local"] = deadline.strftime("%Y-%m-%dT%H:%M:%S")
            view["free_cancellation_deadline_utc"] = _local_to_utc_iso(
                deadline.strftime("%Y-%m-%dT%H:%M:%S")
            )
        return view

    def _direction_for(self, service: RailService) -> str:
        return "OUTBOUND" if service.destination_station_code == "BLM" else "RETURN"

    def _live_rail_for_visit(self, visit_reference: str, direction: str) -> List[RailBooking]:
        return [
            row
            for row in self.config.rail_bookings.values()
            if row.visit_reference == visit_reference
            and row.direction == direction
            and row.status in LIVE_RAIL_STATUSES
        ]

    def _check_offer_for_booking(
        self, visit: VisitMirror, offer: RailFareOffer
    ) -> Optional[dict]:
        if offer.visit_reference != visit.visit_reference:
            return _err(
                "OFFER_VISIT_MISMATCH",
                f"Offer {offer.offer_id} belongs to visit {offer.visit_reference}, not "
                f"{visit.visit_reference}.",
                "offer_id",
            )
        if offer.status != "ISSUED":
            return _err(
                "OFFER_NOT_ISSUED",
                f"Offer {offer.offer_id} is {offer.status} and can no longer be booked.",
                "offer_id",
            )
        if self._now() > _parse_instant(offer.expires_at):
            return _err(
                "OFFER_EXPIRED",
                f"Offer {offer.offer_id} expired at {offer.expires_at}; search again for a fresh offer.",
                "offer_id",
            )
        problem = self._fresh_revalidation(offer)
        if problem is not None:
            return _err(
                problem,
                f"Offer {offer.offer_id} has no VALID revalidation within the last "
                f"{REVALIDATION_WINDOW_MINUTES} minutes; call revalidate_rail_offer first.",
                "offer_id",
            )
        service = self.config.rail_services[offer.trip_id]
        remaining = self._seats_remaining(service, offer.service_date, offer.fare_class)
        if remaining < offer.travellers:
            return _err(
                "INSUFFICIENT_PLACES",
                f"Offer {offer.offer_id} prices {offer.travellers} traveller(s) but only {remaining} "
                f"{offer.fare_class} place(s) remain on {offer.trip_id} {offer.service_date}.",
                "offer_id",
            )
        version = self._version_in_force(service)
        if version is None or version.version != offer.timetable_version:
            return _err(
                "TIMETABLE_VERSION_SUPERSEDED",
                f"Offer {offer.offer_id} was priced against {offer.timetable_version} but the version in "
                f"force is {version.version if version else 'none'}; search and revalidate on the new version.",
                "offer_id",
            )
        if visit.accessibility_code in STEP_FREE_ACCESS and not service.accessible:
            return _err(
                "SERVICE_NOT_STEP_FREE",
                f"Visit {visit.visit_reference} requires {visit.accessibility_code} travel but "
                f"{service.trip_id} does not offer step-free boarding.",
                "offer_id",
            )
        return None

    def _create_rail_booking(
        self,
        visit: VisitMirror,
        offer: RailFareOffer,
        passenger_name: str,
        revision: int,
        supersedes: Optional[str],
        notice_id: Optional[str],
    ) -> RailBooking:
        service = self.config.rail_services[offer.trip_id]
        version = self._timetable_version(service, offer.timetable_version)
        departure = self._stop_time(version, service.origin_station_code)
        arrival = self._stop_time(version, service.destination_station_code)
        departure_local = f"{offer.service_date}T{departure.departure_time_local}"
        arrival_local = f"{offer.service_date}T{arrival.arrival_time_local}"
        reference = self._next_id("RB-2026-", self.config.rail_bookings.keys())
        now = self._now_iso()
        booking = RailBooking(
            rail_booking_reference=reference,
            visit_reference=visit.visit_reference,
            direction=self._direction_for(service),
            offer_id=offer.offer_id,
            trip_id=service.trip_id,
            route_id=service.route_id,
            service_date=offer.service_date,
            origin_station_code=service.origin_station_code,
            destination_station_code=service.destination_station_code,
            scheduled_departure_local=departure_local,
            scheduled_departure_utc=_local_to_utc_iso(departure_local),
            scheduled_arrival_local=arrival_local,
            scheduled_arrival_utc=_local_to_utc_iso(arrival_local),
            booked_arrival_local=arrival_local,
            booked_arrival_utc=_local_to_utc_iso(arrival_local),
            fare_class=offer.fare_class,
            travellers=offer.travellers,
            passenger_name=passenger_name,
            fare_paid_usd=offer.price_usd,
            fare_rule_code=offer.fare_rule_code,
            timetable_version_at_booking=offer.timetable_version,
            status="BOOKED",
            revision=revision,
            supersedes=supersedes,
            superseded_by=None,
            change_notice_id=notice_id,
            window_compliance="OK",
            window_compliance_reason=None,
            created_at=now,
            updated_at=now,
        )
        status, reason = self._rail_compliance(booking, visit)
        booking.window_compliance = status
        booking.window_compliance_reason = reason
        offer.status = "CONSUMED"
        self.config.rail_bookings[reference] = booking
        return booking

    @tool
    def book_rail(
        self, visit_reference: str, offer_id: str, passenger_name: str
    ) -> dict:
        """Buy a rail segment against a revalidated offer, deriving the booked arrival from the timetable.

        Args:
            visit_reference: Mirrored visit the booking is made for.
            offer_id: Rail offer already revalidated with a VALID verdict in the last 15 minutes.
            passenger_name: Traveller name on the ticket, e.g. Dr. Lena Kowalski.

        Returns:
            The new BOOKED rail booking with local and UTC scheduled and booked times, fare, timetable version
            at booking and window_compliance. The arrival is derived from the stop time and never typed.
        """
        visit = self._active_visit(visit_reference)
        if visit is None:
            return _err(
                "VISIT_NOT_FOUND",
                f"No active visit mirror exists for visit_reference {visit_reference}.",
                "visit_reference",
            )
        offer = self.config.rail_offers.get(offer_id) if isinstance(offer_id, str) else None
        if offer is None:
            return _err(
                "OFFER_NOT_FOUND", "No rail offer exists with the supplied offer_id.", "offer_id"
            )
        if not isinstance(passenger_name, str) or not passenger_name.strip():
            return _err(
                "PASSENGER_NAME_REQUIRED", "passenger_name must be a non-empty string.", "passenger_name"
            )
        problem = self._check_offer_for_booking(visit, offer)
        if problem is not None:
            return problem
        service = self.config.rail_services[offer.trip_id]
        direction = self._direction_for(service)
        if self._live_rail_for_visit(visit_reference, direction):
            existing = self._live_rail_for_visit(visit_reference, direction)[0]
            return _err(
                "LIVE_BOOKING_EXISTS",
                f"Visit {visit_reference} already holds live {direction} booking "
                f"{existing.rail_booking_reference}; cancel or rebook it first.",
                "visit_reference",
            )
        version = self._timetable_version(service, offer.timetable_version)
        departure = self._stop_time(version, service.origin_station_code)
        arrival = self._stop_time(version, service.destination_station_code)
        if direction == "OUTBOUND":
            derived = f"{offer.service_date}T{arrival.arrival_time_local}"
            if not derived > visit.arrival_after_local:
                return _err(
                    "ARRIVAL_BEFORE_WINDOW",
                    f"Derived arrival {derived} is not after the visit arrival window "
                    f"{visit.arrival_after_local}.",
                    "offer_id",
                )
        else:
            derived = f"{offer.service_date}T{departure.departure_time_local}"
            if not derived < visit.departure_before_local:
                return _err(
                    "DEPARTURE_AFTER_WINDOW",
                    f"Derived departure {derived} is not before the visit departure window "
                    f"{visit.departure_before_local}.",
                    "offer_id",
                )
        booking = self._create_rail_booking(visit, offer, passenger_name, 1, None, None)
        return {"rail_booking": self._rail_booking_view(booking)}

    @tool
    def rebook_rail(
        self,
        visit_reference: str,
        rail_booking_reference: str,
        offer_id: str,
        reason: str,
    ) -> dict:
        """Replace a booked or change-pending segment with a revalidated replacement, keeping history readable.

        Args:
            visit_reference: Mirrored visit the booking belongs to.
            rail_booking_reference: Predecessor rail booking being replaced.
            offer_id: Replacement rail offer on the timetable version now in force, already revalidated.
            reason: Why the segment is replaced, e.g. timetable notice moved the arrival to 22:15.

        Returns:
            The successor booking, the predecessor's REBOOKED status and successor reference, the revised
            travel booking reference if one cited the predecessor, and the change case status.
        """
        visit = self._active_visit(visit_reference)
        if visit is None:
            return _err(
                "VISIT_NOT_FOUND",
                f"No active visit mirror exists for visit_reference {visit_reference}.",
                "visit_reference",
            )
        predecessor = (
            self.config.rail_bookings.get(rail_booking_reference)
            if isinstance(rail_booking_reference, str)
            else None
        )
        if predecessor is None:
            return _err(
                "BOOKING_NOT_FOUND",
                f"No rail booking exists with reference {rail_booking_reference}.",
                "rail_booking_reference",
            )
        if predecessor.visit_reference != visit_reference:
            return _err(
                "BOOKING_VISIT_MISMATCH",
                f"Rail booking {rail_booking_reference} belongs to visit "
                f"{predecessor.visit_reference}, not {visit_reference}.",
                "rail_booking_reference",
            )
        if predecessor.status not in LIVE_RAIL_STATUSES:
            return _err(
                "BOOKING_NOT_LIVE",
                f"Rail booking {rail_booking_reference} is {predecessor.status}; only a BOOKED or "
                "CHANGE_PENDING segment can be replaced.",
                "rail_booking_reference",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _err("REASON_REQUIRED", "reason must be a non-empty string.", "reason")
        offer = self.config.rail_offers.get(offer_id) if isinstance(offer_id, str) else None
        if offer is None:
            return _err(
                "OFFER_NOT_FOUND", "No rail offer exists with the supplied offer_id.", "offer_id"
            )
        problem = self._check_offer_for_booking(visit, offer)
        if problem is not None:
            return problem
        service = self.config.rail_services[offer.trip_id]
        if self._direction_for(service) != predecessor.direction:
            return _err(
                "DIRECTION_MISMATCH",
                f"Offer {offer_id} is {self._direction_for(service)} but booking "
                f"{rail_booking_reference} is {predecessor.direction}.",
                "offer_id",
            )
        version = self._timetable_version(service, offer.timetable_version)
        departure = self._stop_time(version, service.origin_station_code)
        arrival = self._stop_time(version, service.destination_station_code)
        if predecessor.direction == "OUTBOUND":
            derived = f"{offer.service_date}T{arrival.arrival_time_local}"
            if not derived > visit.arrival_after_local:
                return _err(
                    "ARRIVAL_BEFORE_WINDOW",
                    f"Replacement arrival {derived} is not after the visit arrival window "
                    f"{visit.arrival_after_local}.",
                    "offer_id",
                )
        else:
            derived = f"{offer.service_date}T{departure.departure_time_local}"
            if not derived < visit.departure_before_local:
                return _err(
                    "DEPARTURE_AFTER_WINDOW",
                    f"Replacement departure {derived} is not before the visit departure window "
                    f"{visit.departure_before_local}.",
                    "offer_id",
                )
        successor = self._create_rail_booking(
            visit,
            offer,
            predecessor.passenger_name,
            predecessor.revision + 1,
            predecessor.rail_booking_reference,
            predecessor.change_notice_id,
        )
        predecessor.status = "REBOOKED"
        predecessor.superseded_by = successor.rail_booking_reference
        predecessor.updated_at = self._now_iso()
        self._auto_revise_for_rail(
            visit_reference,
            predecessor.rail_booking_reference,
            successor.rail_booking_reference,
            f"rebooked arrival {successor.booked_arrival_local[11:16]}: {reason}",
        )
        self._close_change_cases()
        reference = self._travel_reference_for_visit(visit_reference)
        return {
            "rail_booking": self._rail_booking_view(successor),
            "predecessor": {
                "rail_booking_reference": predecessor.rail_booking_reference,
                "status": predecessor.status,
                "superseded_by": predecessor.superseded_by,
            },
            "travel_booking_reference": self._travel_summary(reference) if reference else None,
            "change_case_status": self._case_status_for(predecessor.change_notice_id),
        }

    def _case_status_for(self, notice_id: Optional[str]) -> Optional[str]:
        if not notice_id:
            return None
        notice = self.config.notices.get(notice_id)
        return notice.change_case_status if notice is not None else None

    @tool
    def cancel_rail_booking(self, visit_reference: str, rail_booking_reference: str) -> dict:
        """Cancel a live rail booking under the fare rule recorded at purchase, recording refund due.

        Args:
            visit_reference: Mirrored visit the booking belongs to.
            rail_booking_reference: Rail booking to cancel.

        Returns:
            The CANCELLED booking with cancelled_at, the fare paid, the free-cancellation deadline, refund due
            and cancellation charge, the travel reference if it cited this booking, and the change case status.
        """
        booking = (
            self.config.rail_bookings.get(rail_booking_reference)
            if isinstance(rail_booking_reference, str)
            else None
        )
        if booking is None:
            return _err(
                "BOOKING_NOT_FOUND",
                f"No rail booking exists with reference {rail_booking_reference}.",
                "rail_booking_reference",
            )
        if booking.visit_reference != visit_reference:
            return _err(
                "BOOKING_VISIT_MISMATCH",
                f"Rail booking {rail_booking_reference} belongs to visit "
                f"{booking.visit_reference}, not {visit_reference}.",
                "visit_reference",
            )
        if booking.status == "REBOOKED":
            return _err(
                "BOOKING_SUPERSEDED",
                f"{rail_booking_reference} was replaced by {booking.superseded_by}; cancel the successor "
                "instead.",
                "rail_booking_reference",
            )
        if booking.status == "CANCELLED":
            return _err(
                "BOOKING_ALREADY_CANCELLED",
                f"{rail_booking_reference} was already cancelled at {booking.cancelled_at}.",
                "rail_booking_reference",
            )
        rule = self.config.fare_rules[booking.fare_rule_code]
        departure = _local_dt(booking.scheduled_departure_local)
        deadline = departure - timedelta(hours=rule.free_cancellation_hours_before_departure)
        now_local = self._now().astimezone(LOCAL_TZ).replace(tzinfo=None)
        fare = _cents(booking.fare_paid_usd)
        if now_local <= deadline:
            refund = fare
        else:
            refund = (fare * Decimal(rule.refund_percent_inside_window) / Decimal(100)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        booking.status = "CANCELLED"
        booking.cancelled_at = self._now_iso()
        booking.updated_at = self._now_iso()
        booking.refund_due_usd = float(refund)
        booking.cancellation_charge_usd = float(fare - refund)
        self._cancel_cited_reference(
            visit_reference,
            booking.rail_booking_reference,
            None,
            f"rail booking {booking.rail_booking_reference} cancelled",
        )
        self._close_change_cases()
        reference = self._travel_reference_for_visit(visit_reference)
        return {
            "rail_booking": self._rail_booking_view(booking),
            "travel_booking_reference": self._travel_summary(reference) if reference else None,
            "change_case_status": self._case_status_for(booking.change_notice_id),
        }

    # ---------------------------------------------------------------- notices

    @tool
    def record_rail_schedule_change(
        self,
        notice_id: str,
        trip_id: str,
        service_date: str,
        previous_timetable_version: str,
        new_timetable_version: str,
        schedule_relationship: str,
        effect: str,
        cause: str,
        severity_level: str,
        header_text: str,
        description_text: str,
        revised_arrival_local: str,
        active_period_start: str,
        active_period_end: Optional[str] = None,
        supersedes_notice_id: Optional[str] = None,
    ) -> dict:
        """Mirror a rail operator timetable-change notice and open the change case it triggers.

        Args:
            notice_id: Operator notice identifier, e.g. alert-TRN-406-20260806.
            trip_id: Trip the notice affects, e.g. TRN-406.
            service_date: Affected service date as YYYYMMDD, matching GTFS-RT startDate.
            previous_timetable_version: Version the bookings were priced against, e.g. 2026-SUMMER.
            new_timetable_version: Version the notice publishes, e.g. 2026-SUMMER-R1.
            schedule_relationship: SCHEDULED, SKIPPED, CANCELED, NO_DATA or UNSCHEDULED.
            effect: SIGNIFICANT_DELAYS, MODIFIED_SERVICE, NO_SERVICE, DETOUR or OTHER_EFFECT.
            cause: CONSTRUCTION, MAINTENANCE, WEATHER, TECHNICAL_PROBLEM or OTHER_CAUSE.
            severity_level: UNKNOWN_SEVERITY, INFO, WARNING or SEVERE.
            header_text: Short operator header, e.g. revised Bloomington arrival 22:15.
            description_text: Longer operator text naming the superseding timetable version.
            revised_arrival_local: Revised destination arrival, local wall clock YYYY-MM-DDTHH:MM:SS.
            active_period_start: UTC instant from which the notice is active.
            active_period_end: Optional UTC instant at which the notice lapses.
            supersedes_notice_id: Optional earlier notice this one corrects.

        Returns:
            The stored notice with its matched rail booking references and change case status, the published
            timetable version with coherent stop times, and the matched bookings now CHANGE_PENDING. Lodging and
            the travel reference are untouched.
        """
        if not isinstance(notice_id, str) or not notice_id.strip():
            return _err("NOTICE_ID_REQUIRED", "notice_id must be a non-empty string.", "notice_id")
        if notice_id in self.config.notices:
            return _err(
                "NOTICE_ALREADY_RECORDED",
                f"Notice {notice_id} is already mirrored; publish a corrected notice with a new notice_id "
                "and supersedes_notice_id.",
                "notice_id",
            )
        service = self.config.rail_services.get(trip_id) if isinstance(trip_id, str) else None
        if service is None:
            return _err(
                "TRIP_NOT_FOUND",
                f"No corridor service exists with trip_id {trip_id}; known trips are "
                f"{sorted(self.config.rail_services)}.",
                "trip_id",
            )
        if (
            not isinstance(service_date, str)
            or len(service_date) != 8
            or not service_date.isdigit()
        ):
            return _err(
                "INVALID_SERVICE_DATE",
                "service_date must be the GTFS-RT startDate form YYYYMMDD, e.g. 20260806.",
                "service_date",
            )
        local_date = f"{service_date[:4]}-{service_date[4:6]}-{service_date[6:]}"
        try:
            _date_only(local_date)
        except ValueError:
            return _err(
                "INVALID_SERVICE_DATE",
                f"service_date {service_date} is not a real calendar date.",
                "service_date",
            )
        if not self._operates(service, local_date):
            return _err(
                "SERVICE_NOT_OPERATING",
                f"{trip_id} does not operate on {local_date}.",
                "service_date",
            )
        in_force = self._version_in_force(service)
        if in_force is None or in_force.version != previous_timetable_version:
            return _err(
                "TIMETABLE_VERSION_MISMATCH",
                f"{previous_timetable_version} is not the version in force for {trip_id} on {service_date}; "
                f"the version in force is {in_force.version if in_force else 'none'}.",
                "previous_timetable_version",
            )
        if new_timetable_version == previous_timetable_version:
            return _err(
                "TIMETABLE_VERSION_UNCHANGED",
                "new_timetable_version must differ from previous_timetable_version.",
                "new_timetable_version",
            )
        if self._timetable_version(service, new_timetable_version) is not None:
            return _err(
                "TIMETABLE_VERSION_EXISTS",
                f"Timetable version {new_timetable_version} already exists for {trip_id}.",
                "new_timetable_version",
            )
        for label, value, allowed in (
            (
                "schedule_relationship",
                schedule_relationship,
                ("SCHEDULED", "SKIPPED", "CANCELED", "NO_DATA", "UNSCHEDULED"),
            ),
            (
                "effect",
                effect,
                ("SIGNIFICANT_DELAYS", "MODIFIED_SERVICE", "NO_SERVICE", "DETOUR", "OTHER_EFFECT"),
            ),
            (
                "cause",
                cause,
                ("CONSTRUCTION", "MAINTENANCE", "WEATHER", "TECHNICAL_PROBLEM", "OTHER_CAUSE"),
            ),
            (
                "severity_level",
                severity_level,
                ("UNKNOWN_SEVERITY", "INFO", "WARNING", "SEVERE"),
            ),
        ):
            if value not in allowed:
                return _err(
                    "UNKNOWN_ENUM_VALUE",
                    f"{label} {value!r} is not one of {', '.join(allowed)}.",
                    label,
                )
        for label, value in (
            ("header_text", header_text),
            ("description_text", description_text),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err("TEXT_REQUIRED", f"{label} must be a non-empty string.", label)
        try:
            revised = _local_dt(revised_arrival_local)
        except (ValueError, TypeError):
            return _err(
                "INVALID_REVISED_ARRIVAL",
                "revised_arrival_local must be local wall clock YYYY-MM-DDTHH:MM:SS without offset.",
                "revised_arrival_local",
            )
        if revised.date().isoformat() != local_date:
            return _err(
                "INVALID_REVISED_ARRIVAL",
                f"revised_arrival_local {revised_arrival_local} is not on the service date {local_date}.",
                "revised_arrival_local",
            )
        try:
            _parse_instant(active_period_start)
            if active_period_end is not None:
                _parse_instant(active_period_end)
        except (ValueError, TypeError):
            return _err(
                "INVALID_ACTIVE_PERIOD",
                "active_period_start and active_period_end must be UTC instants.",
                "active_period_start",
            )
        if supersedes_notice_id is not None:
            prior = self.config.notices.get(supersedes_notice_id)
            if prior is None:
                return _err(
                    "NOTICE_NOT_FOUND",
                    f"No notice exists with notice_id {supersedes_notice_id}.",
                    "supersedes_notice_id",
                )
            if prior.trip_id != trip_id or prior.service_date != service_date:
                return _err(
                    "NOTICE_MISMATCH",
                    f"Notice {supersedes_notice_id} covers {prior.trip_id} on {prior.service_date}, not "
                    f"{trip_id} on {service_date}.",
                    "supersedes_notice_id",
                )

        cancelled = schedule_relationship == "CANCELED" or effect == "NO_SERVICE"
        old_destination = self._stop_time(in_force, service.destination_station_code)
        if old_destination is None:
            return _err(
                "REVISED_ARRIVAL_MISMATCH",
                f"{trip_id} has no stop at destination station {service.destination_station_code} under "
                f"{in_force.version}, so a revised arrival cannot be published.",
                "revised_arrival_local",
            )
        revised_time = revised.strftime("%H:%M:%S")
        old_destination_arrival = datetime.combine(
            revised.date(), datetime.strptime(old_destination.arrival_time_local, "%H:%M:%S").time()
        )
        delta = revised - old_destination_arrival
        new_stops: List[StopTime] = []
        for stop in in_force.stop_times:
            if stop.stop_sequence < old_destination.stop_sequence:
                new_stops.append(stop.model_copy(deep=True))
                continue
            if stop.stop_sequence == old_destination.stop_sequence:
                new_stops.append(
                    stop.model_copy(
                        update={
                            "arrival_time_local": revised_time,
                            "departure_time_local": revised_time,
                        }
                    )
                )
                continue
            shifted_arrival = datetime.strptime(stop.arrival_time_local, "%H:%M:%S") + delta
            shifted_departure = datetime.strptime(stop.departure_time_local, "%H:%M:%S") + delta
            if shifted_arrival.date() != revised.date() or shifted_departure.date() != revised.date():
                return _err(
                    "IMPOSSIBLE_TIMETABLE",
                    f"Shifting {stop.station_code} by {delta} leaves the service date {local_date}; the notice "
                    "was not published.",
                    "revised_arrival_local",
                )
            new_stops.append(
                stop.model_copy(
                    update={
                        "arrival_time_local": shifted_arrival.strftime("%H:%M:%S"),
                        "departure_time_local": shifted_departure.strftime("%H:%M:%S"),
                    }
                )
            )
        origin_stop = next(
            (stop for stop in new_stops if stop.station_code == service.origin_station_code), None
        )
        if origin_stop is not None and revised_time <= origin_stop.departure_time_local:
            return _err(
                "IMPOSSIBLE_TIMETABLE",
                f"revised_arrival_local {revised_arrival_local} is not strictly later than the "
                f"{origin_stop.departure_time_local} departure of {origin_stop.station_code} under "
                f"{new_timetable_version}; the notice was not published.",
                "revised_arrival_local",
            )
        previous_stop: Optional[StopTime] = None
        for stop in new_stops:
            if stop.departure_time_local < stop.arrival_time_local:
                return _err(
                    "IMPOSSIBLE_TIMETABLE",
                    f"Stop {stop.station_code} departs {stop.departure_time_local} before it arrives "
                    f"{stop.arrival_time_local}; the notice was not published.",
                    "revised_arrival_local",
                )
            if previous_stop is not None and stop.arrival_time_local <= previous_stop.departure_time_local:
                return _err(
                    "IMPOSSIBLE_TIMETABLE",
                    f"Stop {stop.station_code} arrives {stop.arrival_time_local} at or before the "
                    f"{previous_stop.departure_time_local} departure of {previous_stop.station_code}; the "
                    "notice was not published.",
                    "revised_arrival_local",
                )
            previous_stop = stop
        terminal_stop = new_stops[-1] if new_stops else None
        if terminal_stop is not None and terminal_stop.departure_time_local != terminal_stop.arrival_time_local:
            return _err(
                "IMPOSSIBLE_TIMETABLE",
                f"Terminal stop {terminal_stop.station_code} departs {terminal_stop.departure_time_local} but "
                f"arrives {terminal_stop.arrival_time_local}; the notice was not published.",
                "revised_arrival_local",
            )
        in_force.status = "SUPERSEDED"
        new_version = TimetableVersion(
            version=new_timetable_version,
            published_at=self._now_iso(),
            status="CURRENT",
            supersedes=in_force.version,
            cancelled=cancelled,
            stop_times=new_stops,
        )
        service.timetable_versions.append(new_version)
        matched: List[str] = []
        for booking in sorted(
            self.config.rail_bookings.values(), key=lambda row: row.rail_booking_reference
        ):
            if (
                booking.trip_id == trip_id
                and booking.service_date == local_date
                and booking.status == "BOOKED"
            ):
                booking.status = "CHANGE_PENDING"
                booking.change_notice_id = notice_id
                booking.updated_at = self._now_iso()
                matched.append(booking.rail_booking_reference)
        notice = RailScheduleChange(
            notice_id=notice_id,
            trip_id=trip_id,
            service_date=service_date,
            previous_timetable_version=previous_timetable_version,
            new_timetable_version=new_timetable_version,
            schedule_relationship=schedule_relationship,
            effect=effect,
            cause=cause,
            severity_level=severity_level,
            header_text=header_text,
            description_text=description_text,
            active_period_start=active_period_start,
            active_period_end=active_period_end,
            revised_arrival_local=revised.strftime("%Y-%m-%dT%H:%M:%S"),
            published_at=self._now_iso(),
            status="PUBLISHED",
            supersedes_notice_id=supersedes_notice_id,
            matched_rail_booking_references=matched,
            change_case_status="OPEN" if matched else "CLOSED",
        )
        self.config.notices[notice_id] = notice
        if supersedes_notice_id is not None:
            self.config.notices[supersedes_notice_id].status = "CORRECTED"
        bookings = [
            {
                "rail_booking_reference": self.config.rail_bookings[ref].rail_booking_reference,
                "status": self.config.rail_bookings[ref].status,
                "change_notice_id": self.config.rail_bookings[ref].change_notice_id,
            }
            for ref in matched
        ]
        return {
            "notice": self._notice_view(notice),
            "timetable_version": {
                "version": new_version.version,
                "status": new_version.status,
                "supersedes": new_version.supersedes,
                "cancelled": new_version.cancelled,
                "stop_times": [stop.model_dump() for stop in new_version.stop_times],
            },
            "rail_bookings": bookings,
        }

    def _notice_view(self, notice: RailScheduleChange) -> dict:
        return {
            "notice_id": notice.notice_id,
            "trip_id": notice.trip_id,
            "service_date": notice.service_date,
            "previous_timetable_version": notice.previous_timetable_version,
            "new_timetable_version": notice.new_timetable_version,
            "schedule_relationship": notice.schedule_relationship,
            "effect": notice.effect,
            "cause": notice.cause,
            "severity_level": notice.severity_level,
            "header_text": notice.header_text,
            "description_text": notice.description_text,
            "active_period_start": notice.active_period_start,
            "active_period_end": notice.active_period_end,
            "revised_arrival_local": notice.revised_arrival_local,
            "status": notice.status,
            "supersedes_notice_id": notice.supersedes_notice_id,
            "published_at": notice.published_at,
            "matched_rail_booking_references": list(notice.matched_rail_booking_references),
            "change_case_status": notice.change_case_status,
        }

    @tool
    def list_rail_schedule_changes(
        self, change_case_status: Optional[str] = None, trip_id: Optional[str] = None
    ) -> dict:
        """List mirrored timetable-change notices with their matched bookings and change case status.

        Args:
            change_case_status: Optional filter, OPEN or CLOSED.
            trip_id: Optional filter on the affected trip, e.g. TRN-406.

        Returns:
            One row per notice, newest first, with trip, service date, previous and new timetable versions,
            effect, cause, severity, active period, status, matched booking references and change case status.
        """
        if change_case_status is not None and change_case_status not in ("OPEN", "CLOSED"):
            return _err(
                "UNKNOWN_CHANGE_CASE_STATUS",
                f"change_case_status {change_case_status!r} is not OPEN or CLOSED.",
                "change_case_status",
            )
        if trip_id is not None and trip_id not in self.config.rail_services:
            return _err(
                "TRIP_NOT_FOUND",
                f"No corridor service exists with trip_id {trip_id}.",
                "trip_id",
            )
        rows = [
            self._notice_view(row)
            for row in sorted(
                self.config.notices.values(), key=lambda row: (row.published_at, row.notice_id)
            )
            if (change_case_status is None or row.change_case_status == change_case_status)
            and (trip_id is None or row.trip_id == trip_id)
        ]
        rows.reverse()
        return {"notices": rows, "count": len(rows)}

    # ---------------------------------------------------------------- lodging discovery

    def _hotel_view(self, hotel: Hotel, nights: List[str]) -> dict:
        return {
            "hotel_id": hotel.hotel_id,
            "name": hotel.name,
            "address": hotel.address.model_dump(),
            "geo_code": hotel.geo_code.model_dump(),
            "distance": hotel.distance.model_dump(),
            "timezone": hotel.timezone,
            "check_in_time": hotel.check_in_time,
            "check_out_time": hotel.check_out_time,
            "front_desk_24h": hotel.front_desk_24h,
            "step_free_entrance": hotel.step_free_entrance,
            "room_types": [
                {
                    "room_type_code": room_type.room_type_code,
                    "bed_type": room_type.bed_type,
                    "category": room_type.category,
                    "max_occupancy": room_type.max_occupancy,
                    "step_free": room_type.step_free,
                    "rooms_remaining": {
                        night: self._rooms_remaining(hotel.hotel_id, room_type.room_type_code, night)
                        for night in nights
                    },
                }
                for room_type in hotel.room_types
            ],
        }

    @tool
    def search_hotels(
        self,
        visit_reference: str,
        radius_km: Optional[float] = None,
        check_in_date: Optional[str] = None,
        check_out_date: Optional[str] = None,
    ) -> dict:
        """Find Bloomington hotels near Kettler Hall with rooms left on each night of the stay.

        Args:
            visit_reference: Mirrored visit supplying the required nights and accessibility requirement.
            radius_km: Optional maximum distance from Kettler Hall in kilometres.
            check_in_date: Optional local check-in date YYYY-MM-DD; defaults to the visit's first night.
            check_out_date: Optional local check-out date YYYY-MM-DD; defaults to the day after the last night.

        Returns:
            Every ACTIVE hotel within the radius with address, distance, check-in and check-out times, 24-hour
            front desk, step-free facts, per-night rooms remaining, a step_free_suitable flag, the stay and the
            count. Never writes.
        """
        visit = self._active_visit(visit_reference)
        if visit is None:
            return _err(
                "VISIT_NOT_FOUND",
                f"No visit mirror exists for the supplied visit_reference {visit_reference}.",
                "visit_reference",
            )
        if radius_km is not None and (
            not isinstance(radius_km, (int, float)) or isinstance(radius_km, bool) or radius_km <= 0
        ):
            return _err("INVALID_RADIUS", "radius_km must be a positive number.", "radius_km")
        if check_in_date is None:
            if not visit.required_nights:
                return _err(
                    "NO_VISIT_NIGHTS",
                    f"Visit {visit_reference} has no required nights; supply check_in_date and check_out_date.",
                    "check_in_date",
                )
            check_in_date = visit.required_nights[0]
            check_out_date = check_out_date or (
                _date_only(visit.required_nights[-1]) + timedelta(days=1)
            ).isoformat()
        if check_out_date is None:
            return _err(
                "CHECK_OUT_REQUIRED",
                "check_out_date is required when check_in_date is supplied.",
                "check_out_date",
            )
        try:
            nights = self._nights(check_in_date, check_out_date)
        except (ValueError, TypeError):
            return _err(
                "INVALID_STAY", "check_in_date and check_out_date must be YYYY-MM-DD dates.", "check_in_date"
            )
        if not nights:
            return _err(
                "INVALID_STAY",
                f"check_out_date {check_out_date} must be after check_in_date {check_in_date}.",
                "check_out_date",
            )
        requires_step_free = visit.accessibility_code in STEP_FREE_ACCESS
        hotels: List[dict] = []
        for hotel_id in sorted(self.config.hotels):
            hotel = self.config.hotels[hotel_id]
            if hotel.status != "ACTIVE":
                continue
            if radius_km is not None and hotel.distance.value > radius_km:
                continue
            view = self._hotel_view(hotel, nights)
            view["step_free_suitable"] = any(
                room_type["step_free"]
                and all(room_type["rooms_remaining"].get(night, 0) >= 1 for night in nights)
                for room_type in view["room_types"]
            ) if requires_step_free else False
            hotels.append(view)
        return {
            "hotels": hotels,
            "stay": {"check_in_date": check_in_date, "check_out_date": check_out_date, "nights": len(nights)},
            "count": len(hotels),
        }

    @tool
    def get_hotel_availability(
        self,
        hotel_id: str,
        check_in_date: str,
        check_out_date: str,
        correct_room_type_code: Optional[str] = None,
        correct_stay_date: Optional[str] = None,
        correct_rooms_remaining: Optional[int] = None,
    ) -> dict:
        """Read room-night availability observations, optionally appending one corrected observation.

        Args:
            hotel_id: Property from search_hotels.
            check_in_date: Local first night of the read window, YYYY-MM-DD.
            check_out_date: Local check-out date; nights run up to the day before.
            correct_room_type_code: Optional room type to correct: KING, QUEEN-2 or ACCESSIBLE-KING.
            correct_stay_date: Optional night to correct, YYYY-MM-DD.
            correct_rooms_remaining: Optional corrected rooms remaining for that room type and night.

        Returns:
            Every observation across the nights with its delta, resulting rooms_remaining, reason and as_of,
            plus the resulting rooms_remaining per room type and night. All three correction fields must be
            supplied together. Never releases rooms held by live bookings.
        """
        hotel = self.config.hotels.get(hotel_id) if isinstance(hotel_id, str) else None
        if hotel is None:
            return _err(
                "HOTEL_NOT_FOUND",
                f"No hotel exists with hotel_id {hotel_id}; known properties are "
                f"{sorted(self.config.hotels)}.",
                "hotel_id",
            )
        try:
            nights = self._nights(check_in_date, check_out_date)
        except (ValueError, TypeError):
            return _err(
                "INVALID_STAY", "check_in_date and check_out_date must be YYYY-MM-DD dates.", "check_in_date"
            )
        if not nights:
            return _err(
                "INVALID_STAY",
                f"check_out_date {check_out_date} must be after check_in_date {check_in_date}.",
                "check_out_date",
            )
        correction_supplied = [
            value is not None
            for value in (correct_room_type_code, correct_stay_date, correct_rooms_remaining)
        ]
        if any(correction_supplied) and not all(correction_supplied):
            return _err(
                "PARTIAL_CORRECTION",
                "correct_room_type_code, correct_stay_date and correct_rooms_remaining must be supplied "
                "together to record a correction.",
                "correct_rooms_remaining",
            )
        if all(correction_supplied):
            if self._room_type(hotel, correct_room_type_code) is None:
                return _err(
                    "UNKNOWN_ROOM_TYPE",
                    f"{hotel_id} has no room type {correct_room_type_code}; its types are "
                    f"{[row.room_type_code for row in hotel.room_types]}.",
                    "correct_room_type_code",
                )
            try:
                _date_only(correct_stay_date)
            except (ValueError, TypeError):
                return _err(
                    "INVALID_STAY_DATE", "correct_stay_date must be YYYY-MM-DD.", "correct_stay_date"
                )
            if (
                not isinstance(correct_rooms_remaining, int)
                or isinstance(correct_rooms_remaining, bool)
                or correct_rooms_remaining < 0
            ):
                return _err(
                    "INVALID_ROOMS",
                    "correct_rooms_remaining must be an integer of 0 or more.",
                    "correct_rooms_remaining",
                )
            held = self._rooms_held(hotel_id, correct_room_type_code, correct_stay_date)
            if correct_rooms_remaining < held:
                return _err(
                    "CORRECTION_CONTRADICTS_BOOKING",
                    f"{held} {correct_room_type_code} room(s) are already held on {correct_stay_date}; "
                    "rooms_remaining cannot be set below that.",
                    "correct_rooms_remaining",
                )
            current = self._rooms_remaining(hotel_id, correct_room_type_code, correct_stay_date)
            delta = correct_rooms_remaining - current
            self._append_observation(
                hotel_id,
                correct_room_type_code,
                correct_stay_date,
                delta,
                "CORRECTED_OBSERVATION",
            )
        rows: List[dict] = []
        for night in nights:
            room_type_rows: List[dict] = []
            for room_type in hotel.room_types:
                observations = [
                    {
                        "observation_id": row.observation_id,
                        "rooms_delta": row.rooms_delta,
                        "rooms_remaining": row.rooms_remaining,
                        "reason": row.reason,
                        "as_of": row.as_of,
                    }
                    for row in sorted(
                        self.config.room_availability.values(),
                        key=lambda row: row.observation_id,
                    )
                    if row.hotel_id == hotel_id
                    and row.room_type_code == room_type.room_type_code
                    and row.stay_date == night
                ]
                if not observations:
                    continue
                room_type_rows.append(
                    {
                        "room_type_code": room_type.room_type_code,
                        "rooms_remaining": self._rooms_remaining(
                            hotel_id, room_type.room_type_code, night
                        ),
                        "observations": observations,
                    }
                )
            rows.append({"stay_date": night, "room_types": room_type_rows})
        return {"hotel_id": hotel_id, "nights": rows}

    # ---------------------------------------------------------------- room offers

    def _rate_plan_for(self, hotel_id: str, code: str) -> Optional[RatePlan]:
        plan = self.config.rate_plans.get(code)
        if plan is None or plan.status != "CURRENT" or hotel_id not in plan.hotel_ids:
            return None
        return plan

    def _room_offer_view(self, offer: RoomOffer) -> dict:
        hotel = self.config.hotels[offer.hotel_id]
        effective = offer.status
        if offer.status == "ISSUED" and self._now() > _parse_instant(offer.expires_at):
            effective = "EXPIRED"
        return {
            "offer_id": offer.offer_id,
            "visit_reference": offer.visit_reference,
            "hotel_id": offer.hotel_id,
            "hotel_address": hotel.address.model_dump(),
            "room_type_code": offer.room_type_code,
            "rate_plan_code": offer.rate_plan_code,
            "rate_plan_version": offer.rate_plan_version,
            "board_type": offer.board_type,
            "check_in_date": offer.check_in_date,
            "check_out_date": offer.check_out_date,
            "nights": offer.nights,
            "guests": offer.guests,
            "rooms": offer.rooms,
            "nightly_breakdown": [row.model_dump() for row in offer.nightly_breakdown],
            "total_usd": offer.total_usd,
            "free_cancellation_deadline_local": offer.free_cancellation_deadline_local,
            "expires_at": offer.expires_at,
            "available": offer.available,
            "status": offer.status,
            "effective_status": effective,
            "withdrawal_reason": offer.withdrawal_reason,
            "revalidation": offer.revalidation.model_dump() if offer.revalidation else None,
            "issued_at": offer.issued_at,
        }

    @tool
    def search_room_offers(
        self,
        visit_reference: str,
        hotel_id: str,
        check_in_date: str,
        check_out_date: str,
        rooms: int,
        guests: int,
    ) -> dict:
        """Issue time-limited USD room offers for a hotel and stay, one per room type and rate plan.

        Args:
            visit_reference: Mirrored visit the offers are issued for.
            hotel_id: Property from search_hotels, e.g. HTL-KETTLER-INN.
            check_in_date: Local check-in date YYYY-MM-DD, 2026-08-06 for the keynote stay.
            check_out_date: Local check-out date YYYY-MM-DD, 2026-08-08 for the keynote stay.
            rooms: Rooms requested, at least 1; each room-night must be available.
            guests: Adults staying; must fit the room type's occupancy times rooms.

        Returns:
            One ISSUED offer per room type and current rate plan with per-night breakdown, total, property-local
            cancellation deadline and expiry, plus the count. Sold-out or over-occupancy combinations are
            omitted; get_hotel_availability explains an empty result.
        """
        visit = self._active_visit(visit_reference)
        if visit is None:
            return _err(
                "VISIT_NOT_FOUND",
                f"No visit mirror exists for the supplied visit_reference {visit_reference}.",
                "visit_reference",
            )
        hotel = self.config.hotels.get(hotel_id) if isinstance(hotel_id, str) else None
        if hotel is None:
            return _err(
                "HOTEL_NOT_FOUND",
                f"No hotel exists with hotel_id {hotel_id}; known properties are "
                f"{sorted(self.config.hotels)}.",
                "hotel_id",
            )
        if not isinstance(rooms, int) or isinstance(rooms, bool) or rooms < 1:
            return _err("INVALID_ROOMS", "rooms must be an integer of at least 1.", "rooms")
        if not isinstance(guests, int) or isinstance(guests, bool) or guests < 1:
            return _err("INVALID_GUESTS", "guests must be an integer of at least 1.", "guests")
        try:
            nights = self._nights(check_in_date, check_out_date)
        except (ValueError, TypeError):
            return _err(
                "INVALID_STAY", "check_in_date and check_out_date must be YYYY-MM-DD dates.", "check_in_date"
            )
        if not nights:
            return _err(
                "INVALID_STAY",
                f"check_out_date {check_out_date} must be after check_in_date {check_in_date}.",
                "check_out_date",
            )
        if visit.required_nights and not set(visit.required_nights).issubset(set(nights)):
            return _err(
                "STAY_DOES_NOT_COVER_VISIT_NIGHTS",
                f"Visit {visit_reference} requires the nights {visit.required_nights}; the requested stay "
                f"{check_in_date} to {check_out_date} does not cover them.",
                "check_in_date",
            )
        offers: List[dict] = []
        for room_type in hotel.room_types:
            if guests > room_type.max_occupancy * rooms:
                continue
            for plan_code in sorted(self.config.rate_plans):
                plan = self._rate_plan_for(hotel_id, plan_code)
                if plan is None:
                    continue
                if not (plan.min_nights <= len(nights) <= plan.max_nights):
                    continue
                available = all(
                    self._rooms_remaining(hotel_id, room_type.room_type_code, night) >= rooms
                    for night in nights
                )
                if not available:
                    continue
                breakdown = [
                    NightRate(stay_date=night, rate_usd=_money(plan.nightly_rate_usd))
                    for night in nights
                ]
                total = _money(sum((_cents(row.rate_usd) for row in breakdown), Decimal("0")) * rooms)
                deadline_local: Optional[str] = None
                if plan.refundable:
                    check_in_local = _local_dt(f"{check_in_date}T{hotel.check_in_time}:00")
                    deadline = check_in_local - timedelta(
                        hours=plan.free_cancellation_hours_before_check_in
                    )
                    deadline_local = deadline.strftime("%Y-%m-%dT%H:%M:%S")
                offer_id = self._next_id("HOF-", self.config.room_offers.keys())
                offer = RoomOffer(
                    offer_id=offer_id,
                    visit_reference=visit_reference,
                    hotel_id=hotel_id,
                    room_type_code=room_type.room_type_code,
                    rate_plan_code=plan.rate_plan_code,
                    rate_plan_version=plan.version,
                    board_type=plan.board_type,
                    check_in_date=check_in_date,
                    check_out_date=check_out_date,
                    nights=len(nights),
                    guests=guests,
                    rooms=rooms,
                    nightly_breakdown=breakdown,
                    total_usd=total,
                    free_cancellation_deadline_local=deadline_local,
                    expires_at=self._plus_minutes_iso(OFFER_TTL_MINUTES),
                    available=True,
                    status="ISSUED",
                    issued_at=self._now_iso(),
                )
                self.config.room_offers[offer_id] = offer
                offers.append(
                    {
                        "offer_id": offer.offer_id,
                        "hotel_id": offer.hotel_id,
                        "room_type_code": offer.room_type_code,
                        "rate_plan_code": offer.rate_plan_code,
                        "rate_plan_version": offer.rate_plan_version,
                        "board_type": offer.board_type,
                        "check_in_date": offer.check_in_date,
                        "check_out_date": offer.check_out_date,
                        "nights": offer.nights,
                        "guests": offer.guests,
                        "rooms": offer.rooms,
                        "nightly_breakdown": [row.model_dump() for row in offer.nightly_breakdown],
                        "total_usd": offer.total_usd,
                        "free_cancellation_deadline_local": offer.free_cancellation_deadline_local,
                        "expires_at": offer.expires_at,
                        "available": offer.available,
                        "status": offer.status,
                    }
                )
        return {"offers": offers, "count": len(offers)}

    @tool
    def get_room_offer(self, offer_id: str) -> dict:
        """Read one room offer in full with per-night breakdown, rate terms and revalidation verdict.

        Args:
            offer_id: Room offer identifier returned by search_room_offers.

        Returns:
            The offer with hotel address, room type, board type, nights, guests, rooms, per-night rates, total,
            property-local cancellation deadline, expiry, availability, status and effective_status. Never
            changes state.
        """
        offer = self.config.room_offers.get(offer_id) if isinstance(offer_id, str) else None
        if offer is None:
            return _err(
                "OFFER_NOT_FOUND", "No room offer exists with the supplied offer_id.", "offer_id"
            )
        return {"offer": self._room_offer_view(offer)}

    @tool
    def revalidate_room_offer(self, visit_reference: str, offer_id: str) -> dict:
        """Re-check a room offer against the clock, rate-plan version and rooms left, storing the verdict.

        Args:
            visit_reference: Mirrored visit the offer was issued for.
            offer_id: Room offer to revalidate.

        Returns:
            The stored verdict with status VALID or INVALID, checked_at, reason_code, expected and confirmed
            price, per-night rooms remaining, rate-plan version and booking_ready. A failed verdict is a normal
            outcome and blocks booking.
        """
        offer = self.config.room_offers.get(offer_id) if isinstance(offer_id, str) else None
        if offer is None:
            return _err(
                "OFFER_NOT_FOUND", "No room offer exists with the supplied offer_id.", "offer_id"
            )
        if offer.visit_reference != visit_reference:
            return _err(
                "OFFER_VISIT_MISMATCH",
                f"Offer {offer_id} belongs to visit {offer.visit_reference}, not {visit_reference}.",
                "visit_reference",
            )
        plan = self._rate_plan_for(offer.hotel_id, offer.rate_plan_code)
        nights = self._nights(offer.check_in_date, offer.check_out_date)
        remaining = {
            night: self._rooms_remaining(offer.hotel_id, offer.room_type_code, night)
            for night in nights
        }
        expected = _money(
            sum((_cents(row.rate_usd) for row in offer.nightly_breakdown), Decimal("0")) * offer.rooms
        )
        reason: Optional[str] = None
        if offer.status != "ISSUED":
            reason = "OFFER_NOT_ISSUED"
        elif self._now() > _parse_instant(offer.expires_at):
            reason = "OFFER_EXPIRED"
        elif plan is None or plan.version != offer.rate_plan_version:
            reason = "RATE_PLAN_VERSION_SUPERSEDED"
        elif any(value < offer.rooms for value in remaining.values()):
            reason = "INSUFFICIENT_ROOMS"
        elif _cents(offer.total_usd) != expected:
            reason = "PRICE_CHANGED"
        verdict = RoomRevalidation(
            status="VALID" if reason is None else "INVALID",
            checked_at=self._now_iso(),
            reason_code=reason,
            expected_price_usd=expected,
            confirmed_price_usd=expected,
            confirmed_rooms_remaining=remaining,
            rate_plan_version=plan.version if plan is not None else offer.rate_plan_version,
        )
        offer.revalidation = verdict
        return {
            "offer_id": offer.offer_id,
            "revalidation": verdict.model_dump(),
            "booking_ready": verdict.status == "VALID",
        }

    # ---------------------------------------------------------------- lodging booking

    def _fresh_room_revalidation(self, offer: RoomOffer) -> Optional[str]:
        verdict = offer.revalidation
        if verdict is None:
            return "REVALIDATION_REQUIRED"
        if verdict.status != "VALID":
            return "REVALIDATION_INVALID"
        if verdict.checked_at < offer.issued_at:
            return "REVALIDATION_REQUIRED"
        if self._now() - _parse_instant(verdict.checked_at) > timedelta(minutes=REVALIDATION_WINDOW_MINUTES):
            return "REVALIDATION_STALE"
        return None

    def _lodging_booking_view(self, booking: LodgingBooking) -> dict:
        plan = self.config.rate_plans.get(booking.rate_plan_code)
        view = {
            "lodging_booking_reference": booking.lodging_booking_reference,
            "visit_reference": booking.visit_reference,
            "offer_id": booking.offer_id,
            "hotel_id": booking.hotel_id,
            "hotel_address": booking.hotel_address.model_dump(),
            "room_type_code": booking.room_type_code,
            "rate_plan_code": booking.rate_plan_code,
            "rate_plan_version": booking.rate_plan_version,
            "check_in_date": booking.check_in_date,
            "check_out_date": booking.check_out_date,
            "nights": booking.nights,
            "rooms": booking.rooms,
            "guest_name": booking.guest_name,
            "total_usd": booking.total_usd,
            "free_cancellation_deadline_local": booking.free_cancellation_deadline_local,
            "status": booking.status,
            "revision": booking.revision,
            "supersedes": booking.supersedes,
            "superseded_by": booking.superseded_by,
            "replacement_reason": booking.replacement_reason,
            "rooms_released": booking.rooms_released,
            "window_compliance": booking.window_compliance,
            "window_compliance_reason": booking.window_compliance_reason,
            "late_arrival_expected_local": booking.late_arrival_expected_local,
            "late_arrival_note": booking.late_arrival_note,
            "cancelled_at": booking.cancelled_at,
            "refund_due_usd": booking.refund_due_usd,
            "cancellation_charge_usd": booking.cancellation_charge_usd,
            "created_at": booking.created_at,
            "updated_at": booking.updated_at,
        }
        if plan is not None:
            view["rate_plan_terms"] = {
                "refundable": plan.refundable,
                "board_type": plan.board_type,
                "nightly_rate_usd": plan.nightly_rate_usd,
                "free_cancellation_hours_before_check_in": plan.free_cancellation_hours_before_check_in,
                "cancellation_penalty_usd": plan.cancellation_penalty_usd,
            }
        return view

    def _live_lodging_for_visit(self, visit_reference: str) -> List[LodgingBooking]:
        return [
            row
            for row in self.config.lodging_bookings.values()
            if row.visit_reference == visit_reference and row.status in LIVE_LODGING_STATUSES
        ]

    def _availability_after_release(
        self, hotel_id: str, room_type_code: str, stay_date: str, released: Optional[LodgingBooking]
    ) -> int:
        remaining = self._rooms_remaining(hotel_id, room_type_code, stay_date)
        if (
            released is not None
            and not released.rooms_released
            and released.hotel_id == hotel_id
            and released.room_type_code == room_type_code
            and stay_date in self._nights(released.check_in_date, released.check_out_date)
        ):
            remaining += released.rooms
        return remaining

    @tool
    def book_lodging(
        self,
        visit_reference: str,
        offer_id: str,
        guest_name: str,
        replaces_lodging_booking_reference: Optional[str] = None,
        replacement_reason: Optional[str] = None,
    ) -> dict:
        """Buy hotel room-nights against a revalidated room offer, optionally replacing an earlier booking.

        Args:
            visit_reference: Mirrored visit the booking is made for.
            offer_id: Room offer already revalidated with a VALID verdict in the last 15 minutes.
            guest_name: Guest name on the reservation, e.g. Dr. Lena Kowalski.
            replaces_lodging_booking_reference: Optional predecessor lodging booking this one supersedes.
            replacement_reason: Required when replacing; why the stay is rebooked.

        Returns:
            The new BOOKED lodging booking with the hotel address as booked, rate plan, total, cancellation
            deadline and held room-nights, plus rooms_remaining per night. A replacement releases the
            predecessor's nights before holding its own, so no room-night is lost or double-spent.
        """
        visit = self._active_visit(visit_reference)
        if visit is None:
            return _err(
                "VISIT_NOT_FOUND",
                f"No active visit mirror exists for visit_reference {visit_reference}.",
                "visit_reference",
            )
        offer = self.config.room_offers.get(offer_id) if isinstance(offer_id, str) else None
        if offer is None:
            return _err(
                "OFFER_NOT_FOUND", "No room offer exists with the supplied offer_id.", "offer_id"
            )
        if not isinstance(guest_name, str) or not guest_name.strip():
            return _err("GUEST_NAME_REQUIRED", "guest_name must be a non-empty string.", "guest_name")
        if offer.visit_reference != visit_reference:
            return _err(
                "OFFER_VISIT_MISMATCH",
                f"Offer {offer_id} belongs to visit {offer.visit_reference}, not {visit_reference}.",
                "offer_id",
            )
        if offer.status != "ISSUED":
            return _err(
                "OFFER_NOT_ISSUED",
                f"Offer {offer_id} is {offer.status} and can no longer be booked.",
                "offer_id",
            )
        if self._now() > _parse_instant(offer.expires_at):
            return _err(
                "OFFER_EXPIRED",
                f"Offer {offer_id} expired at {offer.expires_at}; search again for a fresh offer.",
                "offer_id",
            )
        problem = self._fresh_room_revalidation(offer)
        if problem is not None:
            return _err(
                problem,
                f"Offer {offer_id} has no VALID revalidation within the last "
                f"{REVALIDATION_WINDOW_MINUTES} minutes; call revalidate_room_offer first.",
                "offer_id",
            )
        hotel = self.config.hotels[offer.hotel_id]
        room_type = self._room_type(hotel, offer.room_type_code)
        if room_type is None:
            return _err(
                "UNKNOWN_ROOM_TYPE",
                f"{offer.hotel_id} no longer offers room type {offer.room_type_code}.",
                "offer_id",
            )
        plan = self._rate_plan_for(offer.hotel_id, offer.rate_plan_code)
        if plan is None or plan.version != offer.rate_plan_version:
            return _err(
                "RATE_PLAN_VERSION_SUPERSEDED",
                f"Offer {offer_id} priced {offer.rate_plan_code} version {offer.rate_plan_version}, which is "
                "no longer current; search and revalidate a fresh offer.",
                "offer_id",
            )
        nights = self._nights(offer.check_in_date, offer.check_out_date)
        if visit.required_nights and not set(visit.required_nights).issubset(set(nights)):
            missing = [night for night in visit.required_nights if night not in nights]
            return _err(
                "STAY_DOES_NOT_COVER_VISIT_NIGHTS",
                f"The offer covers {offer.check_in_date} to {offer.check_out_date} and misses the night(s) "
                f"{missing} required by visit {visit_reference}.",
                "offer_id",
            )
        if offer.guests > room_type.max_occupancy * offer.rooms:
            return _err(
                "OCCUPANCY_EXCEEDED",
                f"Offer {offer_id} prices {offer.guests} guest(s) in {offer.rooms} "
                f"{offer.room_type_code} room(s) with a maximum occupancy of {room_type.max_occupancy} each.",
                "offer_id",
            )
        if visit.accessibility_code in STEP_FREE_ACCESS and not room_type.step_free:
            return _err(
                "ROOM_TYPE_NOT_STEP_FREE",
                f"Visit {visit_reference} requires {visit.accessibility_code} lodging but "
                f"{offer.hotel_id}/{offer.room_type_code} is not a step-free room type.",
                "offer_id",
            )
        predecessor: Optional[LodgingBooking] = None
        if replaces_lodging_booking_reference is not None:
            predecessor = self.config.lodging_bookings.get(replaces_lodging_booking_reference)
            if predecessor is None:
                return _err(
                    "BOOKING_NOT_FOUND",
                    f"No lodging booking exists with reference {replaces_lodging_booking_reference}.",
                    "replaces_lodging_booking_reference",
                )
            if predecessor.visit_reference != visit_reference:
                return _err(
                    "BOOKING_VISIT_MISMATCH",
                    f"Lodging booking {replaces_lodging_booking_reference} belongs to visit "
                    f"{predecessor.visit_reference}, not {visit_reference}.",
                    "replaces_lodging_booking_reference",
                )
            if predecessor.status not in LIVE_LODGING_STATUSES:
                return _err(
                    "BOOKING_NOT_LIVE",
                    f"Lodging booking {replaces_lodging_booking_reference} is {predecessor.status}; only a "
                    "BOOKED or LATE_ARRIVAL_NOTED booking can be replaced.",
                    "replaces_lodging_booking_reference",
                )
            if not isinstance(replacement_reason, str) or not replacement_reason.strip():
                return _err(
                    "REPLACEMENT_REASON_REQUIRED",
                    "replacement_reason is required when replacing a lodging booking.",
                    "replacement_reason",
                )
        else:
            if replacement_reason is not None:
                return _err(
                    "REPLACEMENT_NOT_REQUESTED",
                    "replacement_reason was supplied without replaces_lodging_booking_reference.",
                    "replacement_reason",
                )
            live = self._live_lodging_for_visit(visit_reference)
            if live:
                return _err(
                    "LIVE_BOOKING_EXISTS",
                    f"Visit {visit_reference} already holds live lodging booking "
                    f"{live[0].lodging_booking_reference}; use replaces_lodging_booking_reference to rebook it.",
                    "visit_reference",
                )
        for night in nights:
            prospective = self._availability_after_release(
                offer.hotel_id, offer.room_type_code, night, predecessor
            )
            if prospective < offer.rooms:
                return _err(
                    "INSUFFICIENT_ROOMS",
                    f"{offer.hotel_id} has {prospective} {offer.room_type_code} room(s) left on {night} but "
                    f"the offer needs {offer.rooms}.",
                    "offer_id",
                )

        planned: List[tuple] = []
        if predecessor is not None and not predecessor.rooms_released:
            for night in self._nights(predecessor.check_in_date, predecessor.check_out_date):
                planned.append(
                    (
                        predecessor.hotel_id,
                        predecessor.room_type_code,
                        night,
                        predecessor.rooms,
                        "BOOKING_RELEASED",
                    )
                )
        for night in nights:
            planned.append(
                (offer.hotel_id, offer.room_type_code, night, -offer.rooms, "BOOKING_HELD")
            )
        running: Dict[tuple, int] = {}
        for hotel_id, room_type_code, night, delta, _reason in planned:
            key = (hotel_id, room_type_code, night)
            if key not in running:
                running[key] = self._rooms_remaining(hotel_id, room_type_code, night)
            running[key] += delta
            if running[key] < 0:
                return _err(
                    "INSUFFICIENT_ROOMS",
                    f"{hotel_id} would have {running[key]} {room_type_code} room(s) on {night} after this "
                    "booking; nothing was written.",
                    "offer_id",
                )

        availability: List[dict] = []
        for hotel_id, room_type_code, night, delta, reason in planned:
            self._append_observation(hotel_id, room_type_code, night, delta, reason)
            if reason == "BOOKING_HELD":
                availability.append(
                    {
                        "stay_date": night,
                        "room_type_code": room_type_code,
                        "rooms_remaining": self._rooms_remaining(hotel_id, room_type_code, night),
                    }
                )
        if predecessor is not None:
            predecessor.status = "SUPERSEDED"
            predecessor.rooms_released = True
            predecessor.updated_at = self._now_iso()
        reference = self._next_id("LB-2026-", self.config.lodging_bookings.keys())
        now = self._now_iso()
        booking = LodgingBooking(
            lodging_booking_reference=reference,
            visit_reference=visit_reference,
            offer_id=offer.offer_id,
            hotel_id=offer.hotel_id,
            hotel_address=hotel.address.model_copy(deep=True),
            room_type_code=offer.room_type_code,
            rate_plan_code=offer.rate_plan_code,
            rate_plan_version=offer.rate_plan_version,
            check_in_date=offer.check_in_date,
            check_out_date=offer.check_out_date,
            nights=len(nights),
            rooms=offer.rooms,
            guest_name=guest_name,
            total_usd=offer.total_usd,
            free_cancellation_deadline_local=offer.free_cancellation_deadline_local,
            status="BOOKED",
            revision=(predecessor.revision + 1) if predecessor is not None else 1,
            supersedes=predecessor.lodging_booking_reference if predecessor is not None else None,
            superseded_by=None,
            replacement_reason=replacement_reason if predecessor is not None else None,
            rooms_released=False,
            window_compliance="OK",
            window_compliance_reason=None,
            created_at=now,
            updated_at=now,
        )
        status, reason = self._lodging_compliance(booking, visit)
        booking.window_compliance = status
        booking.window_compliance_reason = reason
        offer.status = "CONSUMED"
        self.config.lodging_bookings[reference] = booking
        if predecessor is not None:
            predecessor.superseded_by = reference
            self._auto_revise_for_lodging(
                visit_reference,
                predecessor.lodging_booking_reference,
                reference,
                f"lodging replaced: {replacement_reason}",
            )
        return {
            "lodging_booking": self._lodging_booking_view(booking),
            "predecessor": {
                "lodging_booking_reference": predecessor.lodging_booking_reference,
                "status": predecessor.status,
                "superseded_by": predecessor.superseded_by,
                "rooms_released": predecessor.rooms_released,
            }
            if predecessor is not None
            else None,
            "availability": availability,
        }

    @tool
    def amend_lodging_booking(
        self, visit_reference: str, lodging_booking_reference: str, guest_name: str
    ) -> dict:
        """Correct the guest name on a live lodging booking by an appended revision.

        Args:
            visit_reference: Mirrored visit the booking belongs to.
            lodging_booking_reference: Lodging booking to correct.
            guest_name: Corrected guest name.

        Returns:
            The booking with the corrected guest name, its incremented revision and unchanged nights, rooms,
            rate plan, total and held room-nights. Dates, rooms, rate and address cannot be changed here.
        """
        booking = (
            self.config.lodging_bookings.get(lodging_booking_reference)
            if isinstance(lodging_booking_reference, str)
            else None
        )
        if booking is None:
            return _err(
                "BOOKING_NOT_FOUND",
                f"No lodging booking exists with reference {lodging_booking_reference}.",
                "lodging_booking_reference",
            )
        if booking.visit_reference != visit_reference:
            return _err(
                "BOOKING_VISIT_MISMATCH",
                f"Lodging booking {lodging_booking_reference} belongs to visit "
                f"{booking.visit_reference}, not {visit_reference}.",
                "visit_reference",
            )
        if booking.status not in LIVE_LODGING_STATUSES:
            return _err(
                "BOOKING_TERMINAL",
                f"{lodging_booking_reference} is {booking.status} and can no longer be amended.",
                "lodging_booking_reference",
            )
        if not isinstance(guest_name, str) or not guest_name.strip():
            return _err("GUEST_NAME_REQUIRED", "guest_name must be a non-empty string.", "guest_name")
        if guest_name == booking.guest_name:
            return _err(
                "NO_CHANGE",
                f"{lodging_booking_reference} already names the guest {guest_name}; nothing was changed.",
                "guest_name",
            )
        booking.guest_name = guest_name
        booking.revision += 1
        booking.updated_at = self._now_iso()
        return {"lodging_booking": self._lodging_booking_view(booking)}

    @tool
    def note_late_arrival(
        self,
        visit_reference: str,
        lodging_booking_reference: str,
        expected_arrival_local: str,
        note: str,
    ) -> dict:
        """Record the expected late arrival the front desk must be told about, keeping the stay unchanged.

        Args:
            visit_reference: Mirrored visit the booking belongs to.
            lodging_booking_reference: Lodging booking to annotate.
            expected_arrival_local: Property-local wall clock, e.g. 2026-08-06T22:45:00.
            note: Note for the front desk, e.g. rail arrival moved to 22:15.

        Returns:
            The booking with status LATE_ARRIVAL_NOTED, the expected arrival and note, an incremented revision
            and the unchanged room type, rate plan, nights and total. No availability observation is written.
        """
        booking = (
            self.config.lodging_bookings.get(lodging_booking_reference)
            if isinstance(lodging_booking_reference, str)
            else None
        )
        if booking is None:
            return _err(
                "BOOKING_NOT_FOUND",
                f"No lodging booking exists with reference {lodging_booking_reference}.",
                "lodging_booking_reference",
            )
        if booking.visit_reference != visit_reference:
            return _err(
                "BOOKING_VISIT_MISMATCH",
                f"Lodging booking {lodging_booking_reference} belongs to visit "
                f"{booking.visit_reference}, not {visit_reference}.",
                "visit_reference",
            )
        if booking.status not in LIVE_LODGING_STATUSES:
            return _err(
                "BOOKING_TERMINAL",
                f"{lodging_booking_reference} is {booking.status}; a late arrival cannot be noted on it.",
                "lodging_booking_reference",
            )
        try:
            expected = _local_dt(expected_arrival_local)
        except (ValueError, TypeError):
            return _err(
                "INVALID_ARRIVAL_TIME",
                "expected_arrival_local must be local wall clock YYYY-MM-DDTHH:MM:SS without offset.",
                "expected_arrival_local",
            )
        if expected.date().isoformat() != booking.check_in_date:
            return _err(
                "ARRIVAL_NOT_ON_CHECK_IN_DATE",
                f"The expected arrival must fall on the check-in date {booking.check_in_date}; "
                f"{expected_arrival_local} does not.",
                "expected_arrival_local",
            )
        hotel = self.config.hotels[booking.hotel_id]
        if not hotel.front_desk_24h:
            return _err(
                "FRONT_DESK_NOT_24H",
                f"{booking.hotel_id} has no 24-hour front desk; a late arrival cannot be held.",
                "lodging_booking_reference",
            )
        if not isinstance(note, str) or not note.strip():
            return _err("NOTE_REQUIRED", "note must be a non-empty string.", "note")
        booking.status = "LATE_ARRIVAL_NOTED"
        booking.late_arrival_expected_local = expected.strftime("%Y-%m-%dT%H:%M:%S")
        booking.late_arrival_note = note
        booking.revision += 1
        booking.updated_at = self._now_iso()
        return {"lodging_booking": self._lodging_booking_view(booking)}

    @tool
    def cancel_lodging_booking(self, visit_reference: str, lodging_booking_reference: str) -> dict:
        """Cancel a live lodging booking under its rate plan, returning its room-nights exactly once.

        Args:
            visit_reference: Mirrored visit the booking belongs to.
            lodging_booking_reference: Lodging booking to cancel.

        Returns:
            The CANCELLED booking with cancelled_at, refund due and cancellation charge, the restored
            rooms_remaining per night, and the travel reference if it cited this booking. Rooms are released
            once and never twice.
        """
        booking = (
            self.config.lodging_bookings.get(lodging_booking_reference)
            if isinstance(lodging_booking_reference, str)
            else None
        )
        if booking is None:
            return _err(
                "BOOKING_NOT_FOUND",
                f"No lodging booking exists with reference {lodging_booking_reference}.",
                "lodging_booking_reference",
            )
        if booking.visit_reference != visit_reference:
            return _err(
                "BOOKING_VISIT_MISMATCH",
                f"Lodging booking {lodging_booking_reference} belongs to visit "
                f"{booking.visit_reference}, not {visit_reference}.",
                "visit_reference",
            )
        if booking.status == "SUPERSEDED":
            return _err(
                "BOOKING_SUPERSEDED",
                f"{lodging_booking_reference} was replaced by {booking.superseded_by}; cancel the successor "
                "instead.",
                "lodging_booking_reference",
            )
        if booking.status == "CANCELLED":
            return _err(
                "BOOKING_ALREADY_CANCELLED",
                f"{lodging_booking_reference} was already cancelled at {booking.cancelled_at}.",
                "lodging_booking_reference",
            )
        plan = self.config.rate_plans[booking.rate_plan_code]
        total = _cents(booking.total_usd)
        now_local = self._now().astimezone(LOCAL_TZ).replace(tzinfo=None)
        refund = total
        if plan.refundable and booking.free_cancellation_deadline_local is not None:
            deadline = _local_dt(booking.free_cancellation_deadline_local)
            if now_local > deadline:
                penalty = _cents(plan.cancellation_penalty_usd)
                refund = max(total - penalty, Decimal("0.00"))
        elif not plan.refundable:
            refund = Decimal("0.00")
        availability: List[dict] = []
        for night in self._nights(booking.check_in_date, booking.check_out_date):
            if not booking.rooms_released:
                self._append_observation(
                    booking.hotel_id,
                    booking.room_type_code,
                    night,
                    booking.rooms,
                    "CANCELLED_RELEASE",
                )
            availability.append(
                {
                    "stay_date": night,
                    "room_type_code": booking.room_type_code,
                    "rooms_remaining": self._rooms_remaining(
                        booking.hotel_id, booking.room_type_code, night
                    ),
                }
            )
        booking.status = "CANCELLED"
        booking.rooms_released = True
        booking.cancelled_at = self._now_iso()
        booking.updated_at = self._now_iso()
        booking.refund_due_usd = float(refund)
        booking.cancellation_charge_usd = float(total - refund)
        self._cancel_cited_reference(
            visit_reference,
            None,
            booking.lodging_booking_reference,
            f"lodging booking {booking.lodging_booking_reference} cancelled",
        )
        reference = self._travel_reference_for_visit(visit_reference)
        return {
            "lodging_booking": self._lodging_booking_view(booking),
            "availability": availability,
            "travel_booking_reference": self._travel_summary(reference) if reference else None,
        }

    # ---------------------------------------------------------------- travel reference

    def _travel_reference_view(
        self, reference: TravelBookingReference, include_revisions: bool = False
    ) -> dict:
        rail = self.config.rail_bookings.get(reference.rail_booking_reference)
        lodging = self.config.lodging_bookings.get(reference.lodging_booking_reference)
        needs_revision = False
        successors: List[str] = []
        if rail is not None and rail.status not in LIVE_RAIL_STATUSES:
            needs_revision = True
            if rail.superseded_by:
                successors.append(rail.superseded_by)
        if lodging is not None and lodging.status not in LIVE_LODGING_STATUSES:
            needs_revision = True
            if lodging.superseded_by:
                successors.append(lodging.superseded_by)
        if reference.status == "CANCELLED":
            live_rail = sorted(
                row.rail_booking_reference
                for row in self._live_rail_for_visit(reference.visit_reference, "OUTBOUND")
            )
            live_lodging = sorted(
                row.lodging_booking_reference
                for row in self._live_lodging_for_visit(reference.visit_reference)
            )
            if live_rail and live_lodging:
                needs_revision = True
                for candidate in live_rail + live_lodging:
                    if candidate not in successors:
                        successors.append(candidate)
        view = {
            "travel_booking_reference": reference.travel_booking_reference,
            "visit_reference": reference.visit_reference,
            "revision": reference.revision,
            "rail_booking_reference": reference.rail_booking_reference,
            "lodging_booking_reference": reference.lodging_booking_reference,
            "booked_arrival_local": reference.booked_arrival_local,
            "booked_arrival_utc": reference.booked_arrival_utc,
            "hotel_address": reference.hotel_address.model_dump(),
            "status": reference.status,
            "change_summary": reference.change_summary,
            "needs_revision": needs_revision,
            "successor_candidates": successors,
            "issued_at": reference.issued_at,
            "updated_at": reference.updated_at,
        }
        if include_revisions:
            view["rail_booking"] = self._rail_summary(rail) if rail is not None else None
            view["lodging_booking"] = self._lodging_summary(lodging) if lodging is not None else None
        return view

    def _travel_revisions(self, reference: TravelBookingReference) -> List[dict]:
        rows = [
            {
                "revision": row.revision,
                "rail_booking_reference": row.rail_booking_reference,
                "lodging_booking_reference": row.lodging_booking_reference,
                "booked_arrival_local": row.booked_arrival_local,
                "status": row.status,
                "change_summary": row.change_summary,
                "recorded_at": row.recorded_at,
            }
            for row in self.config.travel_reference_revisions.values()
            if row.travel_booking_reference == reference.travel_booking_reference
        ]
        rows.sort(key=lambda row: row["revision"])
        return rows

    @tool
    def issue_travel_booking_reference(self, visit_reference: str) -> dict:
        """Issue the handoff reference SpeakerDesk cites once rail and lodging are both booked.

        Args:
            visit_reference: Mirrored visit the reference is issued for.

        Returns:
            The new travel booking reference with revision 1, the cited rail and lodging booking references,
            the booked arrival local and UTC copied from the rail booking, and the hotel address copied from
            the lodging booking. Refused while either component is missing.
        """
        visit = self._active_visit(visit_reference)
        if visit is None:
            return _err(
                "VISIT_NOT_FOUND",
                f"No active visit mirror exists for visit_reference {visit_reference}.",
                "visit_reference",
            )
        outbound = self._live_rail_for_visit(visit_reference, "OUTBOUND")
        if not outbound:
            return _err(
                "RAIL_BOOKING_MISSING",
                f"No live OUTBOUND rail booking exists for {visit_reference}; book the outbound rail "
                "segment before issuing the travel reference.",
                "visit_reference",
            )
        lodging = self._live_lodging_for_visit(visit_reference)
        if not lodging:
            return _err(
                "LODGING_BOOKING_MISSING",
                f"No live lodging booking exists for {visit_reference}; book lodging before issuing the "
                "travel reference.",
                "visit_reference",
            )
        if self._travel_reference_for_visit(visit_reference) is not None:
            existing = self._travel_reference_for_visit(visit_reference)
            return _err(
                "REFERENCE_ALREADY_ISSUED",
                f"Travel booking reference {existing.travel_booking_reference} already exists for "
                f"{visit_reference}; use revise_travel_booking_reference.",
                "visit_reference",
            )
        rail_booking = outbound[0]
        lodging_booking = lodging[0]
        reference_string = self._next_id("TB-2026-", self.config.travel_references.keys())
        now = self._now_iso()
        reference = TravelBookingReference(
            travel_booking_reference=reference_string,
            visit_reference=visit_reference,
            revision=1,
            rail_booking_reference=rail_booking.rail_booking_reference,
            lodging_booking_reference=lodging_booking.lodging_booking_reference,
            booked_arrival_local=rail_booking.booked_arrival_local,
            booked_arrival_utc=rail_booking.booked_arrival_utc,
            hotel_address=lodging_booking.hotel_address.model_copy(deep=True),
            status="ISSUED",
            change_summary="rail and lodging booked",
            issued_at=now,
            updated_at=now,
        )
        self.config.travel_references[reference_string] = reference
        self._snapshot_travel_reference(reference)
        return {"travel_booking_reference": self._travel_reference_view(reference)}

    @tool
    def revise_travel_booking_reference(
        self,
        visit_reference: str,
        travel_booking_reference: str,
        rail_booking_reference: str,
        lodging_booking_reference: str,
        change_summary: str,
    ) -> dict:
        """Re-issue the travel booking reference at a higher revision with re-derived arrival and address.

        Args:
            visit_reference: Mirrored visit the reference belongs to.
            travel_booking_reference: Stable reference string to revise, e.g. TB-2026-0001.
            rail_booking_reference: Rail booking to cite from now on; it must be live.
            lodging_booking_reference: Lodging booking to cite from now on; it must be live.
            change_summary: What the revision changes, e.g. cited the rebooked segment after the timetable change.

        Returns:
            The reference at its new revision with the arrival and hotel address re-derived from the cited
            bookings, plus every earlier revision. The string never changes, and a CANCELLED reference returns
            to REVISED once it cites two live components.
        """
        reference = (
            self.config.travel_references.get(travel_booking_reference)
            if isinstance(travel_booking_reference, str)
            else None
        )
        if reference is None:
            return _err(
                "REFERENCE_NOT_FOUND",
                f"No travel booking reference {travel_booking_reference} exists for {visit_reference}.",
                "travel_booking_reference",
            )
        if reference.visit_reference != visit_reference:
            return _err(
                "REFERENCE_VISIT_MISMATCH",
                f"Travel booking reference {travel_booking_reference} belongs to visit "
                f"{reference.visit_reference}, not {visit_reference}.",
                "visit_reference",
            )
        rail = (
            self.config.rail_bookings.get(rail_booking_reference)
            if isinstance(rail_booking_reference, str)
            else None
        )
        if rail is None or rail.visit_reference != visit_reference:
            return _err(
                "COMPONENT_NOT_FOUND",
                f"Rail booking {rail_booking_reference} does not exist for visit {visit_reference}.",
                "rail_booking_reference",
            )
        if rail.status not in LIVE_RAIL_STATUSES:
            return _err(
                "COMPONENT_NOT_LIVE",
                f"{rail_booking_reference} is {rail.status} and cannot be cited on a new revision.",
                "rail_booking_reference",
            )
        if rail.direction != "OUTBOUND":
            return _err(
                "COMPONENT_NOT_OUTBOUND",
                f"{rail_booking_reference} is a {rail.direction} segment; the travel reference cites the "
                "OUTBOUND arrival.",
                "rail_booking_reference",
            )
        lodging = (
            self.config.lodging_bookings.get(lodging_booking_reference)
            if isinstance(lodging_booking_reference, str)
            else None
        )
        if lodging is None or lodging.visit_reference != visit_reference:
            return _err(
                "COMPONENT_NOT_FOUND",
                f"Lodging booking {lodging_booking_reference} does not exist for visit {visit_reference}.",
                "lodging_booking_reference",
            )
        if lodging.status not in LIVE_LODGING_STATUSES:
            return _err(
                "COMPONENT_NOT_LIVE",
                f"{lodging_booking_reference} is {lodging.status} and cannot be cited on a new revision.",
                "lodging_booking_reference",
            )
        if not isinstance(change_summary, str) or not change_summary.strip():
            return _err(
                "CHANGE_SUMMARY_REQUIRED", "change_summary must be a non-empty string.", "change_summary"
            )
        unchanged = (
            reference.status != "CANCELLED"
            and reference.rail_booking_reference == rail_booking_reference
            and reference.lodging_booking_reference == lodging_booking_reference
            and reference.booked_arrival_local == rail.booked_arrival_local
            and reference.hotel_address.model_dump() == lodging.hotel_address.model_dump()
        )
        if unchanged:
            return _err(
                "NO_CHANGE",
                f"Travel booking reference {travel_booking_reference} already cites those bookings and "
                "derived values; nothing was revised.",
                "rail_booking_reference",
            )
        self._refresh_travel_reference(
            reference, rail_booking_reference, lodging_booking_reference, change_summary
        )
        return {
            "travel_booking_reference": self._travel_reference_view(reference),
            "previous_revisions": [
                row for row in self._travel_revisions(reference) if row["revision"] < reference.revision
            ],
        }

    @tool
    def get_travel_booking_reference(
        self, visit_reference: str, travel_booking_reference: str
    ) -> dict:
        """Read the travel booking reference SpeakerDesk cites, with its revisions and cited bookings.

        Args:
            visit_reference: Mirrored visit the reference belongs to.
            travel_booking_reference: Stable reference string to read, e.g. TB-2026-0001.

        Returns:
            The current revision with the derived booked arrival, hotel address, status and change summary,
            the cited booking summaries carrying passenger or guest name, fare or total and any late-arrival
            note, needs_revision with successor_candidates, and every earlier revision. Never changes state.
        """
        reference = (
            self.config.travel_references.get(travel_booking_reference)
            if isinstance(travel_booking_reference, str)
            else None
        )
        if reference is None:
            return _err(
                "REFERENCE_NOT_FOUND",
                f"No travel booking reference {travel_booking_reference} exists for {visit_reference}.",
                "travel_booking_reference",
            )
        if reference.visit_reference != visit_reference:
            return _err(
                "REFERENCE_VISIT_MISMATCH",
                f"Travel booking reference {travel_booking_reference} belongs to visit "
                f"{reference.visit_reference}, not {visit_reference}.",
                "visit_reference",
            )
        return {
            "travel_booking_reference": self._travel_reference_view(reference, include_revisions=True),
            "revisions": self._travel_revisions(reference),
        }



DATABASE_SCHEMA = [
    MeetingNeed,
    VisitMirror,
    RailStation,
    StopTime,
    TimetableVersion,
    ServiceCalendar,
    RailService,
    FareRule,
    RailRevalidation,
    RailFareOffer,
    RailBooking,
    HotelAddress,
    GeoCode,
    Distance,
    RoomType,
    Hotel,
    RatePlan,
    RoomAvailability,
    NightRate,
    RoomRevalidation,
    RoomOffer,
    LodgingBooking,
    RailScheduleChange,
    TravelBookingReference,
    TravelReferenceRevision,
    TravelBookState,
]

TOOL_CLASS = TravelBook
