"""AirOffers - air consolidator environment for the TravelClub ecosystem.

Owns airport/carrier reference data, the fare-rule catalogue, dated flight
schedule fixtures, per-cabin availability observations, time-limited CAD-priced
flight offers and the revalidation audit trail consumed by the club's booking
desk.  No currency conversion and no reservation/ticketing happen here.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# constants
# ---------------------------------------------------------------------------

OPENING_TIME = "2026-07-20T14:00:00+00:00"
OFFER_VALIDITY_MINUTES = 30
MAX_AMOUNT = Decimal("1000000000")
CABINS = ("ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST")
CURRENCY_NAME = {"CAD": "Canadian Dollar"}
AIRCRAFT_NAMES = {
    "CR9": "Bombardier CRJ-900",
    "E75": "Embraer 175",
    "DH4": "De Havilland Dash 8-400",
    "320": "Airbus A320",
    "321": "Airbus A321",
    "738": "Boeing 737-800",
    "E90": "Embraer 190",
}
WEEKDAY_NAMES = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]

AUTHORING_POLICY = {
    "seed": [
        "/airports",
        "/carriers",
        "/flights",
        "/fare_rules",
        "/availability",
        "/offers",
        "/revalidations",
    ],
    "advance": [],
    "protected": [
        "/offers/*/offer_id",
        "/offers/*/issued_at",
        "/offers/*/itineraries",
        "/offers/*/price",
        "/offers/*/fare_rule_version",
        "/revalidations/*/check_id",
        "/current_time",
    ],
    "collections": {
        "/airports": {"key": "airport_code"},
        "/carriers": {"key": "carrier_code"},
        "/flights": {"key": "flight_id"},
        "/offers": {"key": "offer_id"},
        "/revalidations": {"key": "check_id"},
    },
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _money(value: Decimal) -> str:
    return str(_q2(value))


def _parse_decimal(text: str, maximum: Decimal = MAX_AMOUNT) -> Optional[Decimal]:
    if not isinstance(text, str):
        return None
    try:
        dec = Decimal(text.strip())
    except (InvalidOperation, ValueError, ArithmeticError):
        return None
    if not dec.is_finite():
        return None
    if abs(dec) > maximum:
        return None
    return dec


def _parse_date(text: str) -> Optional[date]:
    if not isinstance(text, str):
        return None
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None
    if parsed.isoformat() != text:
        return None
    return parsed


def _parse_instant(text: str) -> Optional[datetime]:
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso_z(instant: datetime) -> str:
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_of_local(local_text: str, tz_name: str) -> str:
    naive = datetime.fromisoformat(local_text)
    aware = naive.replace(tzinfo=ZoneInfo(tz_name))
    return _iso_z(aware.astimezone(timezone.utc))


def _availability_status(places: int) -> str:
    if places <= 0:
        return "SOLD_OUT"
    if places <= 3:
        return "LIMITED"
    return "AVAILABLE"


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


# ---------------------------------------------------------------------------
# reference models
# ---------------------------------------------------------------------------

class Airport(BaseModel):
    airport_code: str = Field(description="IATA three-letter airport code.")
    name: str = Field(description="Airport display name.")
    city: str = Field(description="City served.")
    country_code: str = Field(description="ISO 3166-1 alpha-2 country code.")
    timezone: str = Field(description="IANA time zone for local schedule times.")


class Carrier(BaseModel):
    carrier_code: str = Field(description="IATA two-character carrier code.")
    name: str = Field(description="Carrier display name.")
    operating: bool = Field(description="True for a regional operating carrier.")


class FlightFare(BaseModel):
    cabin: str = Field(description="Cabin code.")
    fare_basis: str = Field(description="Fare basis code.")
    fare_rule_code: str = Field(description="Fare rule code quoted for this cabin.")
    booking_class: str = Field(description="Booking class letter.")
    adult_total_cad: str = Field(description="Adult total in CAD, decimal string.")
    adult_fees: List["PriceFee"] = Field(default_factory=list, description="Fee breakdown in CAD.")


class Flight(BaseModel):
    flight_id: str = Field(description="Dated leg key.")
    carrier_code: str = Field(description="Marketing carrier code.")
    flight_number: str = Field(description="Marketing flight number.")
    origin_airport_code: str = Field(description="Departure IATA code.")
    destination_airport_code: str = Field(description="Arrival IATA code.")
    service_date: str = Field(description="Local service date YYYY-MM-DD.")
    departure_local: str = Field(description="Local departure wall clock, no offset.")
    arrival_local: str = Field(description="Local arrival wall clock, no offset.")
    duration: str = Field(description="ISO 8601 leg duration.")
    aircraft_code: str = Field(description="IATA aircraft equipment code.")
    operating_carrier_code: str = Field(description="Operating carrier code.")
    stops: int = Field(default=0, description="Intermediate stops in the leg.")
    valid_from: str = Field(description="First schedule validity date.")
    valid_to: str = Field(description="Last schedule validity date.")
    days_of_operation: List[str] = Field(default_factory=list, description="Weekday names operated.")
    fares: List[FlightFare] = Field(default_factory=list, description="Cabin fare table.")


class CheckedBags(BaseModel):
    quantity: int = Field(default=0, description="Included checked bag count.")
    weight: float = Field(default=0.0, description="Weight allowance per bag.")
    weight_unit: str = Field(default="KG", description="Weight unit; KG only.")


class FareRule(BaseModel):
    fare_rule_code: str = Field(description="Rule code.")
    version: int = Field(description="Immutable version number.")
    label: str = Field(description="Human-readable rule name.")
    refundable: bool = Field(description="Whether the fare is refundable.")
    changeable: bool = Field(description="Whether the fare is changeable.")
    refund_penalty_amount: Optional[str] = Field(default=None, description="Refund penalty CAD.")
    change_penalty_amount: Optional[str] = Field(default=None, description="Change penalty CAD.")
    free_cancellation_hours_before_departure: Optional[int] = Field(default=None, description="Free cancel window hours.")
    penalty_applies_inside_hours: Optional[int] = Field(default=None, description="Penalty window hours.")
    checked_bags: CheckedBags = Field(default_factory=CheckedBags, description="Included checked baggage.")
    advance_purchase_days: int = Field(default=0, description="Minimum days before departure.")
    status: str = Field(default="ACTIVE", description="ACTIVE or SUPERSEDED.")
    superseded_by_version: Optional[int] = Field(default=None, description="Replacing version, if superseded.")
    published_at: str = Field(description="Publication instant.")


class AvailabilityRow(BaseModel):
    flight_id: str = Field(description="Flight fixture key.")
    service_date: str = Field(description="Local service date YYYY-MM-DD.")
    cabin: str = Field(description="Cabin covered by the observation.")
    places_remaining: int = Field(default=0, description="Seats still sellable.")
    availability_status: str = Field(default="SOLD_OUT", description="Derived availability status.")
    as_of: str = Field(description="UTC instant of the observation.")
    reason: str = Field(default="seed inventory", description="Observation source note.")


class PriceFee(BaseModel):
    amount: str = Field(description="Fee amount decimal string.")
    type: str = Field(description="Fee type, e.g. SUPPLIER or TICKETING.")


class OfferPrice(BaseModel):
    currency: str = Field(default="CAD", description="ISO 4217 currency; CAD only.")
    base: str = Field(description="Base amount decimal string.")
    fees: List[PriceFee] = Field(default_factory=list, description="Fee breakdown.")
    total: str = Field(description="Total decimal string.")
    grand_total: str = Field(description="Grand total for the whole party.")


class TravellerPrice(BaseModel):
    currency: str = Field(default="CAD", description="ISO 4217 currency.")
    total: str = Field(description="Per-traveller total.")
    base: str = Field(description="Per-traveller base.")


class FareDetail(BaseModel):
    segment_id: str = Field(description="Segment the fare detail applies to.")
    cabin: str = Field(description="Cabin code.")
    fare_basis: str = Field(description="Fare basis code.")
    booking_class: str = Field(description="Booking class letter.")
    included_checked_bags: CheckedBags = Field(default_factory=CheckedBags, description="Included bags.")


class Traveller(BaseModel):
    traveller_id: str = Field(description="Traveller row id.")
    traveller_type: str = Field(description="ADULT, CHILD or INFANT.")
    price: TravellerPrice = Field(description="Per-traveller price.")
    fare_details: List[FareDetail] = Field(default_factory=list, description="Per-segment fare details.")


class SegmentEnd(BaseModel):
    iataCode: str = Field(description="Airport IATA code.")
    at: str = Field(description="Local wall clock datetime without offset.")
    timezone: str = Field(description="IANA zone of the airport.")
    utc_at: str = Field(description="Derived UTC instant, Z form.")


class Segment(BaseModel):
    segment_id: str = Field(description="Segment id within the itinerary.")
    carrier_code: str = Field(description="Marketing carrier code.")
    flight_number: str = Field(description="Marketing flight number.")
    operating_carrier_code: str = Field(description="Operating carrier code.")
    aircraft_code: str = Field(description="Aircraft equipment code.")
    number_of_stops: int = Field(default=0, description="Stops in the segment.")
    duration: str = Field(description="ISO 8601 segment duration.")
    origin: SegmentEnd = Field(description="Departure endpoint.")
    destination: SegmentEnd = Field(description="Arrival endpoint.")
    flight_id: str = Field(description="Source dated leg key.")


class Itinerary(BaseModel):
    duration: str = Field(description="ISO 8601 itinerary duration.")
    segments: List[Segment] = Field(default_factory=list, description="Segments in order.")


class Party(BaseModel):
    adults: int = Field(default=1, description="Adult count.")
    children: int = Field(default=0, description="Child count.")
    infants: int = Field(default=0, description="Infant count.")


class PartyUnitTotals(BaseModel):
    ADULT: str = Field(description="Adult unit total.")
    CHILD: str = Field(description="Child unit total.")
    INFANT: str = Field(description="Infant unit total.")


class FareOffer(BaseModel):
    offer_id: str = Field(description="Opaque stable offer identifier.")
    issued_at: str = Field(description="UTC issuance instant.")
    expires_at: str = Field(description="UTC expiry instant, 30 minutes after issuance.")
    stored_status: str = Field(default="ACTIVE", description="Stored ACTIVE or WITHDRAWN.")
    origin_airport_code: str = Field(description="Searched origin IATA code.")
    destination_airport_code: str = Field(description="Searched destination IATA code.")
    departure_date: str = Field(description="Outbound date YYYY-MM-DD.")
    return_date: Optional[str] = Field(default=None, description="Return date or null.")
    cabin: str = Field(description="Quoted cabin.")
    party: Party = Field(description="Priced party composition.")
    itineraries: List[Itinerary] = Field(default_factory=list, description="Outbound first.")
    fare_basis: str = Field(description="Fare basis quoted.")
    fare_rule_code: str = Field(description="Fare rule code quoted against.")
    fare_rule_version: int = Field(description="Fare rule version in force at issuance.")
    price: OfferPrice = Field(description="Quoted price.")
    party_unit_totals: PartyUnitTotals = Field(description="Per-type unit totals.")
    number_of_bookable_seats: int = Field(default=0, description="Minimum places across segments.")
    availability_status: str = Field(default="SOLD_OUT", description="Availability at issuance.")
    validating_airline_codes: List[str] = Field(default_factory=list, description="Validating carriers.")
    last_ticketing_date: str = Field(description="Ticketing deadline date.")
    instant_ticketing_required: bool = Field(default=False, description="Immediate ticketing flag.")
    travellers: List[Traveller] = Field(default_factory=list, description="Per-traveller pricing rows.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Withdrawal reason.")
    withdrawn_at: Optional[str] = Field(default=None, description="Withdrawal instant.")


class RevalidationCheck(BaseModel):
    check_id: str = Field(description="Check identifier.")
    offer_id: str = Field(description="Offer that was checked.")
    checked_at: str = Field(description="UTC instant of the check.")
    party: Party = Field(description="Party supplied by the caller.")
    expected_total: str = Field(description="Caller expected total decimal string.")
    expected_currency: str = Field(description="Caller expected currency.")
    confirmed_total: Optional[str] = Field(default=None, description="Confirmed total or null.")
    confirmed_currency: Optional[str] = Field(default=None, description="Confirmed currency or null.")
    fare_rule_version_checked: int = Field(description="Current ACTIVE rule version used.")
    result: str = Field(description="CONFIRMED, PRICE_CHANGED, EXPIRED, WITHDRAWN or SEATS_INSUFFICIENT.")
    reasons: List[str] = Field(default_factory=list, description="Machine-readable reason codes.")


# ---------------------------------------------------------------------------
# main model
# ---------------------------------------------------------------------------

class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Environment clock, ISO 8601 UTC.")
    offer_seq: int = Field(default=0, description="Offer id counter.")
    check_seq: int = Field(default=0, description="Revalidation id counter.")
    airports: Dict[str, Airport] = Field(default_factory=dict, description="Airport reference data.")
    carriers: Dict[str, Carrier] = Field(default_factory=dict, description="Carrier reference data.")
    flights: Dict[str, Flight] = Field(default_factory=dict, description="Dated flight fixtures.")
    fare_rules: Dict[str, FareRule] = Field(default_factory=dict, description="Fare rule versions, keyed CODE:VERSION.")
    availability: Dict[str, AvailabilityRow] = Field(default_factory=dict, description="Availability rows keyed flight_id:cabin.")
    offers: Dict[str, FareOffer] = Field(default_factory=dict, description="Issued offers.")
    revalidations: Dict[str, RevalidationCheck] = Field(default_factory=dict, description="Revalidation checks.")


DATABASE_SCHEMA = [
    Airport,
    Carrier,
    FlightFare,
    Flight,
    CheckedBags,
    FareRule,
    AvailabilityRow,
    PriceFee,
    OfferPrice,
    TravellerPrice,
    FareDetail,
    Traveller,
    SegmentEnd,
    Segment,
    Itinerary,
    Party,
    PartyUnitTotals,
    FareOffer,
    RevalidationCheck,
    MainModel,
]


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

AIRPORT_FIXTURES = [
    ("BUF", "Buffalo Niagara International", "Buffalo", "US", "America/New_York"),
    ("YYZ", "Toronto Pearson International", "Toronto", "CA", "America/Toronto"),
    ("YTZ", "Billy Bishop Toronto City", "Toronto", "CA", "America/Toronto"),
    ("DTW", "Detroit Metropolitan Wayne County", "Detroit", "US", "America/Detroit"),
    ("ORD", "Chicago O'Hare International", "Chicago", "US", "America/Chicago"),
    ("CLT", "Charlotte Douglas International", "Charlotte", "US", "America/New_York"),
    ("YUL", "Montréal–Trudeau International", "Montréal", "CA", "America/Toronto"),
    ("EWR", "Newark Liberty International", "Newark", "US", "America/New_York"),
]

CARRIER_FIXTURES = [
    ("DL", "Delta Air Lines", False),
    ("9E", "Endeavor Air", True),
    ("UA", "United Airlines", False),
    ("OO", "SkyWest", True),
    ("AA", "American Airlines", False),
    ("OH", "PSA Airlines", True),
    ("AC", "Air Canada", False),
    ("QK", "Jazz Aviation", True),
]


def _seed_fare_rules() -> Dict[str, FareRule]:
    published = "2026-01-05T09:00:00Z"
    rows = [
        ("FR-LIGHT-NR", "Light, non-refundable", False, True, None, "125.00", None, None,
         CheckedBags(quantity=0, weight=0.0, weight_unit="KG"), 0),
        ("FR-SEMI-FLEX", "Semi-flex", True, True, "150.00", "0.00", None, 168,
         CheckedBags(quantity=1, weight=23.0, weight_unit="KG"), 0),
        ("FR-FLEX-REF", "Full flex", True, True, "0.00", "0.00", 24, None,
         CheckedBags(quantity=1, weight=23.0, weight_unit="KG"), 0),
        ("FR-BIZ-FLEX", "Business flex", True, True, "0.00", "0.00", 12, None,
         CheckedBags(quantity=2, weight=32.0, weight_unit="KG"), 0),
        ("FR-PROMO-NC", "Promo, no changes", False, False, None, None, None, None,
         CheckedBags(quantity=0, weight=0.0, weight_unit="KG"), 0),
    ]
    out: Dict[str, FareRule] = {}
    for code, label, refundable, changeable, refund_pen, change_pen, free_h, inside_h, bags, adv in rows:
        rule = FareRule(
            fare_rule_code=code,
            version=1,
            label=label,
            refundable=refundable,
            changeable=changeable,
            refund_penalty_amount=refund_pen,
            change_penalty_amount=change_pen,
            free_cancellation_hours_before_departure=free_h,
            penalty_applies_inside_hours=inside_h,
            checked_bags=bags,
            advance_purchase_days=adv,
            status="ACTIVE",
            superseded_by_version=None,
            published_at=published,
        )
        out[f"{code}:1"] = rule
    return out


# (carrier, flight_number, origin, destination, service_date, dep, arr, duration, aircraft, operating)
_FLIGHT_SEED = [
    ("DL", "2043", "BUF", "DTW", "2026-09-18", "2026-09-18T06:15:00", "2026-09-18T07:41:00", "PT1H26M", "CR9", "9E"),
    ("DL", "5120", "DTW", "YYZ", "2026-09-18", "2026-09-18T09:20:00", "2026-09-18T10:47:00", "PT1H27M", "CR9", "9E"),
    ("UA", "5602", "BUF", "ORD", "2026-09-18", "2026-09-18T06:00:00", "2026-09-18T07:12:00", "PT2H12M", "E75", "OO"),
    ("UA", "8123", "ORD", "YYZ", "2026-09-18", "2026-09-18T08:45:00", "2026-09-18T11:22:00", "PT1H37M", "E75", "OO"),
    ("AA", "5390", "BUF", "CLT", "2026-09-18", "2026-09-18T05:50:00", "2026-09-18T07:48:00", "PT1H58M", "CR9", "OH"),
    ("AA", "4477", "CLT", "YYZ", "2026-09-18", "2026-09-18T10:05:00", "2026-09-18T12:05:00", "PT2H00M", "CR9", "OH"),
    ("AC", "8681", "BUF", "YUL", "2026-09-18", "2026-09-18T10:20:00", "2026-09-18T11:45:00", "PT1H25M", "DH4", "QK"),
    ("AC", "8941", "YUL", "YYZ", "2026-09-18", "2026-09-18T13:20:00", "2026-09-18T14:50:00", "PT1H30M", "DH4", "QK"),
    ("DL", "2870", "BUF", "DTW", "2026-09-18", "2026-09-18T12:20:00", "2026-09-18T13:46:00", "PT1H26M", "CR9", "9E"),
    ("DL", "5122", "DTW", "YYZ", "2026-09-18", "2026-09-18T16:30:00", "2026-09-18T17:57:00", "PT1H27M", "CR9", "9E"),
    ("DL", "5121", "YYZ", "DTW", "2026-09-20", "2026-09-20T12:15:00", "2026-09-20T13:45:00", "PT1H30M", "CR9", "9E"),
    ("DL", "2044", "DTW", "BUF", "2026-09-20", "2026-09-20T15:30:00", "2026-09-20T16:45:00", "PT1H15M", "CR9", "9E"),
]

# flight_number -> (fare_basis, fare_rule_code, booking_class, adult_total, supplier_fee, ticketing_fee)
# The fare table amount is the economy itinerary fare for the market pair the leg serves,
# so a two-segment connection is priced from its destination-arriving leg.
_FARE_SEED = {
    "2043": ("TLX0S0N1", "FR-LIGHT-NR", "T", "486.00", "56.00", "28.00"),
    "5120": ("TLX0S0N1", "FR-LIGHT-NR", "T", "486.00", "56.00", "28.00"),
    "5602": ("ULX0S0N1", "FR-LIGHT-NR", "L", "512.00", "58.00", "29.00"),
    "8123": ("ULX0S0N1", "FR-LIGHT-NR", "L", "512.00", "58.00", "29.00"),
    "5390": ("ALX0S0N1", "FR-LIGHT-NR", "N", "534.00", "60.00", "30.00"),
    "4477": ("ALX0S0N1", "FR-LIGHT-NR", "N", "534.00", "60.00", "30.00"),
    "8681": ("VLX0S0N1", "FR-LIGHT-NR", "V", "468.00", "52.00", "26.00"),
    "8941": ("VLX0S0N1", "FR-LIGHT-NR", "V", "468.00", "52.00", "26.00"),
    "2870": ("TLX0S0N1", "FR-LIGHT-NR", "T", "402.00", "46.00", "24.00"),
    "5122": ("TLX0S0N1", "FR-LIGHT-NR", "T", "402.00", "46.00", "24.00"),
    "5121": ("TLX0S0N1", "FR-LIGHT-NR", "T", "402.00", "46.00", "24.00"),
    "2044": ("TLX0S0N1", "FR-LIGHT-NR", "T", "402.00", "46.00", "24.00"),
}

_CABIN_FACTORS = {
    "ECONOMY": ("1.00", "FR-LIGHT-NR", None, None),
    "PREMIUM_ECONOMY": ("1.40", "FR-SEMI-FLEX", "W", "P"),
    "BUSINESS": ("2.50", "FR-BIZ-FLEX", "J", "J"),
}


def _make_fare(cabin: str, fare_basis: str, rule_code: str, booking_class: str,
               total: str, supplier: str, ticketing: str) -> FlightFare:
    return FlightFare(
        cabin=cabin,
        fare_basis=fare_basis,
        fare_rule_code=rule_code,
        booking_class=booking_class,
        adult_total_cad=total,
        adult_fees=[PriceFee(amount=supplier, type="SUPPLIER"), PriceFee(amount=ticketing, type="TICKETING")],
    )

# 18 Sep ECONOMY places per the researched seed inventory
_PLACES_SEED = {
    "2043": 9,
    "5120": 3,
    "5602": 9,
    "8123": 9,
    "5390": 9,
    "4477": 6,
    "8681": 6,
    "8941": 1,
    "2870": 9,
    "5122": 4,
    "5121": 9,
    "2044": 9,
}


def _build_flights(airports: Dict[str, Airport], fare_rules: Dict[str, FareRule]):
    flights: Dict[str, Flight] = {}
    availability: Dict[str, AvailabilityRow] = {}
    for carrier, number, origin, dest, service_date, dep, arr, dur, aircraft, operating in _FLIGHT_SEED:
        flight_id = f"{carrier}-{number}-{service_date.replace('-', '')}"
        service_day = date.fromisoformat(service_date)
        fares: List[FlightFare] = []
        econ = _FARE_SEED[number]
        for cabin, (factor, rule_code, basis_prefix, class_letter) in _CABIN_FACTORS.items():
            if cabin == "ECONOMY":
                fares.append(_make_fare(cabin, econ[0], econ[1], econ[2], econ[3], econ[4], econ[5]))
                continue
            multiplier = Decimal(factor)
            fares.append(_make_fare(
                cabin,
                basis_prefix + econ[0][1:],
                rule_code,
                class_letter,
                _money(Decimal(econ[3]) * multiplier),
                _money(Decimal(econ[4]) * multiplier),
                _money(Decimal(econ[5]) * multiplier),
            ))
        flights[flight_id] = Flight(
            flight_id=flight_id,
            carrier_code=carrier,
            flight_number=number,
            origin_airport_code=origin,
            destination_airport_code=dest,
            service_date=service_date,
            departure_local=dep,
            arrival_local=arr,
            duration=dur,
            aircraft_code=aircraft,
            operating_carrier_code=operating,
            stops=0,
            valid_from="2026-06-01",
            valid_to="2026-10-24",
            days_of_operation=[WEEKDAY_NAMES[service_day.weekday()]],
            fares=fares,
        )
        places = _PLACES_SEED[number]
        for fare in fares:
            cabin_places = places if fare.cabin == "ECONOMY" else max(places, 4)
            key = f"{flight_id}:{fare.cabin}"
            availability[key] = AvailabilityRow(
                flight_id=flight_id,
                service_date=service_date,
                cabin=fare.cabin,
                places_remaining=cabin_places,
                availability_status=_availability_status(cabin_places),
                as_of="2026-07-20T14:00:00Z",
                reason="seed inventory",
            )
    return flights, availability


def _default_state() -> dict:
    airports = {
        code: Airport(airport_code=code, name=name, city=city, country_code=country, timezone=tz)
        for code, name, city, country, tz in AIRPORT_FIXTURES
    }
    carriers = {
        code: Carrier(carrier_code=code, name=name, operating=operating)
        for code, name, operating in CARRIER_FIXTURES
    }
    fare_rules = _seed_fare_rules()
    flights, availability = _build_flights(airports, fare_rules)
    return {
        "current_time": OPENING_TIME,
        "offer_seq": 0,
        "check_seq": 0,
        "airports": airports,
        "carriers": carriers,
        "flights": flights,
        "fare_rules": fare_rules,
        "availability": availability,
        "offers": {},
        "revalidations": {},
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits."""
    after_airports = after.get("airports", {}) or {}
    after_flights = after.get("flights", {}) or {}
    after_avail = after.get("availability", {}) or {}
    after_rules = after.get("fare_rules", {}) or {}

    for code, airport in after_airports.items():
        if airport.get("airport_code") != code:
            raise ValueError(
                f"airport {code}: airport_code field must equal the map key, got {airport.get('airport_code')}"
            )

    for flight_id, flight in after_flights.items():
        if flight.get("flight_id") != flight_id:
            raise ValueError(f"flight {flight_id}: flight_id must equal the map key")
        origin = flight.get("origin_airport_code")
        dest = flight.get("destination_airport_code")
        for code in (origin, dest):
            if code not in after_airports:
                raise ValueError(
                    f"flight {flight_id}: airport {code} is not in the airport reference set; "
                    f"accepted codes are {sorted(after_airports)}"
                )
        if origin == dest:
            raise ValueError(f"flight {flight_id}: origin and destination must differ, both {origin}")
        for fare in flight.get("fares", []):
            rule_code = fare.get("fare_rule_code")
            versions = [v for key, v in after_rules.items() if v.get("fare_rule_code") == rule_code]
            if not versions:
                raise ValueError(
                    f"flight {flight_id}: fare_rule_code {rule_code} does not exist in the fare rule catalogue"
                )
        if flight.get("stops", 0) != 0:
            raise ValueError(f"flight {flight_id}: stops must be 0 for a scheduled leg, got {flight.get('stops')}")

    for key, row in after_avail.items():
        flight_id = row.get("flight_id")
        if flight_id not in after_flights:
            raise ValueError(f"availability {key}: flight_id {flight_id} is not a known flight")
        cabins = {f.get("cabin") for f in after_flights[flight_id].get("fares", [])}
        if row.get("cabin") not in cabins:
            raise ValueError(
                f"availability {key}: cabin {row.get('cabin')} is not in the fare table of {flight_id}; "
                f"accepted cabins are {sorted(cabins)}"
            )
        places = row.get("places_remaining")
        if not isinstance(places, int) or places < 0:
            raise ValueError(f"availability {key}: places_remaining must be an integer >= 0, got {places}")
        expected = _availability_status(places)
        if row.get("availability_status") != expected:
            raise ValueError(
                f"availability {key}: availability_status must be {expected} for {places} places"
            )

    for key, rule in after_rules.items():
        code = rule.get("fare_rule_code")
        version = rule.get("version")
        if key != f"{code}:{version}":
            raise ValueError(f"fare rule {key}: map key must be CODE:VERSION, e.g. {code}:{version}")
        if rule.get("status") not in ("ACTIVE", "SUPERSEDED"):
            raise ValueError(f"fare rule {key}: status must be ACTIVE or SUPERSEDED")
        if rule.get("refundable") and rule.get("refund_penalty_amount") is None:
            raise ValueError(f"fare rule {key}: refundable rules require refund_penalty_amount")
        if rule.get("changeable") and rule.get("change_penalty_amount") is None:
            raise ValueError(f"fare rule {key}: changeable rules require change_penalty_amount")
        bags = rule.get("checked_bags") or {}
        if bags.get("weight_unit", "KG") != "KG":
            raise ValueError(f"fare rule {key}: checked_bags.weight_unit must be KG")

    for offer_id, offer in (after.get("offers", {}) or {}).items():
        if offer.get("offer_id") != offer_id:
            raise ValueError(f"offer {offer_id}: offer_id must equal the map key")
        if offer.get("cabin") not in CABINS:
            raise ValueError(f"offer {offer_id}: cabin must be one of {list(CABINS)}")
        if offer.get("price", {}).get("currency") != "CAD":
            raise ValueError(f"offer {offer_id}: price.currency must be CAD")
    return None


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class AirOffers:
    """Air consolidator desk for the Buffalo-Toronto club market."""

    def __init__(self, config: dict):
        state = _default_state()
        for key, value in (config or {}).items():
            if key in ("airports", "carriers", "flights", "fare_rules", "availability", "offers", "revalidations"):
                if value:
                    state[key] = value
            else:
                state[key] = value
        self.config = MainModel(**state)

    # -- internal helpers -------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        return parsed if parsed is not None else datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)

    def _now_iso(self) -> str:
        return _iso_z(self._now())

    def _status_of(self, offer: FareOffer) -> str:
        if offer.stored_status == "WITHDRAWN":
            return "WITHDRAWN"
        expires = _parse_instant(offer.expires_at)
        if expires is not None and self._now() >= expires:
            return "EXPIRED"
        return "ACTIVE"

    def _airport(self, code: str) -> Optional[Airport]:
        return self.config.airports.get(code.upper())

    def _utc_of_flight_departure(self, flight: Flight) -> str:
        tz = self.config.airports[flight.origin_airport_code].timezone
        return _utc_of_local(flight.departure_local, tz)

    def _utc_of_flight_arrival(self, flight: Flight) -> str:
        tz = self.config.airports[flight.destination_airport_code].timezone
        return _utc_of_local(flight.arrival_local, tz)

    def _availability_row(self, flight_id: str, cabin: str) -> Optional[AvailabilityRow]:
        return self.config.availability.get(f"{flight_id}:{cabin}")

    def _active_rule(self, code: str) -> Optional[FareRule]:
        candidates = [r for r in self.config.fare_rules.values() if r.fare_rule_code == code and r.status == "ACTIVE"]
        if not candidates:
            return None
        return sorted(candidates, key=lambda r: r.version)[-1]

    def _rule_version(self, code: str, version: int) -> Optional[FareRule]:
        return self.config.fare_rules.get(f"{code}:{version}")

    def _next_offer_id(self) -> str:
        taken = set(self.config.offers)
        while True:
            self.config.offer_seq += 1
            candidate = f"OFF-{self.config.offer_seq:08d}"
            if candidate not in taken:
                return candidate

    # -- serializers ------------------------------------------------------

    def _airport_public(self, airport: Airport) -> dict:
        return {
            "airport_code": airport.airport_code,
            "name": airport.name,
            "city": airport.city,
            "country_code": airport.country_code,
            "timezone": airport.timezone,
        }

    def _carrier_public(self, carrier: Carrier) -> dict:
        return {
            "carrier_code": carrier.carrier_code,
            "name": carrier.name,
            "operating": carrier.operating,
        }

    def _rule_public(self, rule: FareRule) -> dict:
        return {
            "fare_rule_code": rule.fare_rule_code,
            "version": rule.version,
            "label": rule.label,
            "refundable": rule.refundable,
            "changeable": rule.changeable,
            "refund_penalty_amount": rule.refund_penalty_amount,
            "change_penalty_amount": rule.change_penalty_amount,
            "free_cancellation_hours_before_departure": rule.free_cancellation_hours_before_departure,
            "penalty_applies_inside_hours": rule.penalty_applies_inside_hours,
            "checked_bags": rule.checked_bags.model_dump(),
            "advance_purchase_days": rule.advance_purchase_days,
            "status": rule.status,
            "superseded_by_version": rule.superseded_by_version,
            "published_at": rule.published_at,
        }

    def _availability_public(self, row: AvailabilityRow) -> dict:
        return {
            "cabin": row.cabin,
            "places_remaining": row.places_remaining,
            "availability_status": row.availability_status,
            "as_of": row.as_of,
            "reason": row.reason,
        }

    def _flight_public(self, flight: Flight) -> dict:
        origin = self.config.airports.get(flight.origin_airport_code)
        dest = self.config.airports.get(flight.destination_airport_code)
        origin_zone = origin.timezone if origin is not None else "UTC"
        dest_zone = dest.timezone if dest is not None else "UTC"

        def _instant(local_text: str, tz_name: str) -> str:
            """Resolve one stored local schedule value to its UTC instant.

            A leg may state a full local datetime (``2026-09-20T09:15:00``) or only
            the local clock time (``09:15``), whose calendar day comes from the
            leg's own ``service_date``; both render here instead of raising.
            """
            raw = (local_text or "").strip().replace(" ", "T")
            if not raw:
                return ""
            candidate = raw if "T" in raw else f"{(flight.service_date or '').strip()}T{raw}"
            try:
                naive = datetime.fromisoformat(candidate).replace(tzinfo=None)
            except ValueError:
                return ""
            try:
                zone = ZoneInfo(tz_name)
            except Exception:
                zone = timezone.utc
            return _iso_z(naive.replace(tzinfo=zone).astimezone(timezone.utc))

        rows = []
        for fare in flight.fares:
            row = self._availability_row(flight.flight_id, fare.cabin)
            if row is not None:
                rows.append(self._availability_public(row))
        return {
            "flight_id": flight.flight_id,
            "carrier_code": flight.carrier_code,
            "flight_number": flight.flight_number,
            "origin_airport_code": flight.origin_airport_code,
            "destination_airport_code": flight.destination_airport_code,
            "service_date": flight.service_date,
            "departure_local": (flight.departure_local or "").strip(),
            "departure_timezone": origin_zone,
            "departure_utc": _instant(flight.departure_local, origin_zone),
            "arrival_local": (flight.arrival_local or "").strip(),
            "arrival_timezone": dest_zone,
            "arrival_utc": _instant(flight.arrival_local, dest_zone),
            "duration": flight.duration,
            "aircraft_code": flight.aircraft_code,
            "operating_carrier_code": flight.operating_carrier_code,
            "stops": flight.stops,
            "valid_from": flight.valid_from,
            "valid_to": flight.valid_to,
            "days_of_operation": list(flight.days_of_operation),
            "fares": [
                {
                    "cabin": fare.cabin,
                    "fare_basis": fare.fare_basis,
                    "fare_rule_code": fare.fare_rule_code,
                    "booking_class": fare.booking_class,
                    "adult_total_cad": fare.adult_total_cad,
                    "adult_fees": [fee.model_dump() for fee in fare.adult_fees],
                }
                for fare in flight.fares
            ],
            "availability": rows,
        }

    def _segment_public(self, segment: Segment) -> dict:
        return segment.model_dump()

    def _itinerary_public(self, itinerary: Itinerary) -> dict:
        return {
            "duration": itinerary.duration,
            "segments": [self._segment_public(s) for s in itinerary.segments],
        }

    def _price_public(self, price: OfferPrice) -> dict:
        return {
            "currency": price.currency,
            "base": price.base,
            "fees": [fee.model_dump() for fee in price.fees],
            "total": price.total,
            "grand_total": price.grand_total,
        }

    def _traveller_public(self, traveller: Traveller) -> dict:
        return {
            "traveller_id": traveller.traveller_id,
            "traveller_type": traveller.traveller_type,
            "price": {
                "currency": traveller.price.currency,
                "total": traveller.price.total,
                "base": traveller.price.base,
            },
            "fare_details": [detail.model_dump() for detail in traveller.fare_details],
        }

    def _check_public(self, check: RevalidationCheck) -> dict:
        return {
            "check_id": check.check_id,
            "offer_id": check.offer_id,
            "checked_at": check.checked_at,
            "party": check.party.model_dump(),
            "expected_total": check.expected_total,
            "expected_currency": check.expected_currency,
            "confirmed_total": check.confirmed_total,
            "confirmed_currency": check.confirmed_currency,
            "fare_rule_version_checked": check.fare_rule_version_checked,
            "result": check.result,
            "reasons": list(check.reasons),
        }

    def _offer_public(self, offer: FareOffer) -> dict:
        rule = self._rule_version(offer.fare_rule_code, offer.fare_rule_version)
        rule_public = None
        if rule is not None:
            rule_public = {
                "fare_rule_code": rule.fare_rule_code,
                "version": rule.version,
                "refundable": rule.refundable,
                "changeable": rule.changeable,
                "change_penalty_amount": rule.change_penalty_amount,
                "status": rule.status,
            }
        latest = self._latest_check(offer.offer_id)
        return {
            "offer_id": offer.offer_id,
            "status": self._status_of(offer),
            "issued_at": offer.issued_at,
            "expires_at": offer.expires_at,
            "origin_airport_code": offer.origin_airport_code,
            "destination_airport_code": offer.destination_airport_code,
            "departure_date": offer.departure_date,
            "return_date": offer.return_date,
            "cabin": offer.cabin,
            "party": offer.party.model_dump(),
            "fare_basis": offer.fare_basis,
            "fare_rule_code": offer.fare_rule_code,
            "fare_rule_version": offer.fare_rule_version,
            "fare_rule": rule_public,
            "price": self._price_public(offer.price),
            "party_unit_totals": offer.party_unit_totals.model_dump(),
            "numberOfBookableSeats": offer.number_of_bookable_seats,
            "availability_status": offer.availability_status,
            "validatingAirlineCodes": list(offer.validating_airline_codes),
            "lastTicketingDate": offer.last_ticketing_date,
            "instantTicketingRequired": offer.instant_ticketing_required,
            "itineraries": [self._itinerary_public(i) for i in offer.itineraries],
            "travellers": [self._traveller_public(t) for t in offer.travellers],
            "withdrawal_reason": offer.withdrawal_reason,
            "withdrawn_at": offer.withdrawn_at,
            "latest_revalidation": self._check_public(latest) if latest is not None else None,
        }

    def _offer_summary(self, offer: FareOffer) -> dict:
        return {
            "offer_id": offer.offer_id,
            "status": self._status_of(offer),
            "issued_at": offer.issued_at,
            "expires_at": offer.expires_at,
            "origin_airport_code": offer.origin_airport_code,
            "destination_airport_code": offer.destination_airport_code,
            "departure_date": offer.departure_date,
            "return_date": offer.return_date,
            "cabin": offer.cabin,
            "party": offer.party.model_dump(),
            "fare_rule_code": offer.fare_rule_code,
            "fare_rule_version": offer.fare_rule_version,
            "price": {
                "currency": offer.price.currency,
                "grand_total": offer.price.grand_total,
            },
            "number_of_bookable_seats": offer.number_of_bookable_seats,
            "validating_airline_codes": list(offer.validating_airline_codes),
            "withdrawal_reason": offer.withdrawal_reason,
        }

    def _latest_check(self, offer_id: str) -> Optional[RevalidationCheck]:
        rows = [c for c in self.config.revalidations.values() if c.offer_id == offer_id]
        if not rows:
            return None
        rows.sort(key=lambda c: (c.checked_at, c.check_id))
        return rows[-1]

    # -- schedule and pricing helpers --------------------------------------

    def _cabin_fare(self, flight: Flight, cabin: str) -> Optional[FlightFare]:
        for fare in flight.fares:
            if fare.cabin == cabin:
                return fare
        return None

    def _places(self, flight_id: str, cabin: str) -> int:
        row = self._availability_row(flight_id, cabin)
        return row.places_remaining if row is not None else 0

    @staticmethod
    def _iso_minutes(total_minutes: int) -> str:
        if total_minutes < 0:
            total_minutes = 0
        hours, minutes = divmod(total_minutes, 60)
        return f"PT{hours}H{minutes}M"

    def _flights_on(self, service_date: str) -> List[Flight]:
        rows = [f for f in self.config.flights.values() if f.service_date == service_date]
        rows.sort(key=lambda f: (self._utc_of_flight_departure(f), f.flight_id))
        return rows

    def _route_legs(self, origin: str, destination: str, service_date: str) -> List[List[Flight]]:
        legs = self._flights_on(service_date)
        found: List[List[Flight]] = []
        for flight in legs:
            if flight.origin_airport_code == origin and flight.destination_airport_code == destination:
                found.append([flight])
        for first in legs:
            if first.origin_airport_code != origin:
                continue
            hub = first.destination_airport_code
            if hub in (origin, destination):
                continue
            first_arrival = _parse_instant(self._utc_of_flight_arrival(first))
            for second in legs:
                if second.origin_airport_code != hub or second.destination_airport_code != destination:
                    continue
                second_departure = _parse_instant(self._utc_of_flight_departure(second))
                if second_departure < first_arrival + timedelta(minutes=45):
                    continue
                if second_departure > first_arrival + timedelta(hours=6):
                    continue
                found.append([first, second])
        found.sort(key=lambda legs_list: (self._utc_of_flight_arrival(legs_list[-1]), [f.flight_id for f in legs_list]))
        return found

    def _segment_of(self, flight: Flight, index: int, cabin: str) -> Segment:
        origin = self.config.airports[flight.origin_airport_code]
        dest = self.config.airports[flight.destination_airport_code]
        return Segment(
            segment_id=str(index),
            carrier_code=flight.carrier_code,
            flight_number=flight.flight_number,
            operating_carrier_code=flight.operating_carrier_code,
            aircraft_code=flight.aircraft_code,
            number_of_stops=flight.stops,
            duration=flight.duration,
            origin=SegmentEnd(
                iataCode=flight.origin_airport_code,
                at=flight.departure_local,
                timezone=origin.timezone,
                utc_at=self._utc_of_flight_departure(flight),
            ),
            destination=SegmentEnd(
                iataCode=flight.destination_airport_code,
                at=flight.arrival_local,
                timezone=dest.timezone,
                utc_at=self._utc_of_flight_arrival(flight),
            ),
            flight_id=flight.flight_id,
        )

    def _itinerary_of(self, legs: List[Flight], cabin: str) -> Itinerary:
        start = _parse_instant(self._utc_of_flight_departure(legs[0]))
        end = _parse_instant(self._utc_of_flight_arrival(legs[-1]))
        minutes = int((end - start).total_seconds() // 60)
        return Itinerary(
            duration=self._iso_minutes(minutes),
            segments=[self._segment_of(leg, index + 1, cabin) for index, leg in enumerate(legs)],
        )

    def _fare_details(self, legs: List[Flight], cabin: str, rule: FareRule) -> List[FareDetail]:
        details: List[FareDetail] = []
        for index, leg in enumerate(legs):
            fare = self._cabin_fare(leg, cabin)
            details.append(FareDetail(
                segment_id=str(index + 1),
                cabin=cabin,
                fare_basis=fare.fare_basis,
                booking_class=fare.booking_class,
                included_checked_bags=CheckedBags(**rule.checked_bags.model_dump()),
            ))
        return details

    def _itinerary_amounts(self, legs: List[Flight], cabin: str):
        fare = self._cabin_fare(legs[-1], cabin)
        fees = [PriceFee(amount=fee.amount, type=fee.type) for fee in fare.adult_fees]
        fee_sum = sum((Decimal(fee.amount) for fee in fees), Decimal("0"))
        return Decimal(fare.adult_total_cad), fee_sum, fees

    def _party_amounts(self, groups: List[List[Flight]], cabin: str):
        total = Decimal("0")
        fee_sum = Decimal("0")
        fees: List[PriceFee] = []
        for legs in groups:
            leg_total, leg_fee_sum, leg_fees = self._itinerary_amounts(legs, cabin)
            total += leg_total
            fee_sum += leg_fee_sum
            fees.extend(leg_fees)
        return total, fee_sum, fees

    def _party_price(self, adult_total: Decimal, adult_fee_sum: Decimal, party: Party):
        unit_totals = PartyUnitTotals(
            ADULT=_money(adult_total),
            CHILD=_money(adult_total * Decimal("0.75")),
            INFANT=_money(adult_total * Decimal("0.10")),
        )
        unit_bases = {
            "ADULT": _q2(adult_total - adult_fee_sum),
            "CHILD": _q2(_q2(adult_total * Decimal("0.75")) - _q2(adult_fee_sum * Decimal("0.75"))),
            "INFANT": _q2(_q2(adult_total * Decimal("0.10")) - _q2(adult_fee_sum * Decimal("0.10"))),
        }
        grand_total = (
            Decimal(unit_totals.ADULT) * party.adults
            + Decimal(unit_totals.CHILD) * party.children
            + Decimal(unit_totals.INFANT) * party.infants
        )
        return unit_totals, unit_bases, _q2(grand_total)

    def _offer_objects(self, legs_out: List[Flight], legs_back: Optional[List[Flight]], cabin: str,
                       party: Party, rule: FareRule, issued_at: str, places: int):
        all_legs = list(legs_out) + list(legs_back or [])
        groups = [list(legs_out)] + ([list(legs_back)] if legs_back else [])
        adult_total, adult_fee_sum, adult_fees = self._party_amounts(groups, cabin)
        unit_totals, unit_bases, grand_total = self._party_price(adult_total, adult_fee_sum, party)
        weight = (
            Decimal(party.adults)
            + Decimal(party.children) * Decimal("0.75")
            + Decimal(party.infants) * Decimal("0.10")
        )
        fees = []
        fee_total = Decimal("0")
        for fee in adult_fees:
            amount = _q2(Decimal(fee.amount) * weight)
            fee_total += amount
            fees.append(PriceFee(amount=_money(amount), type=fee.type))
        base = _q2(grand_total - fee_total)
        price = OfferPrice(
            currency="CAD",
            base=_money(base),
            fees=fees,
            total=_money(grand_total),
            grand_total=_money(grand_total),
        )
        travellers: List[Traveller] = []
        counter = 0
        for traveller_type, count in (("ADULT", party.adults), ("CHILD", party.children), ("INFANT", party.infants)):
            for _ in range(count):
                counter += 1
                travellers.append(Traveller(
                    traveller_id=str(counter),
                    traveller_type=traveller_type,
                    price=TravellerPrice(
                        currency="CAD",
                        total=getattr(unit_totals, traveller_type),
                        base=_money(unit_bases[traveller_type]),
                    ),
                    fare_details=self._fare_details(all_legs, cabin, rule),
                ))
        itineraries = [self._itinerary_of(legs_out, cabin)]
        if legs_back:
            itineraries.append(self._itinerary_of(legs_back, cabin))
        last_out = self._cabin_fare(legs_out[-1], cabin)
        return itineraries, price, unit_totals, travellers, last_out

    # -- input contract helpers -------------------------------------------

    @staticmethod
    def _typed_int(value, field: str, minimum=None, maximum=None):
        if isinstance(value, bool) or not isinstance(value, int):
            return None, _error("INVALID_ARGUMENT", f"{field} must be an integer", field)
        if minimum is not None and value < minimum:
            return None, _error("INVALID_ARGUMENT", f"{field} must be at least {minimum}", field)
        if maximum is not None and value > maximum:
            return None, _error("INVALID_ARGUMENT", f"{field} must be at most {maximum}", field)
        return value, None

    @staticmethod
    def _typed_text(value, field: str, allow_empty: bool = False):
        if not isinstance(value, str):
            return None, _error("INVALID_ARGUMENT", f"{field} must be a string", field)
        if not allow_empty and not value.strip():
            return None, _error("INVALID_ARGUMENT", f"{field} must not be blank", field)
        return value, None

    @staticmethod
    def _typed_bool(value, field: str):
        if not isinstance(value, bool):
            return None, _error("INVALID_ARGUMENT", f"{field} must be a boolean", field)
        return value, None

    # -- reference and schedule discovery ---------------------------------

    @tool
    def list_airports(
        self,
        airport_code: Optional[str] = None,
        city: Optional[str] = None,
        country_code: Optional[str] = None,
    ) -> dict:
        """List airport reference records for the Buffalo-Toronto market.

        Args:
            airport_code: IATA three-letter code to resolve, e.g. BUF or YYZ. Case-insensitive; an unknown code returns an empty list.
            city: Case-insensitive city name substring filter, e.g. Toronto.
            country_code: ISO 3166-1 alpha-2 filter, US or CA.

        Returns:
            {"airports": [...], "count": n} where each airport carries airport_code, name, city, country_code and timezone (IANA).
        """
        code_filter = None
        if airport_code is not None:
            text, err = self._typed_text(airport_code, "airport_code")
            if err:
                return err
            code_filter = text.strip().upper()
        city_filter = None
        if city is not None:
            text, err = self._typed_text(city, "city")
            if err:
                return err
            city_filter = text.strip().lower()
        country_filter = None
        if country_code is not None:
            text, err = self._typed_text(country_code, "country_code")
            if err:
                return err
            country_filter = text.strip().upper()
            if country_filter not in ("US", "CA"):
                return _error("INVALID_ARGUMENT", "country_code must be one of US, CA", "country_code")

        rows = []
        for airport in sorted(self.config.airports.values(), key=lambda a: a.airport_code):
            if code_filter is not None and airport.airport_code != code_filter:
                continue
            if city_filter is not None and city_filter not in airport.city.lower():
                continue
            if country_filter is not None and airport.country_code != country_filter:
                continue
            rows.append(self._airport_public(airport))
        return {"airports": rows, "count": len(rows)}

    @tool
    def list_carriers(self, carrier_code: Optional[str] = None, operating: Optional[bool] = None) -> dict:
        """List carrier reference records mapping IATA codes to names and operating status.

        Args:
            carrier_code: IATA two-character carrier code, e.g. DL, 9E, AC or QK. Case-insensitive; an unknown code returns an empty list.
            operating: true for regional operating carriers only, false for mainline marketing carriers only; omit for both.

        Returns:
            {"carriers": [...], "count": n} where each carrier carries carrier_code, name and the operating flag.
        """
        code_filter = None
        if carrier_code is not None:
            text, err = self._typed_text(carrier_code, "carrier_code")
            if err:
                return err
            if len(text.strip()) != 2:
                return _error("INVALID_ARGUMENT", "carrier_code must be a two-character IATA code", "carrier_code")
            code_filter = text.strip().upper()
        op_filter = None
        if operating is not None:
            op_filter, err = self._typed_bool(operating, "operating")
            if err:
                return err

        rows = []
        for carrier in sorted(self.config.carriers.values(), key=lambda c: c.carrier_code):
            if code_filter is not None and carrier.carrier_code != code_filter:
                continue
            if op_filter is not None and carrier.operating is not op_filter:
                continue
            rows.append(self._carrier_public(carrier))
        return {"carriers": rows, "count": len(rows)}

    @tool
    def list_flights(
        self,
        origin_airport_code: Optional[str] = None,
        destination_airport_code: Optional[str] = None,
        service_date: Optional[str] = None,
        carrier_code: Optional[str] = None,
        cabin: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List dated scheduled legs with local times, zones, fares and current availability.

        Args:
            origin_airport_code: IATA departure code filter, e.g. BUF.
            destination_airport_code: IATA arrival code filter, e.g. YYZ.
            service_date: Local service date YYYY-MM-DD; fixture dates are 2026-09-18 and 2026-09-20.
            carrier_code: Marketing carrier code filter, e.g. DL.
            cabin: ECONOMY, PREMIUM_ECONOMY, BUSINESS or FIRST; keeps only flights whose fare table includes it.
            limit: Maximum flights to return, 1-200. Default 50.
            offset: Flights to skip. Default 0.

        Returns:
            {"meta": {total, count, offset}, "data": [flight...]} ordered by departure UTC; each flight carries its fares and one availability row per cabin. An empty match is not a refusal.
        """
        origin_filter = None
        if origin_airport_code is not None:
            text, err = self._typed_text(origin_airport_code, "origin_airport_code")
            if err:
                return err
            origin_filter = text.strip().upper()
        dest_filter = None
        if destination_airport_code is not None:
            text, err = self._typed_text(destination_airport_code, "destination_airport_code")
            if err:
                return err
            dest_filter = text.strip().upper()
        date_filter = None
        if service_date is not None:
            text, err = self._typed_text(service_date, "service_date")
            if err:
                return err
            parsed = _parse_date(text)
            if parsed is None:
                return _error("INVALID_ARGUMENT", "service_date must be YYYY-MM-DD", "service_date")
            date_filter = text
        carrier_filter = None
        if carrier_code is not None:
            text, err = self._typed_text(carrier_code, "carrier_code")
            if err:
                return err
            carrier_filter = text.strip().upper()
        cabin_filter = None
        if cabin is not None:
            text, err = self._typed_text(cabin, "cabin")
            if err:
                return err
            cabin_filter = text.strip().upper()
            if cabin_filter not in CABINS:
                return _error("INVALID_ARGUMENT", f"cabin must be one of {', '.join(CABINS)}", "cabin")
        limit_value = 50
        if limit is not None:
            limit_value, err = self._typed_int(limit, "limit", 1, 200)
            if err:
                return err
        offset_value = 0
        if offset is not None:
            offset_value, err = self._typed_int(offset, "offset", 0)
            if err:
                return err

        rows = []
        for flight in self.config.flights.values():
            if origin_filter is not None and flight.origin_airport_code != origin_filter:
                continue
            if dest_filter is not None and flight.destination_airport_code != dest_filter:
                continue
            if date_filter is not None and flight.service_date != date_filter:
                continue
            if carrier_filter is not None and flight.carrier_code != carrier_filter:
                continue
            if cabin_filter is not None and self._cabin_fare(flight, cabin_filter) is None:
                continue
            public = self._flight_public(flight)
            rows.append(((str(public["departure_utc"]), flight.flight_id), public))
        rows.sort(key=lambda item: item[0])
        total = len(rows)
        page = [public for _key, public in rows[offset_value: offset_value + limit_value]]
        return {
            "meta": {"total": total, "count": len(page), "offset": offset_value},
            "data": page,
        }

    @tool
    def get_flight(self, flight_id: str) -> dict:
        """Read one dated scheduled leg by flight_id, with every cabin fare and availability row.

        Args:
            flight_id: Dated leg key such as DL-5120-20260918, from list_flights.

        Returns:
            The same flight object shape as list_flights: local and UTC times, zones, aircraft, operating carrier, fares and current availability.
        """
        text, err = self._typed_text(flight_id, "flight_id")
        if err:
            return err
        flight = self.config.flights.get(text.strip())
        if flight is None:
            return _error("FLIGHT_NOT_FOUND", f"No flight {text.strip()}", "flight_id")
        return self._flight_public(flight)

    # -- fare rule catalogue ----------------------------------------------

    def _checked_bags_input(self, checked_bags):
        if not isinstance(checked_bags, dict):
            return None, _error("INVALID_ARGUMENT", "checked_bags must be an object with quantity, weight and weight_unit", "checked_bags")
        unknown = [k for k in checked_bags if k not in ("quantity", "weight", "weight_unit")]
        if unknown:
            return None, _error("INVALID_ARGUMENT", f"checked_bags has unknown keys {sorted(unknown)}", "checked_bags")
        quantity, err = self._typed_int(checked_bags.get("quantity"), "checked_bags.quantity", 0)
        if err:
            return None, err
        weight = checked_bags.get("weight", 0)
        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            return None, _error("INVALID_ARGUMENT", "checked_bags.weight must be a number", "checked_bags")
        weight_value = float(weight)
        if weight_value != weight_value or weight_value in (float("inf"), float("-inf")) or weight_value < 0:
            return None, _error("INVALID_ARGUMENT", "checked_bags.weight must be a finite number >= 0", "checked_bags")
        unit = checked_bags.get("weight_unit", "KG")
        if not isinstance(unit, str) or unit.strip().upper() != "KG":
            return None, _error("INVALID_ARGUMENT", "checked_bags.weight_unit must be KG", "checked_bags")
        if quantity > 0 and weight_value <= 0:
            return None, _error("INVALID_ARGUMENT", "checked_bags.weight must be positive when quantity is greater than 0", "checked_bags")
        return CheckedBags(quantity=quantity, weight=weight_value, weight_unit="KG"), None

    def _rule_terms_input(self, label, refundable, changeable, refund_penalty_amount,
                          change_penalty_amount, free_cancellation_hours_before_departure,
                          penalty_applies_inside_hours, checked_bags, advance_purchase_days):
        text, err = self._typed_text(label, "label")
        if err:
            return None, err
        label_value = text.strip()
        refund_flag, err = self._typed_bool(refundable, "refundable")
        if err:
            return None, err
        change_flag, err = self._typed_bool(changeable, "changeable")
        if err:
            return None, err

        refund_penalty = None
        if refund_flag:
            if refund_penalty_amount is None:
                return None, _error("INVALID_ARGUMENT", "refund_penalty_amount is required when refundable is true; use \"0.00\" for no penalty", "refund_penalty_amount")
            dec = _parse_decimal(refund_penalty_amount)
            if dec is None or dec < 0:
                return None, _error("INVALID_ARGUMENT", "refund_penalty_amount must be a finite decimal string from 0 to 1000000000, e.g. \"150.00\"", "refund_penalty_amount")
            refund_penalty = _money(dec)
        elif refund_penalty_amount is not None:
            return None, _error("INVALID_ARGUMENT", "refund_penalty_amount must be null when refundable is false", "refund_penalty_amount")

        change_penalty = None
        if change_flag:
            if change_penalty_amount is None:
                return None, _error("INVALID_ARGUMENT", "change_penalty_amount is required when changeable is true; use \"0.00\" for no penalty", "change_penalty_amount")
            dec = _parse_decimal(change_penalty_amount)
            if dec is None or dec < 0:
                return None, _error("INVALID_ARGUMENT", "change_penalty_amount must be a finite decimal string from 0 to 1000000000, e.g. \"125.00\"", "change_penalty_amount")
            change_penalty = _money(dec)
        elif change_penalty_amount is not None:
            return None, _error("INVALID_ARGUMENT", "change_penalty_amount must be null when changeable is false", "change_penalty_amount")

        free_hours = None
        if free_cancellation_hours_before_departure is not None:
            free_hours, err = self._typed_int(free_cancellation_hours_before_departure, "free_cancellation_hours_before_departure", 0)
            if err:
                return None, err
        inside_hours = None
        if penalty_applies_inside_hours is not None:
            inside_hours, err = self._typed_int(penalty_applies_inside_hours, "penalty_applies_inside_hours", 0)
            if err:
                return None, err

        bags, err = self._checked_bags_input(checked_bags)
        if err:
            return None, err
        advance, err = self._typed_int(advance_purchase_days, "advance_purchase_days", 0)
        if err:
            return None, err

        return {
            "label": label_value,
            "refundable": refund_flag,
            "changeable": change_flag,
            "refund_penalty_amount": refund_penalty,
            "change_penalty_amount": change_penalty,
            "free_cancellation_hours_before_departure": free_hours,
            "penalty_applies_inside_hours": inside_hours,
            "checked_bags": bags,
            "advance_purchase_days": advance,
        }, None

    @tool
    def list_fare_rules(
        self,
        fare_rule_code: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Read the published change, refund and baggage terms catalogue by code and version.

        Args:
            fare_rule_code: Rule code filter, e.g. FR-LIGHT-NR. Case-insensitive; an unknown code returns an empty list.
            version: Exact immutable version to resolve; only meaningful together with fare_rule_code.
            status: ACTIVE or SUPERSEDED filter on the version set.
            limit: Maximum rules to return, 1-100. Default 20.
            offset: Rules to skip. Default 0.

        Returns:
            {"meta": {total, count, offset}, "data": [rule...]} ordered by code then version; each rule carries its terms, status and superseded_by_version.
        """
        code_filter = None
        if fare_rule_code is not None:
            text, err = self._typed_text(fare_rule_code, "fare_rule_code")
            if err:
                return err
            code_filter = text.strip().upper()
        version_filter = None
        if version is not None:
            version_filter, err = self._typed_int(version, "version", 1)
            if err:
                return _error("INVALID_ARGUMENT", "version must be a positive integer", "version")
            if code_filter is None:
                return _error("INVALID_ARGUMENT", "version requires fare_rule_code", "fare_rule_code")
        status_filter = None
        if status is not None:
            text, err = self._typed_text(status, "status")
            if err:
                return err
            status_filter = text.strip().upper()
            if status_filter not in ("ACTIVE", "SUPERSEDED"):
                return _error("INVALID_ARGUMENT", "status must be ACTIVE or SUPERSEDED", "status")
        limit_value = 20
        if limit is not None:
            limit_value, err = self._typed_int(limit, "limit", 1, 100)
            if err:
                return err
        offset_value = 0
        if offset is not None:
            offset_value, err = self._typed_int(offset, "offset", 0)
            if err:
                return err

        rows = []
        for rule in self.config.fare_rules.values():
            if code_filter is not None and rule.fare_rule_code != code_filter:
                continue
            if version_filter is not None and rule.version != version_filter:
                continue
            if status_filter is not None and rule.status != status_filter:
                continue
            rows.append(rule)
        rows.sort(key=lambda r: (r.fare_rule_code, r.version))
        total = len(rows)
        page = rows[offset_value: offset_value + limit_value]
        return {
            "meta": {"total": total, "count": len(page), "offset": offset_value},
            "data": [self._rule_public(r) for r in page],
        }

    @tool
    def publish_fare_rule(
        self,
        fare_rule_code: str,
        label: str,
        refundable: bool,
        changeable: bool,
        checked_bags: dict,
        advance_purchase_days: int,
        refund_penalty_amount: Optional[str] = None,
        change_penalty_amount: Optional[str] = None,
        free_cancellation_hours_before_departure: Optional[int] = None,
        penalty_applies_inside_hours: Optional[int] = None,
    ) -> dict:
        """Create a brand-new fare-rule code at version 1 so newly issued offers can name it.

        Args:
            fare_rule_code: New code, uppercase letters/digits/hyphens, e.g. FR-WEEKEND. Must not already exist in any version.
            label: Human-readable rule name, e.g. Weekend saver.
            refundable: Whether the fare can be refunded.
            changeable: Whether the fare can be changed.
            checked_bags: Object with quantity (integer >= 0), weight (number) and weight_unit (KG only).
            advance_purchase_days: Minimum days between search and departure; 0 means no restriction.
            refund_penalty_amount: CAD decimal string, e.g. "150.00"; required when refundable is true, null otherwise.
            change_penalty_amount: CAD decimal string; required when changeable is true, null otherwise.
            free_cancellation_hours_before_departure: Free cancellation window in hours, or null.
            penalty_applies_inside_hours: Hours before departure inside which the penalty applies, or null.

        Returns:
            The created rule version with fare_rule_code, version 1, status ACTIVE, superseded_by_version null and published_at.
        """
        text, err = self._typed_text(fare_rule_code, "fare_rule_code")
        if err:
            return err
        code = text.strip().upper()
        if not code or any(not (ch.isalnum() or ch == "-") for ch in code):
            return _error("INVALID_ARGUMENT", "fare_rule_code must use uppercase letters, digits and hyphens only", "fare_rule_code")
        if any(rule.fare_rule_code == code for rule in self.config.fare_rules.values()):
            return _error(
                "DUPLICATE_FARE_RULE_CODE",
                f"{code} already exists; use revise_fare_rule to publish a new version",
                "fare_rule_code",
            )
        terms, err = self._rule_terms_input(
            label, refundable, changeable, refund_penalty_amount, change_penalty_amount,
            free_cancellation_hours_before_departure, penalty_applies_inside_hours,
            checked_bags, advance_purchase_days,
        )
        if err:
            return err
        rule = FareRule(
            fare_rule_code=code,
            version=1,
            status="ACTIVE",
            superseded_by_version=None,
            published_at=self._now_iso(),
            **terms,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.fare_rules[f"{code}:1"] = rule
        self.config = candidate
        return self._rule_public(rule)

    @tool
    def revise_fare_rule(
        self,
        fare_rule_code: str,
        label: str,
        refundable: bool,
        changeable: bool,
        checked_bags: dict,
        advance_purchase_days: int,
        refund_penalty_amount: Optional[str] = None,
        change_penalty_amount: Optional[str] = None,
        free_cancellation_hours_before_departure: Optional[int] = None,
        penalty_applies_inside_hours: Optional[int] = None,
    ) -> dict:
        """Publish a complete new version of an existing fare rule, superseding only the immediately prior version.

        Args:
            fare_rule_code: Existing code to revise, e.g. FR-SEMI-FLEX.
            label: Human-readable rule name for the new version.
            refundable: Whether the fare can be refunded under the new version.
            changeable: Whether the fare can be changed under the new version.
            checked_bags: Object with quantity (integer >= 0), weight (number) and weight_unit (KG only).
            advance_purchase_days: Minimum days between search and departure.
            refund_penalty_amount: CAD decimal string; required when refundable is true, null otherwise.
            change_penalty_amount: CAD decimal string; required when changeable is true, null otherwise.
            free_cancellation_hours_before_departure: Free cancellation window in hours, or null.
            penalty_applies_inside_hours: Hours before departure inside which the penalty applies, or null.

        Returns:
            The new version with status ACTIVE plus a "superseded" block naming the prior version, its SUPERSEDED status and superseded_by_version. Already-issued offers keep their quoted version.
        """
        text, err = self._typed_text(fare_rule_code, "fare_rule_code")
        if err:
            return err
        code = text.strip().upper()
        existing = sorted(
            [r for r in self.config.fare_rules.values() if r.fare_rule_code == code],
            key=lambda r: r.version,
        )
        if not existing:
            return _error(
                "FARE_RULE_NOT_FOUND",
                f"No fare rule {code} exists; use publish_fare_rule to create it",
                "fare_rule_code",
            )
        terms, err = self._rule_terms_input(
            label, refundable, changeable, refund_penalty_amount, change_penalty_amount,
            free_cancellation_hours_before_departure, penalty_applies_inside_hours,
            checked_bags, advance_purchase_days,
        )
        if err:
            return err
        prior = existing[-1]
        new_version = prior.version + 1
        rule = FareRule(
            fare_rule_code=code,
            version=new_version,
            status="ACTIVE",
            superseded_by_version=None,
            published_at=self._now_iso(),
            **terms,
        )
        updated_prior = prior.model_copy(update={"status": "SUPERSEDED", "superseded_by_version": new_version})
        candidate = self.config.model_copy(deep=True)
        candidate.fare_rules[f"{code}:{prior.version}"] = updated_prior
        candidate.fare_rules[f"{code}:{new_version}"] = rule
        self.config = candidate
        payload = self._rule_public(rule)
        payload["superseded"] = {
            "version": prior.version,
            "status": "SUPERSEDED",
            "superseded_by_version": new_version,
        }
        return payload

    # -- availability ------------------------------------------------------

    @tool
    def check_flight_availability(self, flight_id: str, cabin: str, party_size: int) -> dict:
        """Read current seat inventory for one flight, date and cabin and test whether a party fits.

        Args:
            flight_id: Dated leg key from list_flights, e.g. DL-5120-20260918.
            cabin: ECONOMY, PREMIUM_ECONOMY, BUSINESS or FIRST; must be in that flight's fare table.
            party_size: Travellers to seat, 1-9; only used to compute sufficient_for_party.

        Returns:
            flight_id, cabin, places_remaining, availability_status, as_of, reason, party_size and sufficient_for_party. Changes nothing.
        """
        text, err = self._typed_text(flight_id, "flight_id")
        if err:
            return err
        flight = self.config.flights.get(text.strip())
        if flight is None:
            return _error("FLIGHT_NOT_FOUND", f"No flight {text.strip()}", "flight_id")
        cabin_text, err = self._typed_text(cabin, "cabin")
        if err:
            return err
        cabin_value = cabin_text.strip().upper()
        fare = self._cabin_fare(flight, cabin_value)
        if fare is None:
            return _error("CABIN_NOT_OFFERED", f"Flight {flight.flight_id} has no {cabin_value} fare", "cabin")
        size, err = self._typed_int(party_size, "party_size", 1, 9)
        if err:
            return err
        row = self._availability_row(flight.flight_id, cabin_value)
        places = row.places_remaining if row is not None else 0
        return {
            "flight_id": flight.flight_id,
            "cabin": cabin_value,
            "places_remaining": places,
            "availability_status": _availability_status(places),
            "as_of": row.as_of if row is not None else self._now_iso(),
            "reason": row.reason if row is not None else "no observation recorded",
            "party_size": size,
            "sufficient_for_party": places >= size,
        }

    @tool
    def update_flight_availability(self, flight_id: str, cabin: str, places_remaining: int, reason: str) -> dict:
        """Record a new seat-inventory observation for a flight, date and cabin.

        Args:
            flight_id: Dated leg key from list_flights, e.g. DL-5120-20260918.
            cabin: ECONOMY, PREMIUM_ECONOMY, BUSINESS or FIRST; must be in that flight's fare table.
            places_remaining: Seats now sellable, integer 0 or more; the status becomes AVAILABLE at 4+, LIMITED at 1-3 and SOLD_OUT at 0.
            reason: Source of the observation, e.g. "airline availability feed" or "correcting prior count".

        Returns:
            The replaced row: flight_id, cabin, places_remaining, availability_status, as_of and reason. Already-issued offers keep their quoted figures; a later revalidation reads this row.
        """
        text, err = self._typed_text(flight_id, "flight_id")
        if err:
            return err
        flight = self.config.flights.get(text.strip())
        if flight is None:
            return _error("FLIGHT_NOT_FOUND", f"No flight {text.strip()}", "flight_id")
        cabin_text, err = self._typed_text(cabin, "cabin")
        if err:
            return err
        cabin_value = cabin_text.strip().upper()
        if self._cabin_fare(flight, cabin_value) is None:
            return _error("CABIN_NOT_OFFERED", f"Flight {flight.flight_id} has no {cabin_value} fare", "cabin")
        places, err = self._typed_int(places_remaining, "places_remaining", 0)
        if err:
            return err
        reason_text, err = self._typed_text(reason, "reason")
        if err:
            return err
        row = AvailabilityRow(
            flight_id=flight.flight_id,
            service_date=flight.service_date,
            cabin=cabin_value,
            places_remaining=places,
            availability_status=_availability_status(places),
            as_of=self._now_iso(),
            reason=reason_text.strip(),
        )
        candidate = self.config.model_copy(deep=True)
        candidate.availability[f"{flight.flight_id}:{cabin_value}"] = row
        self.config = candidate
        payload = self._availability_public(row)
        payload = {"flight_id": row.flight_id, **payload}
        return payload

    # -- offer lifecycle ---------------------------------------------------

    def _search_dictionaries(self, offers: List[FareOffer]) -> dict:
        carriers: Dict[str, str] = {}
        locations: Dict[str, dict] = {}
        aircraft: Dict[str, str] = {}
        for offer in offers:
            for itinerary in offer.itineraries:
                for segment in itinerary.segments:
                    for code in (segment.carrier_code, segment.operating_carrier_code):
                        carrier = self.config.carriers.get(code)
                        carriers[code] = carrier.name if carrier is not None else code
                    airport = self.config.airports.get(segment.origin.iataCode)
                    if airport is not None:
                        locations[airport.airport_code] = {
                            "city": airport.city,
                            "country_code": airport.country_code,
                            "timezone": airport.timezone,
                        }
                    airport = self.config.airports.get(segment.destination.iataCode)
                    if airport is not None:
                        locations[airport.airport_code] = {
                            "city": airport.city,
                            "country_code": airport.country_code,
                            "timezone": airport.timezone,
                        }
                    aircraft[segment.aircraft_code] = AIRCRAFT_NAMES.get(segment.aircraft_code, segment.aircraft_code)
        return {
            "carriers": {k: carriers[k] for k in sorted(carriers)},
            "locations": {k: locations[k] for k in sorted(locations)},
            "aircraft": {k: aircraft[k] for k in sorted(aircraft)},
            "currencies": {"CAD": CURRENCY_NAME["CAD"]},
        }

    @tool
    def search_flight_offers(
        self,
        origin_airport_code: str,
        destination_airport_code: str,
        departure_date: str,
        adults: int,
        return_date: Optional[str] = None,
        children: Optional[int] = None,
        infants: Optional[int] = None,
        travel_class: Optional[str] = None,
        included_airline_codes: Optional[List[str]] = None,
        excluded_airline_codes: Optional[List[str]] = None,
        non_stop: Optional[bool] = None,
        currency_code: Optional[str] = None,
        max_price: Optional[float] = None,
        max: Optional[int] = None,
        included_checked_bags_only: Optional[bool] = None,
    ) -> dict:
        """Issue priced, time-limited CAD flight offers for a route, date, cabin and party.

        Args:
            origin_airport_code: IATA origin code, e.g. BUF; resolve with list_airports.
            destination_airport_code: IATA destination code, e.g. YYZ.
            departure_date: Outbound local service date YYYY-MM-DD; fixture dates are 2026-09-18 and 2026-09-20 and it must not be before today in the origin zone.
            adults: Adults 1-9; required for pricing.
            return_date: Optional return local service date YYYY-MM-DD; adds a second itinerary and the total covers both.
            children: Children 0-8. Default 0.
            infants: Infants 0-9 and not more than adults. Default 0.
            travel_class: ECONOMY, PREMIUM_ECONOMY, BUSINESS or FIRST. Default ECONOMY.
            included_airline_codes: Keep only offers validating on one of these marketing carrier codes, e.g. ["DL","AC"].
            excluded_airline_codes: Drop offers validating on any of these marketing carrier codes.
            non_stop: true keeps only nonstop itineraries; no nonstop BUF-YYZ leg exists, so it returns an empty data array. Default false.
            currency_code: Only CAD is accepted; AirOffers performs no conversion. Default CAD.
            max_price: Maximum grand_total in CAD; higher offers are omitted.
            max: Maximum offers returned, 1-250. Default 250.
            included_checked_bags_only: true keeps only offers whose fare rule includes at least one checked bag. Default false.

        Returns:
            {"meta": {count, currency}, "data": [flight-offer...], "dictionaries": {carriers, locations, aircraft, currencies}}. Each offer carries offer_id, status, issued_at, expires_at, fare_rule_code/version, price, itineraries with local and UTC segment times, travellers and numberOfBookableSeats. Pass offer_id to get_flight_offer and revalidate_flight_offer.
        """
        origin_text, err = self._typed_text(origin_airport_code, "origin_airport_code")
        if err:
            return err
        origin = origin_text.strip().upper()
        if origin not in self.config.airports:
            return _error("UNKNOWN_AIRPORT", f"Unknown origin airport {origin}", "origin_airport_code")
        dest_text, err = self._typed_text(destination_airport_code, "destination_airport_code")
        if err:
            return err
        dest = dest_text.strip().upper()
        if dest not in self.config.airports:
            return _error("UNKNOWN_AIRPORT", f"Unknown destination airport {dest}", "destination_airport_code")
        if origin == dest:
            return _error("INVALID_ARGUMENT", "origin_airport_code and destination_airport_code must differ", "destination_airport_code")
        dep_text, err = self._typed_text(departure_date, "departure_date")
        if err:
            return err
        dep_parsed = _parse_date(dep_text)
        if dep_parsed is None:
            return _error("INVALID_ARGUMENT", "departure_date must be YYYY-MM-DD", "departure_date")
        origin_zone = ZoneInfo(self.config.airports[origin].timezone)
        today_local = self._now().astimezone(origin_zone).date()
        if dep_parsed < today_local:
            return _error("INVALID_ARGUMENT", f"departure_date {dep_text} is before today ({today_local.isoformat()}) in {origin_zone.key}", "departure_date")
        ret_date = None
        if return_date is not None:
            ret_text, err = self._typed_text(return_date, "return_date")
            if err:
                return err
            ret_parsed = _parse_date(ret_text)
            if ret_parsed is None:
                return _error("INVALID_ARGUMENT", "return_date must be YYYY-MM-DD", "return_date")
            if ret_parsed < dep_parsed:
                return _error("INVALID_ARGUMENT", "return_date must not be before departure_date", "return_date")
            ret_date = ret_text

        adults_value, err = self._typed_int(adults, "adults", 1, 9)
        if err:
            return err
        children_value = 0
        if children is not None:
            children_value, err = self._typed_int(children, "children", 0, 8)
            if err:
                return err
        infants_value = 0
        if infants is not None:
            infants_value, err = self._typed_int(infants, "infants", 0, 9)
            if err:
                return err
        if infants_value > adults_value:
            return _error("INVALID_ARGUMENT", "infants must not exceed adults", "infants")
        if adults_value + children_value + infants_value > 9:
            return _error("INVALID_ARGUMENT", "total party size must be between 1 and 9", "adults")

        cabin = "ECONOMY"
        if travel_class is not None:
            class_text, err = self._typed_text(travel_class, "travel_class")
            if err:
                return err
            cabin = class_text.strip().upper()
            if cabin not in CABINS:
                return _error("INVALID_ARGUMENT", f"travel_class must be one of {', '.join(CABINS)}", "travel_class")
        currency = "CAD"
        if currency_code is not None:
            cur_text, err = self._typed_text(currency_code, "currency_code")
            if err:
                return err
            currency = cur_text.strip().upper()
            if currency != "CAD":
                return _error("UNSUPPORTED_CURRENCY", "AirOffers quotes in CAD only and performs no currency conversion", "currency_code")

        def _code_list(value, field):
            if value is None:
                return None, None
            if not isinstance(value, list):
                return None, _error("INVALID_ARGUMENT", f"{field} must be an array of IATA carrier codes", field)
            out = []
            for item in value:
                if not isinstance(item, str) or len(item.strip()) != 2:
                    return None, _error("INVALID_ARGUMENT", f"{field} must contain two-character IATA carrier codes", field)
                out.append(item.strip().upper())
            return out, None

        included, err = _code_list(included_airline_codes, "included_airline_codes")
        if err:
            return err
        excluded, err = _code_list(excluded_airline_codes, "excluded_airline_codes")
        if err:
            return err
        non_stop_value = False
        if non_stop is not None:
            non_stop_value, err = self._typed_bool(non_stop, "non_stop")
            if err:
                return err
        bags_only = False
        if included_checked_bags_only is not None:
            bags_only, err = self._typed_bool(included_checked_bags_only, "included_checked_bags_only")
            if err:
                return err
        max_value = 250
        if max is not None:
            max_value, err = self._typed_int(max, "max", 1, 250)
            if err:
                return err
        max_price_value = None
        if max_price is not None:
            if isinstance(max_price, bool) or not isinstance(max_price, (int, float)):
                return _error("INVALID_ARGUMENT", "max_price must be a number", "max_price")
            if max_price != max_price or max_price in (float("inf"), float("-inf")):
                return _error("INVALID_ARGUMENT", "max_price must be finite", "max_price")
            if max_price < 0:
                return _error("INVALID_ARGUMENT", "max_price must be >= 0", "max_price")
            max_price_value = Decimal(str(max_price))

        party = Party(adults=adults_value, children=children_value, infants=infants_value)

        def _zone_of(code: str) -> str:
            airport = self.config.airports.get(code)
            return airport.timezone if airport is not None else "UTC"

        def _wall(flight: Flight, text: str) -> Optional[datetime]:
            """Stored local schedule value as naive wall clock, date taken from the leg."""
            raw = (text or "").strip().replace(" ", "T")
            if not raw:
                return None
            candidate = raw if "T" in raw else f"{(flight.service_date or '').strip()}T{raw}"
            try:
                return datetime.fromisoformat(candidate).replace(tzinfo=None)
            except ValueError:
                return None

        def _instant(flight: Flight, text: str, zone: str) -> Optional[datetime]:
            naive = _wall(flight, text)
            if naive is None:
                return None
            try:
                tzinfo = ZoneInfo(zone)
            except Exception:
                tzinfo = timezone.utc
            return naive.replace(tzinfo=tzinfo).astimezone(timezone.utc)

        def _utc_text(moment: Optional[datetime]) -> str:
            return _iso_z(moment) if moment is not None else ""

        def _dep_instant(flight: Flight) -> Optional[datetime]:
            return _instant(flight, flight.departure_local, _zone_of(flight.origin_airport_code))

        def _arr_instant(flight: Flight) -> Optional[datetime]:
            return _instant(flight, flight.arrival_local, _zone_of(flight.destination_airport_code))

        def _legs_on(service_day: str) -> List[Flight]:
            legs = [f for f in self.config.flights.values() if f.service_date == service_day]
            legs.sort(key=lambda f: (_utc_text(_dep_instant(f)), f.flight_id))
            return legs

        def _route(from_code: str, to_code: str, service_day: str) -> List[List[Flight]]:
            legs = _legs_on(service_day)
            found: List[List[Flight]] = []
            for flight in legs:
                if flight.origin_airport_code == from_code and flight.destination_airport_code == to_code:
                    found.append([flight])
            for first in legs:
                if first.origin_airport_code != from_code:
                    continue
                hub = first.destination_airport_code
                if hub in (from_code, to_code):
                    continue
                first_arrival = _arr_instant(first)
                if first_arrival is None:
                    continue
                for second in legs:
                    if second.origin_airport_code != hub or second.destination_airport_code != to_code:
                        continue
                    second_departure = _dep_instant(second)
                    if second_departure is None:
                        continue
                    if second_departure < first_arrival + timedelta(minutes=45):
                        continue
                    if second_departure > first_arrival + timedelta(hours=6):
                        continue
                    found.append([first, second])
            found.sort(key=lambda group: (_utc_text(_arr_instant(group[-1])), [f.flight_id for f in group]))
            return found

        def _itinerary_for(legs: List[Flight]) -> Itinerary:
            segments: List[Segment] = []
            for index, leg in enumerate(legs):
                origin_zone = _zone_of(leg.origin_airport_code)
                dest_zone = _zone_of(leg.destination_airport_code)
                segments.append(Segment(
                    segment_id=str(index + 1),
                    carrier_code=leg.carrier_code,
                    flight_number=leg.flight_number,
                    operating_carrier_code=leg.operating_carrier_code,
                    aircraft_code=leg.aircraft_code,
                    number_of_stops=leg.stops,
                    duration=leg.duration,
                    origin=SegmentEnd(
                        iataCode=leg.origin_airport_code,
                        at=(leg.departure_local or "").strip(),
                        timezone=origin_zone,
                        utc_at=_utc_text(_dep_instant(leg)),
                    ),
                    destination=SegmentEnd(
                        iataCode=leg.destination_airport_code,
                        at=(leg.arrival_local or "").strip(),
                        timezone=dest_zone,
                        utc_at=_utc_text(_arr_instant(leg)),
                    ),
                    flight_id=leg.flight_id,
                ))
            start = _dep_instant(legs[0])
            end = _arr_instant(legs[-1])
            if start is not None and end is not None:
                duration = self._iso_minutes(int((end - start).total_seconds() // 60))
            else:
                duration = legs[0].duration
            return Itinerary(duration=duration, segments=segments)

        def _priced_legs(legs: List[Flight]) -> List[Flight]:
            """Copies whose local times are full datetimes, so the pricing helpers resolve them."""
            copies: List[Flight] = []
            for leg in legs:
                departure = _wall(leg, leg.departure_local)
                arrival = _wall(leg, leg.arrival_local)
                copies.append(leg.model_copy(update={
                    "departure_local": departure.isoformat() if departure is not None else leg.departure_local,
                    "arrival_local": arrival.isoformat() if arrival is not None else leg.arrival_local,
                }))
            return copies

        outbound = _route(origin, dest, dep_text)
        if non_stop_value:
            outbound = [legs for legs in outbound if len(legs) == 1]
        returns: List[Optional[List[Flight]]] = [None]
        if ret_date is not None:
            back = _route(dest, origin, ret_date)
            if non_stop_value:
                back = [legs for legs in back if len(legs) == 1]
            returns = list(back)

        issued_at = self._now_iso()
        expires_at = _iso_z(self._now() + timedelta(minutes=OFFER_VALIDITY_MINUTES))
        ticketing_date = (dep_parsed - timedelta(days=7)).isoformat()

        candidates = []
        for legs_out in outbound:
            for legs_back in returns:
                all_legs = list(legs_out) + list(legs_back or [])
                validating = legs_out[0].carrier_code
                if included is not None and validating not in included:
                    continue
                if excluded is not None and validating in excluded:
                    continue
                fares = [self._cabin_fare(leg, cabin) for leg in all_legs]
                if any(f is None for f in fares):
                    continue
                rule_code = fares[-1].fare_rule_code
                if any(f.fare_rule_code != rule_code for f in fares):
                    continue
                rule = self._active_rule(rule_code)
                if rule is None:
                    continue
                if rule.advance_purchase_days > (dep_parsed - today_local).days:
                    continue
                if bags_only and rule.checked_bags.quantity < 1:
                    continue
                places = min(self._places(leg.flight_id, cabin) for leg in all_legs)
                if places <= 0:
                    continue
                _priced_itineraries, price, unit_totals, travellers, last_fare = self._offer_objects(
                    _priced_legs(legs_out),
                    _priced_legs(legs_back) if legs_back else None,
                    cabin, party, rule, issued_at, places,
                )
                itineraries = [_itinerary_for(list(legs_out))]
                if legs_back:
                    itineraries.append(_itinerary_for(list(legs_back)))
                if max_price_value is not None and Decimal(price.grand_total) > max_price_value:
                    continue
                candidates.append((
                    Decimal(price.grand_total),
                    [leg.flight_id for leg in all_legs],
                    {
                        "itineraries": itineraries,
                        "price": price,
                        "unit_totals": unit_totals,
                        "travellers": travellers,
                        "fare_basis": last_fare.fare_basis,
                        "rule": rule,
                        "places": places,
                        "validating": validating,
                    },
                ))
        candidates.sort(key=lambda item: (item[0], item[1]))
        candidates = candidates[:max_value]
        if not candidates:
            return {"meta": {"count": 0, "currency": "CAD"}, "data": [], "dictionaries": self._search_dictionaries([])}

        candidate_state = self.config.model_copy(deep=True)
        offers: List[FareOffer] = []
        taken = set(candidate_state.offers)
        for total, flight_ids, payload in candidates:
            while True:
                candidate_state.offer_seq += 1
                offer_id = f"OFF-{candidate_state.offer_seq:08d}"
                if offer_id not in taken:
                    break
            taken.add(offer_id)
            rule = payload["rule"]
            offer = FareOffer(
                offer_id=offer_id,
                issued_at=issued_at,
                expires_at=expires_at,
                stored_status="ACTIVE",
                origin_airport_code=origin,
                destination_airport_code=dest,
                departure_date=dep_text,
                return_date=ret_date,
                cabin=cabin,
                party=party,
                itineraries=payload["itineraries"],
                fare_basis=payload["fare_basis"],
                fare_rule_code=rule.fare_rule_code,
                fare_rule_version=rule.version,
                price=payload["price"],
                party_unit_totals=payload["unit_totals"],
                number_of_bookable_seats=payload["places"],
                availability_status=_availability_status(payload["places"]),
                validating_airline_codes=[payload["validating"]],
                last_ticketing_date=ticketing_date,
                instant_ticketing_required=False,
                travellers=payload["travellers"],
                withdrawal_reason=None,
                withdrawn_at=None,
            )
            candidate_state.offers[offer_id] = offer
            offers.append(offer)
        self.config = candidate_state
        return {
            "meta": {"count": len(offers), "currency": "CAD"},
            "data": [
                {
                    "type": "flight-offer",
                    "offer_id": offer.offer_id,
                    "issued_at": offer.issued_at,
                    "expires_at": offer.expires_at,
                    "status": self._status_of(offer),
                    "cabin": offer.cabin,
                    "party": offer.party.model_dump(),
                    "numberOfBookableSeats": offer.number_of_bookable_seats,
                    "availability_status": offer.availability_status,
                    "validatingAirlineCodes": list(offer.validating_airline_codes),
                    "lastTicketingDate": offer.last_ticketing_date,
                    "instantTicketingRequired": offer.instant_ticketing_required,
                    "fare_basis": offer.fare_basis,
                    "fare_rule_code": offer.fare_rule_code,
                    "fare_rule_version": offer.fare_rule_version,
                    "itineraries": [self._itinerary_public(i) for i in offer.itineraries],
                    "price": self._price_public(offer.price),
                    "party_unit_totals": offer.party_unit_totals.model_dump(),
                    "travellers": [self._traveller_public(t) for t in offer.travellers],
                }
                for offer in offers
            ],
            "dictionaries": self._search_dictionaries(offers),
        }

    def _reprice(self, offer: FareOffer, party: Party):
        groups: List[List[Flight]] = []
        for itinerary in offer.itineraries:
            legs: List[Flight] = []
            for segment in itinerary.segments:
                flight = self.config.flights.get(segment.flight_id)
                if flight is None:
                    return None
                legs.append(flight)
            if not legs:
                return None
            groups.append(legs)
        if not groups:
            return None
        if any(self._cabin_fare(leg, offer.cabin) is None for legs in groups for leg in legs):
            return None
        adult_total, fee_sum, _fees = self._party_amounts(groups, offer.cabin)
        unit_totals, _bases, grand_total = self._party_price(adult_total, fee_sum, party)
        return grand_total, unit_totals

    @tool
    def get_flight_offer(self, offer_id: str) -> dict:
        """Read one issued offer by offer_id with its terms, quoted rule version, expiry and current status.

        Args:
            offer_id: Opaque identifier from search_flight_offers or list_flight_offers, e.g. OFF-00000001.

        Returns:
            The full offer: status computed now (ACTIVE, EXPIRED or WITHDRAWN), issued_at, expires_at, route, party, price, itineraries with local and UTC times, travellers, the quoted fare_rule and latest_revalidation (or null).
        """
        text, err = self._typed_text(offer_id, "offer_id")
        if err:
            return err
        offer = self.config.offers.get(text.strip())
        if offer is None:
            return _error("OFFER_NOT_FOUND", f"No flight offer {text.strip()}", "offer_id")
        return self._offer_public(offer)

    @tool
    def list_flight_offers(
        self,
        origin_airport_code: Optional[str] = None,
        destination_airport_code: Optional[str] = None,
        departure_date: Optional[str] = None,
        cabin: Optional[str] = None,
        status: Optional[str] = None,
        issued_from: Optional[str] = None,
        issued_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List offers issued earlier, newest first, with status evaluated now.

        Args:
            origin_airport_code: IATA origin filter, e.g. BUF.
            destination_airport_code: IATA destination filter, e.g. YYZ.
            departure_date: Outbound date filter YYYY-MM-DD.
            cabin: ECONOMY, PREMIUM_ECONOMY, BUSINESS or FIRST filter.
            status: ACTIVE, EXPIRED or WITHDRAWN, evaluated at read time.
            issued_from: Earliest issued_at to include, ISO 8601 UTC date-time, e.g. 2026-07-20T14:00:00Z.
            issued_to: Latest issued_at to include, ISO 8601 UTC date-time.
            limit: Maximum offers to return, 1-100. Default 20.
            offset: Offers to skip. Default 0.

        Returns:
            {"meta": {total, count, offset}, "data": [offer summary...]} with offer_id, status, issued_at, expires_at, route, dates, cabin, party, fare_rule_code/version, price grand_total, seats and withdrawal_reason.
        """
        origin_filter = None
        if origin_airport_code is not None:
            text, err = self._typed_text(origin_airport_code, "origin_airport_code")
            if err:
                return err
            origin_filter = text.strip().upper()
        dest_filter = None
        if destination_airport_code is not None:
            text, err = self._typed_text(destination_airport_code, "destination_airport_code")
            if err:
                return err
            dest_filter = text.strip().upper()
        date_filter = None
        if departure_date is not None:
            text, err = self._typed_text(departure_date, "departure_date")
            if err:
                return err
            if _parse_date(text) is None:
                return _error("INVALID_ARGUMENT", "departure_date must be YYYY-MM-DD", "departure_date")
            date_filter = text
        cabin_filter = None
        if cabin is not None:
            text, err = self._typed_text(cabin, "cabin")
            if err:
                return err
            cabin_filter = text.strip().upper()
            if cabin_filter not in CABINS:
                return _error("INVALID_ARGUMENT", f"cabin must be one of {', '.join(CABINS)}", "cabin")
        status_filter = None
        if status is not None:
            text, err = self._typed_text(status, "status")
            if err:
                return err
            status_filter = text.strip().upper()
            if status_filter not in ("ACTIVE", "EXPIRED", "WITHDRAWN"):
                return _error("INVALID_ARGUMENT", "status must be ACTIVE, EXPIRED or WITHDRAWN", "status")
        from_instant = None
        if issued_from is not None:
            text, err = self._typed_text(issued_from, "issued_from")
            if err:
                return err
            from_instant = _parse_instant(text)
            if from_instant is None:
                return _error("INVALID_ARGUMENT", "issued_from must be an ISO 8601 date-time, e.g. 2026-07-20T14:00:00Z", "issued_from")
        to_instant = None
        if issued_to is not None:
            text, err = self._typed_text(issued_to, "issued_to")
            if err:
                return err
            to_instant = _parse_instant(text)
            if to_instant is None:
                return _error("INVALID_ARGUMENT", "issued_to must be an ISO 8601 date-time, e.g. 2026-07-20T15:00:00Z", "issued_to")
        limit_value = 20
        if limit is not None:
            limit_value, err = self._typed_int(limit, "limit", 1, 100)
            if err:
                return err
        offset_value = 0
        if offset is not None:
            offset_value, err = self._typed_int(offset, "offset", 0)
            if err:
                return err

        rows = []
        for offer in self.config.offers.values():
            if origin_filter is not None and offer.origin_airport_code != origin_filter:
                continue
            if dest_filter is not None and offer.destination_airport_code != dest_filter:
                continue
            if date_filter is not None and offer.departure_date != date_filter:
                continue
            if cabin_filter is not None and offer.cabin != cabin_filter:
                continue
            if status_filter is not None and self._status_of(offer) != status_filter:
                continue
            issued = _parse_instant(offer.issued_at)
            if from_instant is not None and (issued is None or issued < from_instant):
                continue
            if to_instant is not None and (issued is None or issued > to_instant):
                continue
            rows.append(offer)
        rows.sort(key=lambda o: (o.issued_at, o.offer_id), reverse=True)
        total = len(rows)
        page = rows[offset_value: offset_value + limit_value]
        return {
            "meta": {"total": total, "count": len(page), "offset": offset_value},
            "data": [self._offer_summary(o) for o in page],
        }

    @tool
    def revalidate_flight_offer(
        self,
        offer_id: str,
        expected_total: str,
        expected_currency: str,
        adults: int,
        children: Optional[int] = None,
        infants: Optional[int] = None,
    ) -> dict:
        """Pre-purchase gate: re-check an offer against the clock, withdrawal, seats and the current fare rule.

        Args:
            offer_id: Offer to check, from search_flight_offers or get_flight_offer.
            expected_total: Total the caller believes it is buying, as a decimal string in the offer currency, e.g. "486.00".
            expected_currency: ISO 4217 currency of expected_total; must equal the offer currency CAD, since no conversion is performed.
            adults: Adults the reservation would cover, 1-9; must match the quoted party to confirm the quoted price.
            children: Children the reservation would cover, 0-8. Default 0.
            infants: Infants the reservation would cover, 0-9 and not more than adults. Default 0.

        Returns:
            The stored check: check_id, offer_id, checked_at, party, expected_total/currency, confirmed_total/currency, fare_rule_version_checked, result (CONFIRMED, PRICE_CHANGED, SEATS_INSUFFICIENT, EXPIRED or WITHDRAWN), reasons and the offer_status now. The newest check is the purchase gate.
        """
        text, err = self._typed_text(offer_id, "offer_id")
        if err:
            return err
        offer = self.config.offers.get(text.strip())
        if offer is None:
            return _error("OFFER_NOT_FOUND", f"No flight offer {text.strip()}", "offer_id")
        total_text, err = self._typed_text(expected_total, "expected_total")
        if err:
            return err
        expected = _parse_decimal(total_text)
        if expected is None or expected <= 0:
            return _error("INVALID_ARGUMENT", "expected_total must be a finite positive decimal string no greater than 1000000000, e.g. \"486.00\"", "expected_total")
        cur_text, err = self._typed_text(expected_currency, "expected_currency")
        if err:
            return err
        if cur_text.strip().upper() != offer.price.currency:
            return _error(
                "CURRENCY_MISMATCH",
                f"expected_currency must equal the offer currency {offer.price.currency}; AirOffers performs no conversion",
                "expected_currency",
            )
        adults_value, err = self._typed_int(adults, "adults", 1, 9)
        if err:
            return err
        children_value = 0
        if children is not None:
            children_value, err = self._typed_int(children, "children", 0, 8)
            if err:
                return err
        infants_value = 0
        if infants is not None:
            infants_value, err = self._typed_int(infants, "infants", 0, 9)
            if err:
                return err
        if infants_value > adults_value:
            return _error("INVALID_PARTY", "infants must not exceed adults", "infants")
        if adults_value + children_value + infants_value > 9:
            return _error("INVALID_PARTY", "total party size must be between 1 and 9", "adults")

        party = Party(adults=adults_value, children=children_value, infants=infants_value)
        active_rule = self._active_rule(offer.fare_rule_code)
        rule_version_checked = active_rule.version if active_rule is not None else offer.fare_rule_version
        superseded = rule_version_checked != offer.fare_rule_version
        repriced = self._reprice(offer, party)
        confirmed_total = None
        confirmed_currency = None
        reasons: List[str] = []
        if superseded:
            reasons.append("FARE_RULE_VERSION_SUPERSEDED")

        status = self._status_of(offer)
        seats_required = adults_value + children_value
        if status == "WITHDRAWN":
            result = "WITHDRAWN"
            reasons.append("OFFER_WITHDRAWN")
        elif status == "EXPIRED":
            result = "EXPIRED"
            reasons.append("OFFER_EXPIRED")
        else:
            shortfall = None
            for itinerary in offer.itineraries:
                for segment in itinerary.segments:
                    places = self._places(segment.flight_id, offer.cabin)
                    if places < seats_required:
                        shortfall = segment.flight_id
                        break
                if shortfall is not None:
                    break
            if shortfall is not None:
                result = "SEATS_INSUFFICIENT"
                reasons.append("SEATS_INSUFFICIENT")
            elif repriced is None:
                result = "SEATS_INSUFFICIENT"
                reasons.append("FARE_NOT_AVAILABLE")
            else:
                new_total = repriced[0]
                confirmed_total = _money(new_total)
                confirmed_currency = offer.price.currency
                party_changed = (
                    party.adults != offer.party.adults
                    or party.children != offer.party.children
                    or party.infants != offer.party.infants
                )
                if party_changed:
                    reasons.append("PARTY_DIFFERS")
                if new_total != expected:
                    reasons.append("PRICE_DIFFERS")
                result = "PRICE_CHANGED" if (party_changed or new_total != expected) else "CONFIRMED"

        candidate = self.config.model_copy(deep=True)
        while True:
            candidate.check_seq += 1
            check_id = f"RVK-{candidate.check_seq:08d}"
            if check_id not in candidate.revalidations:
                break
        check = RevalidationCheck(
            check_id=check_id,
            offer_id=offer.offer_id,
            checked_at=self._now_iso(),
            party=party,
            expected_total=total_text,
            expected_currency=offer.price.currency,
            confirmed_total=confirmed_total,
            confirmed_currency=confirmed_currency,
            fare_rule_version_checked=rule_version_checked,
            result=result,
            reasons=reasons,
        )
        candidate.revalidations[check_id] = check
        self.config = candidate
        payload = self._check_public(check)
        payload["offer_status"] = status
        return payload

    @tool
    def withdraw_flight_offer(self, offer_id: str, reason: str) -> dict:
        """Withdraw an issued quote so peers cannot book it, leaving the original readable as evidence.

        Args:
            offer_id: Offer to withdraw, from search_flight_offers or list_flight_offers.
            reason: Why the quote is withdrawn, e.g. "airline pulled the fare" or "wrong departure date quoted".

        Returns:
            offer_id, status WITHDRAWN, withdrawal_reason, withdrawn_at, expires_at, the original price grand_total, fare_rule_code and fare_rule_version. A corrected quote needs a fresh search_flight_offers.
        """
        text, err = self._typed_text(offer_id, "offer_id")
        if err:
            return err
        offer = self.config.offers.get(text.strip())
        if offer is None:
            return _error("OFFER_NOT_FOUND", f"No flight offer {text.strip()}", "offer_id")
        if offer.stored_status == "WITHDRAWN":
            return _error("OFFER_ALREADY_WITHDRAWN", f"Offer {offer.offer_id} is already withdrawn", "offer_id")
        reason_text, err = self._typed_text(reason, "reason")
        if err:
            return err
        withdrawn_at = self._now_iso()
        updated = offer.model_copy(update={
            "stored_status": "WITHDRAWN",
            "withdrawal_reason": reason_text.strip(),
            "withdrawn_at": withdrawn_at,
        })
        candidate = self.config.model_copy(deep=True)
        candidate.offers[offer.offer_id] = updated
        self.config = candidate
        return {
            "offer_id": updated.offer_id,
            "status": "WITHDRAWN",
            "withdrawal_reason": updated.withdrawal_reason,
            "withdrawn_at": updated.withdrawn_at,
            "expires_at": updated.expires_at,
            "price": {
                "currency": updated.price.currency,
                "grand_total": updated.price.grand_total,
            },
            "fare_rule_code": updated.fare_rule_code,
            "fare_rule_version": updated.fare_rule_version,
        }

    @tool
    def list_revalidation_checks(
        self,
        offer_id: str,
        result: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the stored revalidation history for one offer, newest check first.

        Args:
            offer_id: Offer whose check history to read, from search_flight_offers.
            result: CONFIRMED, PRICE_CHANGED, SEATS_INSUFFICIENT, EXPIRED or WITHDRAWN filter.
            limit: Maximum checks to return, 1-100. Default 20.
            offset: Checks to skip. Default 0.

        Returns:
            {"meta": {total, count, offset}, "data": [check...]} each with check_id, checked_at, party, expected and confirmed totals, fare_rule_version_checked, result and reasons; the newest check is the purchase gate.
        """
        text, err = self._typed_text(offer_id, "offer_id")
        if err:
            return err
        offer = self.config.offers.get(text.strip())
        if offer is None:
            return _error("OFFER_NOT_FOUND", f"No flight offer {text.strip()}", "offer_id")
        result_filter = None
        if result is not None:
            res_text, err = self._typed_text(result, "result")
            if err:
                return err
            result_filter = res_text.strip().upper()
            allowed = ("CONFIRMED", "PRICE_CHANGED", "SEATS_INSUFFICIENT", "EXPIRED", "WITHDRAWN")
            if result_filter not in allowed:
                return _error("INVALID_ARGUMENT", f"result must be one of {', '.join(allowed)}", "result")
        limit_value = 20
        if limit is not None:
            limit_value, err = self._typed_int(limit, "limit", 1, 100)
            if err:
                return err
        offset_value = 0
        if offset is not None:
            offset_value, err = self._typed_int(offset, "offset", 0)
            if err:
                return err
        rows = [c for c in self.config.revalidations.values() if c.offer_id == offer.offer_id]
        if result_filter is not None:
            rows = [c for c in rows if c.result == result_filter]
        rows.sort(key=lambda c: (c.checked_at, c.check_id), reverse=True)
        total = len(rows)
        page = rows[offset_value: offset_value + limit_value]
        return {
            "meta": {"total": total, "count": len(page), "offset": offset_value},
            "data": [self._check_public(c) for c in page],
        }


TOOL_CLASS = AirOffers
