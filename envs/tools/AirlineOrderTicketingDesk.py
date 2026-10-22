"""AirlineOrderTicketingDesk.

An airline-retailing order and ticketing desk for one travel-agency account,
reproducing the Duffel-style offers -> orders -> documents lifecycle.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# generic helpers (pure, deterministic)
# ---------------------------------------------------------------------------

SRC_OFFERS = "https://duffel.com/docs/api/offers"
SRC_ORDERS = "https://duffel.com/docs/api/orders"
SRC_CHANGES = "https://duffel.com/docs/api/order-change-requests"
SRC_CANCELLATIONS = "https://duffel.com/docs/api/order-cancellations"
SRC_AIC = "https://duffel.com/docs/api/airline-initiated-changes"
SRC_CREDITS = "https://duffel.com/docs/api/airline-credits"
SRC_HOLD = "https://duffel.com/docs/guides/holding-flights-and-paying-later"

_ID_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

_CABIN_MULTIPLIER = {
    "economy": Decimal("1.0"),
    "premium_economy": Decimal("1.6"),
    "business": Decimal("3.2"),
    "first": Decimal("5.0"),
}

_CABIN_MARKETING = {
    "economy": "Economy Basic",
    "premium_economy": "Premium Economy",
    "business": "Business",
    "first": "First",
}

_FARE_BRAND = {
    "economy": "Basic",
    "premium_economy": "Premium",
    "business": "Business",
    "first": "First",
}

CREDIT_CARRIERS = {"ZZ", "AA", "BA"}

_AIRLINES = [
    ("Duffel Airways", "ZZ", "arl_00009VME7D6ivUu8dn35WK", "Test airline for the Duffel Airways sandbox; no conditions of carriage url."),
    ("American Airlines", "AA", "arl_0000AA0000000000000001", "Holds supported."),
    ("British Airways", "BA", "arl_00001876aqC8c5umZmrRds", "Baggage selling supported."),
    ("Lufthansa", "LH", "arl_0000LH0000000000000002", "Partner carrier."),
    ("United Airlines", "UA", "arl_0000UA0000000000000003", "Partner carrier."),
    ("Emirates", "EK", "arl_0000EK0000000000000004", "Partner carrier."),
    ("Qatar Airways", "QR", "arl_0000QR0000000000000005", "Partner carrier."),
    ("Singapore Airlines", "SQ", "arl_0000SQ0000000000000006", "Partner carrier."),
    ("Cathay Pacific", "CX", "arl_0000CX0000000000000007", "Partner carrier."),
    ("Iberia", "IB", "arl_0000IB0000000000000008", "Partner carrier."),
    ("Vueling", "VY", "arl_0000VY0000000000000009", "Partner carrier."),
    ("Aegean Airlines", "A3", "arl_0000A3000000000000000010", "Partner carrier."),
    ("Austrian Airlines", "OS", "arl_0000OS00000000000000011", "Partner carrier."),
    ("Brussels Airlines", "SN", "arl_0000SN00000000000000012", "Partner carrier."),
    ("LEVEL", "LL", "arl_0000LL00000000000000013", "Partner carrier."),
    ("Olympic Air", "OA", "arl_0000OA00000000000000014", "Partner carrier."),
    ("SWISS", "LX", "arl_0000LX00000000000000015", "Partner carrier."),
    ("Transavia", "HV", "arl_0000HV00000000000000016", "Partner carrier."),
    ("Virgin Atlantic", "VS", "arl_0000VS00000000000000017", "Partner carrier."),
    ("WestJet", "WS", "arl_0000WS00000000000000018", "Partner carrier."),
]

_AIRCRAFT = [
    ("380", "Airbus Industries A380", "arc_00009UhD4ongolulWd91Ky"),
    ("773", "Boeing 777-300", "arc_00009UhD4ongolulWd91Kz"),
    ("320", "Airbus A320", "arc_00009UhD4ongolulWd91K0"),
    ("321", "Airbus A321", "arc_00009UhD4ongolulWd91K1"),
    ("738", "Boeing 737-800", "arc_00009UhD4ongolulWd91K2"),
    ("789", "Boeing 787-9", "arc_00009UhD4ongolulWd91K3"),
    ("359", "Airbus A350-900", "arc_00009UhD4ongolulWd91K4"),
    ("77W", "Boeing 777-300ER", "arc_00009UhD4ongolulWd91K5"),
    ("E90", "Embraer 190", "arc_00009UhD4ongolulWd91K6"),
]

_INTERMEDIATE_HUBS = ["AMS", "MUC", "ZRH", "DOH", "SIN", "YYZ"]

_AIRPORTS = [
    ("LHR", "EGLL", "Heathrow", "London", "LON", "GB", "Europe/London", 51.47, -0.4543),
    ("JFK", "KJFK", "John F. Kennedy International Airport", "New York", "NYC", "US", "America/New_York", 40.6413, -73.7781),
    ("LGA", "KLGA", "LaGuardia", "New York", "NYC", "US", "America/New_York", 40.7769, -73.874),
    ("EWR", "KEWR", "Newark Liberty International Airport", "Newark", "NYC", "US", "America/New_York", 40.6895, -74.1745),
    ("ATL", "KATL", "Hartsfield-Jackson Atlanta International Airport", "Atlanta", "ATL", "US", "America/New_York", 33.6407, -84.4277),
    ("SWF", "KSWF", "Stewart International Airport", "Newburgh", "NYC", "US", "America/New_York", 41.5041, -74.1048),
    ("BOS", "KBOS", "Logan International Airport", "Boston", "BOS", "US", "America/New_York", 42.3656, -71.0096),
    ("ORD", "KORD", "O'Hare International Airport", "Chicago", "CHI", "US", "America/Chicago", 41.9742, -87.9073),
    ("LAX", "KLAX", "Los Angeles International Airport", "Los Angeles", "LAX", "US", "America/Los_Angeles", 33.9416, -118.4085),
    ("LGW", "EGKK", "Gatwick", "London", "LON", "GB", "Europe/London", 51.1537, -0.1821),
    ("LTN", "EGGW", "London Luton", "London", "LON", "GB", "Europe/London", 51.8747, -0.3683),
    ("STN", "EGSS", "London Stansted", "London", "LON", "GB", "Europe/London", 51.885, 0.235),
    ("MAD", "LEMD", "Adolfo Suarez Madrid-Barajas", "Madrid", "MAD", "ES", "Europe/Madrid", 40.4719, -3.5626),
    ("BCN", "LEBL", "Josep Tarradellas Barcelona-El Prat", "Barcelona", "BCN", "ES", "Europe/Madrid", 41.2974, 2.0833),
    ("AMS", "EHAM", "Amsterdam Airport Schiphol", "Amsterdam", "AMS", "NL", "Europe/Amsterdam", 52.3105, 4.7683),
    ("MUC", "EDDM", "Munich Airport", "Munich", "MUC", "DE", "Europe/Berlin", 48.3538, 11.7861),
    ("ZRH", "LSZH", "Zurich Airport", "Zurich", "ZRH", "CH", "Europe/Zurich", 47.4647, 8.5492),
    ("DOH", "OTHH", "Hamad International Airport", "Doha", "DOH", "QA", "Asia/Qatar", 25.2731, 51.6081),
    ("SIN", "WSSS", "Singapore Changi Airport", "Singapore", "SIN", "SG", "Asia/Singapore", 1.3644, 103.9915),
    ("HKG", "VHHH", "Hong Kong International Airport", "Hong Kong", "HKG", "HK", "Asia/Hong_Kong", 22.308, 113.9185),
    ("DXB", "OMDB", "Dubai International Airport", "Dubai", "DXB", "AE", "Asia/Dubai", 25.2532, 55.3657),
    ("YYZ", "CYYZ", "Toronto Pearson International Airport", "Toronto", "YYZ", "CA", "America/Toronto", 43.6777, -79.6248),
]


def _money(value) -> str:
    """Format a numeric value as a two-decimal money string."""
    return str(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _dec(value) -> Decimal:
    """Coerce a value to a Decimal with two-decimal precision."""
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _parse_dt(value: str) -> datetime:
    """Parse an ISO-8601 datetime string into an aware datetime."""
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _fmt_dt(dt: datetime) -> str:
    """Render an aware datetime as a second-precision UTC ISO-8601 string."""
    return dt.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _shift_local(value: str, hours: int) -> str:
    """Shift a naive local ISO-8601 datetime by whole hours, keeping the local format."""
    shifted = _parse_dt(value) + timedelta(hours=hours)
    return shifted.astimezone(timezone.utc).replace(microsecond=0, tzinfo=None).isoformat()


def _duration_str(minutes: int) -> str:
    """Render a number of minutes as an ISO-8601 duration string."""
    return "PT%02dH%02dM" % (minutes // 60, minutes % 60)


def _duration_minutes(value: str) -> int:
    """Parse a simple PTxHyM duration string into minutes (0 when unparseable)."""
    text = str(value or "")
    if not text.startswith("PT"):
        return 0
    body = text[2:]
    hours = 0
    minutes = 0
    num = ""
    for ch in body:
        if ch.isdigit():
            num += ch
        elif ch == "H":
            hours = int(num or "0")
            num = ""
        elif ch == "M":
            minutes = int(num or "0")
            num = ""
        else:
            num = ""
    return hours * 60 + minutes


def _pnr(seq: int) -> str:
    """Derive a deterministic 6-character alphanumeric booking reference."""
    n = (seq * 7919 + 13579) % (36 ** 6)
    chars = []
    for _ in range(6):
        chars.append(_ID_ALPHABET[n % 36])
        n //= 36
    return "".join(reversed(chars))


def _add_months(value: str, months: int) -> str:
    """Add whole months to an ISO-8601 date string."""
    base = date.fromisoformat(str(value))
    total = base.month - 1 + months
    year = base.year + total // 12
    month = total % 12 + 1
    day = min(base.day, [31, 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28,
                         31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
    return date(year, month, day).isoformat()


def _haversine_km(a_lat, a_lon, b_lat, b_lon) -> float:
    """Great-circle distance in kilometres."""
    import math

    r = 6371.0
    p1 = math.radians(a_lat)
    p2 = math.radians(b_lat)
    dp = math.radians(b_lat - a_lat)
    dl = math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------

class Airline(BaseModel):
    """An airline carrier object."""

    id: str = Field(..., description="arl_* airline id")
    name: str = Field(..., description="Marketing name of the airline")
    iata_code: str = Field(..., description="Two-letter IATA airline code")
    logo_symbol_url: Optional[str] = Field(default=None, description="Airline logo symbol url")
    logo_lockup_url: Optional[str] = Field(default=None, description="Airline logo lockup url")
    conditions_of_carriage_url: Optional[str] = Field(default=None, description="Conditions of carriage url")


class AirportRef(BaseModel):
    """A lightweight airport object nested inside a city."""

    id: str = Field(..., description="arp_* airport id")
    iata_code: str = Field(..., description="Three-letter IATA airport code")
    icao_code: Optional[str] = Field(default=None, description="Four-letter ICAO code")
    name: Optional[str] = Field(default=None, description="Airport name")
    time_zone: Optional[str] = Field(default=None, description="IANA time zone")


class CityRef(BaseModel):
    """A lightweight city object nested inside an airport."""

    id: str = Field(..., description="cit_* city id")
    iata_code: str = Field(..., description="Three-letter IATA city code")
    name: Optional[str] = Field(default=None, description="City name")


class Place(BaseModel):
    """An airport or city reference object."""

    id: str = Field(..., description="arp_* or cit_* id")
    type: str = Field(default="airport", description="airport or city")
    iata_code: str = Field(default="", description="Three-letter IATA code")
    iata_city_code: Optional[str] = Field(default=None, description="IATA code of the city the airport serves")
    iata_country_code: Optional[str] = Field(default=None, description="Two-letter IATA country code")
    icao_code: Optional[str] = Field(default=None, description="Four-letter ICAO code; null for cities")
    name: str = Field(default="", description="Airport or city name")
    city_name: Optional[str] = Field(default=None, description="Name of the city the place belongs to")
    time_zone: Optional[str] = Field(default=None, description="IANA time zone")
    latitude: Optional[float] = Field(default=None, description="Latitude of the place")
    longitude: Optional[float] = Field(default=None, description="Longitude of the place")
    city: Optional[CityRef] = Field(default=None, description="Nested city object for an airport")
    airports: List[AirportRef] = Field(default_factory=list, description="Nested airport objects for a city")


class SeatInfo(BaseModel):
    """Seat information for a passenger on a segment."""

    designator: Optional[str] = Field(default=None, description="Seat designator such as 14B")
    name: Optional[str] = Field(default=None, description="Seat marketing name")
    disclosures: List[str] = Field(default_factory=list, description="Seat disclosure notices")


class BaggageItem(BaseModel):
    """A baggage allowance line."""

    type: str = Field(default="checked", description="checked or carry_on")
    quantity: int = Field(default=1, ge=0, description="Number of bags")


class SegmentPassenger(BaseModel):
    """Per-passenger detail on a single segment."""

    passenger_id: str = Field(..., description="pas_* passenger id")
    cabin_class: str = Field(default="economy", description="Cabin class for this passenger")
    cabin_class_marketing_name: Optional[str] = Field(default=None, description="Cabin marketing name")
    fare_basis_code: Optional[str] = Field(default=None, description="Fare basis code")
    baggages: List[BaggageItem] = Field(default_factory=list, description="Included baggage")
    seat: Optional[SeatInfo] = Field(default=None, description="Seat information")


class Stop(BaseModel):
    """An intermediate stop on a segment."""

    id: str = Field(..., description="sto_* stop id")
    airport: Optional[Place] = Field(default=None, description="Airport of the stop")
    duration: Optional[str] = Field(default=None, description="ISO-8601 duration of the stop")


class Aircraft(BaseModel):
    """Aircraft equipment object."""

    id: str = Field(..., description="arc_* aircraft id")
    name: Optional[str] = Field(default=None, description="Aircraft name")
    iata_code: Optional[str] = Field(default=None, description="IATA equipment code")


class Segment(BaseModel):
    """A single flight leg."""

    id: str = Field(..., description="seg_* segment id")
    origin: Place = Field(..., description="Departure airport object")
    destination: Place = Field(..., description="Arrival airport object")
    origin_terminal: Optional[str] = Field(default=None, description="Departure terminal")
    destination_terminal: Optional[str] = Field(default=None, description="Arrival terminal")
    departing_at: str = Field(..., description="Local departure datetime")
    arriving_at: str = Field(..., description="Local arrival datetime")
    departure_datetime: Optional[str] = Field(default=None, description="Alias departure datetime")
    arrival_datetime: Optional[str] = Field(default=None, description="Alias arrival datetime")
    duration: str = Field(default="PT0H0M", description="ISO-8601 duration of the leg")
    distance: Optional[str] = Field(default=None, description="Great-circle distance in kilometres")
    marketing_carrier: Optional[Airline] = Field(default=None, description="Marketing airline object")
    operating_carrier: Optional[Airline] = Field(default=None, description="Operating airline object")
    marketing_carrier_flight_number: Optional[str] = Field(default=None, description="Marketing flight number")
    operating_carrier_flight_number: Optional[str] = Field(default=None, description="Operating flight number")
    aircraft: Optional[Aircraft] = Field(default=None, description="Aircraft equipment object")
    stops: List[Stop] = Field(default_factory=list, description="Intermediate stops")
    passengers: List[SegmentPassenger] = Field(default_factory=list, description="Per-passenger segment detail")


class ConditionRule(BaseModel):
    """An allowed/penalty modification rule."""

    allowed: bool = Field(default=False, description="Whether the modification is allowed")
    penalty_amount: Optional[str] = Field(default=None, description="Penalty amount as a decimal string")
    penalty_currency: Optional[str] = Field(default=None, description="Currency of the penalty amount")


class Conditions(BaseModel):
    """Order-wide or slice-level modification conditions."""

    change_before_departure: Optional[ConditionRule] = Field(default=None, description="Voluntary change rule")
    refund_before_departure: Optional[ConditionRule] = Field(default=None, description="Voluntary refund rule")


class Slice(BaseModel):
    """One directional journey of an offer or order."""

    id: str = Field(..., description="sli_* slice id")
    origin: Place = Field(..., description="Origin airport or city object")
    origin_type: str = Field(default="airport", description="airport or city")
    destination: Place = Field(..., description="Destination airport or city object")
    destination_type: str = Field(default="airport", description="airport or city")
    duration: str = Field(default="PT0H0M", description="ISO-8601 duration of the slice")
    fare_brand_name: Optional[str] = Field(default=None, description="Fare brand marketing name")
    conditions: Optional[Conditions] = Field(default=None, description="Slice-level change conditions only")
    segments: List[Segment] = Field(default_factory=list, description="Segments making the journey")


class LoyaltyAccount(BaseModel):
    """A loyalty programme account."""

    airline_iata_code: str = Field(..., description="IATA code of the loyalty programme airline")
    account_number: str = Field(..., description="Loyalty account number")


class IdentityDocument(BaseModel):
    """A passenger identity document."""

    type: str = Field(..., description="passport, tax_id, known_traveler_number or passenger_redress_number")
    unique_identifier: str = Field(..., description="Document number")
    expires_on: Optional[str] = Field(default=None, description="Document expiry date")
    issuing_country_code: Optional[str] = Field(default=None, description="Issuing country code")


class OfferPassenger(BaseModel):
    """A passenger on an offer."""

    id: str = Field(..., description="pas_* passenger id")
    type: Optional[str] = Field(default=None, description="adult, child or infant_without_seat")
    given_name: Optional[str] = Field(default=None, description="Passenger given name")
    family_name: Optional[str] = Field(default=None, description="Passenger family name")
    age: Optional[int] = Field(default=None, description="Passenger age for under-18 search passengers")
    fare_type: Optional[str] = Field(default=None, description="Fare type such as contract_bulk")
    loyalty_programme_accounts: List[LoyaltyAccount] = Field(default_factory=list, description="Loyalty accounts")


class TaxBreakdownItem(BaseModel):
    """A preview tax line."""

    code: str = Field(..., description="Tax code")
    amount: str = Field(..., description="Tax amount as a decimal string")
    currency: str = Field(..., description="Currency of the tax")
    description: Optional[str] = Field(default=None, description="Human readable tax description")
    carrier_imposed: bool = Field(default=False, description="Whether the tax is carrier imposed")


class AvailableService(BaseModel):
    """An ancillary the airline sells on an offer."""

    id: str = Field(..., description="ase_* service id")
    type: str = Field(default="baggage", description="Service type; currently baggage")
    total_amount: str = Field(default="0.00", description="Price of one unit of the service")
    total_currency: str = Field(default="GBP", description="Currency of total_amount")
    maximum_quantity: int = Field(default=1, ge=0, description="Maximum bookable quantity on the offer")
    segment_ids: List[str] = Field(default_factory=list, description="seg_* ids the service is scoped to")
    passenger_ids: List[str] = Field(default_factory=list, description="pas_* ids the service is scoped to")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Airline supplied service detail")


class OrderService(BaseModel):
    """An ancillary booked on an order."""

    id: str = Field(..., description="ase_* service id")
    type: str = Field(default="baggage", description="Service type; currently baggage")
    quantity: int = Field(default=1, ge=1, description="Booked quantity")
    total_amount: str = Field(default="0.00", description="Total price of the booked quantity")
    total_currency: str = Field(default="GBP", description="Currency of total_amount")
    segment_ids: List[str] = Field(default_factory=list, description="seg_* ids the service is scoped to")
    passenger_ids: List[str] = Field(default_factory=list, description="pas_* ids the service is scoped to")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Airline supplied service detail")


class IntendedPayment(BaseModel):
    """A payment method pinned by price_offer."""

    type: str = Field(..., description="balance, card, arc_bsp_cash or airline_credit")
    currency: str = Field(..., description="Currency of the payment")
    amount: str = Field(default="0.00", description="Amount priced for this payment method")
    surcharge_amount: Optional[str] = Field(default=None, description="Surcharge applied to the payment method")
    airline_credit_id: Optional[str] = Field(default=None, description="acd_* credit used as payment")


class IntendedService(BaseModel):
    """A service pinned by price_offer."""

    id: str = Field(..., description="ase_* service id")
    quantity: int = Field(default=1, ge=1, description="Intended quantity")


class PaymentRequirements(BaseModel):
    """Payment requirements attached to an offer."""

    requires_instant_payment: bool = Field(default=False, description="Whether the offer must be paid at booking")
    price_guarantee_expires_at: Optional[str] = Field(default=None, description="Price guarantee expiry datetime")
    payment_required_by: Optional[str] = Field(default=None, description="Hard payment deadline for hold orders")


class PrivateFare(BaseModel):
    """A corporate or tour private fare code."""

    type: Optional[str] = Field(default=None, description="corporate or tour")
    corporate_code: Optional[str] = Field(default=None, description="Corporate code")
    tour_code: Optional[str] = Field(default=None, description="Tour code")
    tracking_reference: Optional[str] = Field(default=None, description="Tracking reference")


class Offer(BaseModel):
    """A priced, expiring, bookable quote."""

    id: str = Field(..., description="off_* offer id")
    offer_request_id: str = Field(..., description="Owning orq_* offer request id")
    owner: Airline = Field(..., description="Airline providing the offer")
    base_amount: str = Field(default="0.00", description="Fare excluding taxes and services")
    base_currency: str = Field(default="GBP", description="Currency of base_amount")
    tax_amount: Optional[str] = Field(default=None, description="Tax payable for all passengers")
    tax_currency: Optional[str] = Field(default=None, description="Currency of tax_amount")
    total_amount: str = Field(default="0.00", description="Total including tax, excluding services")
    total_currency: str = Field(default="GBP", description="Currency of total_amount")
    tax_breakdown: List[TaxBreakdownItem] = Field(default_factory=list, description="Preview tax rows")
    total_emissions_kg: Optional[str] = Field(default=None, description="CO2 estimate for all passengers")
    expires_at: str = Field(..., description="After this datetime the offer can no longer be used")
    created_at: str = Field(..., description="Offer creation datetime")
    updated_at: str = Field(..., description="Last refresh datetime")
    live_mode: bool = Field(default=False, description="Whether the offer is live")
    partial: bool = Field(default=False, description="Partial offers cannot be booked directly")
    slices: List[Slice] = Field(default_factory=list, description="Slices of the offer")
    conditions: Conditions = Field(default_factory=Conditions, description="Order-wide modification rules")
    payment_requirements: PaymentRequirements = Field(default_factory=PaymentRequirements, description="Payment requirements")
    passengers: List[OfferPassenger] = Field(default_factory=list, description="Passengers with pas_* ids")
    available_services: List[AvailableService] = Field(default_factory=list, description="Bookable ancillaries")
    available_airline_credit_ids: List[str] = Field(default_factory=list, description="acd_* credits usable as payment")
    intended_payment_methods: List[IntendedPayment] = Field(default_factory=list, description="Payment methods pinned by price_offer")
    intended_services: List[IntendedService] = Field(default_factory=list, description="Services pinned by price_offer")
    passenger_identity_documents_required: bool = Field(default=False, description="Whether identity documents are mandatory at booking")
    supported_passenger_identity_document_types: List[str] = Field(default_factory=lambda: ["passport"], description="Accepted identity document types")
    supported_loyalty_programmes: List[str] = Field(default_factory=list, description="Honoured loyalty programme airline codes")
    private_fares: List[PrivateFare] = Field(default_factory=list, description="Private fares actually applied")
    comparison_key: Optional[str] = Field(default=None, description="Airline comparison key")


class OfferRequestSlice(BaseModel):
    """An echoed offer request slice."""

    origin: str = Field(..., description="Origin IATA code")
    destination: str = Field(..., description="Destination IATA code")
    departure_date: str = Field(..., description="Departure date in ISO-8601 form")
    cabin_class: Optional[str] = Field(default=None, description="Cabin class of the slice")


class OfferRequestPassenger(BaseModel):
    """An echoed offer request passenger."""

    id: str = Field(..., description="Generated pas_* passenger id")
    type: Optional[str] = Field(default=None, description="adult, child or infant_without_seat")
    age: Optional[int] = Field(default=None, description="Age for under-18 passengers")


class OfferRequest(BaseModel):
    """The search record that produces offers."""

    id: str = Field(..., description="orq_* offer request id")
    created_at: str = Field(..., description="Creation datetime")
    live_mode: bool = Field(default=False, description="Whether the request was made in live mode")
    slices: List[OfferRequestSlice] = Field(default_factory=list, description="Echoed search slices")
    passengers: List[OfferRequestPassenger] = Field(default_factory=list, description="Echoed passengers with pas_* ids")
    cabin_class: Optional[str] = Field(default=None, description="Cabin class of the search")
    max_connections: int = Field(default=1, ge=0, description="Maximum connections filter")
    private_fares: List[PrivateFare] = Field(default_factory=list, description="Private fares supplied for the search")
    offer_ids: List[str] = Field(default_factory=list, description="off_* ids produced by the search")


class OrderDocument(BaseModel):
    """A ticket or miscellaneous document issued for an order."""

    unique_identifier: str = Field(..., description="Ticket or EMD number")
    type: str = Field(..., description="electronic_ticket or an electronic miscellaneous document type")


class OrderPassenger(BaseModel):
    """A passenger on an order."""

    id: str = Field(..., description="pas_* passenger id")
    type: str = Field(default="adult", description="adult, child or infant_without_seat")
    title: Optional[str] = Field(default=None, description="Passenger title")
    given_name: Optional[str] = Field(default=None, description="Passenger given name")
    family_name: Optional[str] = Field(default=None, description="Passenger family name")
    born_on: Optional[str] = Field(default=None, description="Date of birth")
    gender: Optional[str] = Field(default=None, description="Passenger gender")
    email: Optional[str] = Field(default=None, description="Passenger e-mail")
    phone_number: Optional[str] = Field(default=None, description="Passenger phone number")
    infant_passenger_id: Optional[str] = Field(default=None, description="Responsible adult for an infant")
    loyalty_programme_accounts: List[LoyaltyAccount] = Field(default_factory=list, description="Loyalty accounts")
    identity_documents: List[IdentityDocument] = Field(default_factory=list, description="Identity documents")


class OrderPaymentStatus(BaseModel):
    """Payment status of an order."""

    awaiting_payment: bool = Field(default=False, description="Whether the order still awaits payment")
    payment_required_by: Optional[str] = Field(default=None, description="Hard payment deadline")
    price_guarantee_expires_at: Optional[str] = Field(default=None, description="Price guarantee expiry")


class AirlineCredit(BaseModel):
    """A credit minted by a credit refund."""

    id: Optional[str] = Field(default=None, description="acd_* credit id; null on an unconfirmed quote preview")
    passenger_id: str = Field(..., description="pas_* passenger the credit is tied to")
    credit_name: str = Field(default="Airline Travel Credit", description="Airline-specific credit name")
    credit_amount: str = Field(default="0.00", description="Credit value")
    credit_currency: str = Field(default="GBP", description="Currency of credit_amount")
    credit_code: Optional[str] = Field(default=None, description="Null until the cancellation is confirmed")
    order_id: Optional[str] = Field(default=None, description="Order whose cancellation minted the credit")
    order_cancellation_id: Optional[str] = Field(default=None, description="ore_* cancellation that minted the credit")
    expires_at: Optional[str] = Field(default=None, description="Credit expiry date")
    status: Optional[str] = Field(default=None, description="pending, issued, redeemed or expired")


class OrderCancellation(BaseModel):
    """A refund quote and its confirmation."""

    id: str = Field(..., description="ore_* cancellation id")
    order_id: str = Field(..., description="ord_* order being cancelled")
    refund_amount: Optional[str] = Field(default=None, description="Refund per fare conditions; 0.00 for non-refundable fares")
    refund_currency: Optional[str] = Field(default=None, description="Currency of refund_amount")
    refund_to: Optional[str] = Field(default=None, description="Destination of the refund")
    expires_at: Optional[str] = Field(default=None, description="Quote must be confirmed before this datetime")
    confirmed_at: Optional[str] = Field(default=None, description="Null while unconfirmed")
    created_at: str = Field(..., description="Quote creation datetime")
    live_mode: bool = Field(default=False, description="Whether the cancellation is live")
    airline_credits: List[AirlineCredit] = Field(default_factory=list, description="Credits minted by a credit refund")


class Order(BaseModel):
    """A booking with the airline."""

    id: str = Field(..., description="ord_* order id")
    offer_id: Optional[str] = Field(default=None, description="off_* offer the order was created from")
    booking_reference: str = Field(default="AAAAAA", description="The airline's 6-character PNR")
    type: str = Field(default="instant", description="instant or hold")
    owner: Airline = Field(..., description="Airline that owns the booking")
    total_amount: str = Field(default="0.00", description="Total including booked services")
    total_currency: str = Field(default="GBP", description="Currency of total_amount")
    base_amount: Optional[str] = Field(default=None, description="Fare portion of the order")
    base_currency: Optional[str] = Field(default=None, description="Currency of base_amount")
    tax_amount: Optional[str] = Field(default=None, description="Tax portion of the order")
    tax_currency: Optional[str] = Field(default=None, description="Currency of tax_amount")
    created_at: str = Field(..., description="Order creation datetime")
    updated_at: Optional[str] = Field(default=None, description="Last change datetime")
    synced_at: Optional[str] = Field(default=None, description="When the order was last synced with the airline")
    cancelled_at: Optional[str] = Field(default=None, description="Set on cancellation confirmation")
    available_actions: List[str] = Field(default_factory=list, description="cancel and/or change actions the airline permits")
    conditions: Conditions = Field(default_factory=Conditions, description="Post-booking modification rules")
    slices: List[Slice] = Field(default_factory=list, description="Current itinerary slices")
    services: List[OrderService] = Field(default_factory=list, description="Booked ancillaries")
    passengers: List[OrderPassenger] = Field(default_factory=list, description="Passengers on the order")
    documents: List[OrderDocument] = Field(default_factory=list, description="Tickets and miscellaneous documents")
    payment_status: OrderPaymentStatus = Field(default_factory=OrderPaymentStatus, description="Payment status")
    cancellation: Optional[OrderCancellation] = Field(default=None, description="Confirmed cancellation, when cancelled")
    metadata: Optional[Dict[str, str]] = Field(default=None, description="Client supplied metadata")
    live_mode: bool = Field(default=False, description="Whether the order is live")


class SliceRef(BaseModel):
    """A reference to a slice being removed by a change request."""

    slice_id: str = Field(..., description="sli_* slice id to remove")


class SliceAddSpec(BaseModel):
    """A slice being added by a change request."""

    origin: str = Field(..., description="Origin IATA code")
    destination: str = Field(..., description="Destination IATA code")
    departure_date: str = Field(..., description="Departure date in ISO-8601 form")
    cabin_class: Optional[str] = Field(default=None, description="Cabin class of the added slice")


class ChangeRequestSlices(BaseModel):
    """The remove/add specification of an order change request."""

    remove: List[SliceRef] = Field(default_factory=list, description="Slices to remove")
    add: List[SliceAddSpec] = Field(default_factory=list, description="Slices to add")


class ChangeSlices(BaseModel):
    """Concrete remove/add slices of a change offer or change."""

    remove: List[Slice] = Field(default_factory=list, description="Slices removed")
    add: List[Slice] = Field(default_factory=list, description="Slices added")


class OrderChangeOffer(BaseModel):
    """A priced reissue option."""

    id: str = Field(..., description="oco_* change offer id")
    request_id: str = Field(..., description="Owning ocr_* change request id")
    order_id: str = Field(..., description="ord_* order being changed")
    created_at: str = Field(..., description="Creation datetime")
    updated_at: str = Field(..., description="Last update datetime")
    expires_at: str = Field(..., description="After this datetime the offer cannot be selected")
    refund_to: Optional[str] = Field(default=None, description="Where any negative difference is returned")
    penalty_total_amount: str = Field(default="0.00", description="Airline change penalty")
    penalty_total_currency: str = Field(default="GBP", description="Currency of penalty_total_amount")
    change_total_amount: str = Field(default="0.00", description="Fare difference payable")
    change_total_currency: str = Field(default="GBP", description="Currency of change_total_amount")
    new_total_amount: str = Field(default="0.00", description="Resulting order value after the change")
    new_total_currency: str = Field(default="GBP", description="Currency of new_total_amount")
    slices: ChangeSlices = Field(default_factory=ChangeSlices, description="Concrete remove/add slices")
    conditions: Conditions = Field(default_factory=Conditions, description="Conditions of the reissued fare")
    order_change_id: Optional[str] = Field(default=None, description="oce_* id once a pending change exists")
    private_fares: List[PrivateFare] = Field(default_factory=list, description="Private fares applied")
    live_mode: bool = Field(default=False, description="Whether the offer is live")


class OrderChangeRequest(BaseModel):
    """The voluntary reissue search record."""

    id: str = Field(..., description="ocr_* change request id")
    order_id: str = Field(..., description="ord_* order being changed")
    slices: ChangeRequestSlices = Field(default_factory=ChangeRequestSlices, description="Requested remove/add slices")
    order_change_offer_ids: List[str] = Field(default_factory=list, description="oco_* offers produced by the search")
    private_fares: List[PrivateFare] = Field(default_factory=list, description="Private fares supplied for the search")
    created_at: str = Field(..., description="Creation datetime")
    updated_at: str = Field(..., description="Last update datetime")
    live_mode: bool = Field(default=False, description="Whether the request is live")


class OrderChange(BaseModel):
    """A reserved reissue that must be confirmed."""

    id: str = Field(..., description="oce_* order change id")
    order_id: str = Field(..., description="ord_* order being changed")
    selected_order_change_offer_id: Optional[str] = Field(default=None, description="oco_* offer the change came from")
    change_total_amount: str = Field(default="0.00", description="Amount payable on confirmation")
    change_total_currency: str = Field(default="GBP", description="Currency of change_total_amount")
    penalty_total_amount: str = Field(default="0.00", description="Airline penalty included in the change")
    penalty_total_currency: str = Field(default="GBP", description="Currency of penalty_total_amount")
    new_total_amount: str = Field(default="0.00", description="Resulting order value")
    new_total_currency: str = Field(default="GBP", description="Currency of new_total_amount")
    refund_to: Optional[str] = Field(default=None, description="Destination of any negative difference")
    expires_at: str = Field(..., description="A pending change must be confirmed before this datetime")
    confirmed_at: Optional[str] = Field(default=None, description="Null while pending")
    slices: ChangeSlices = Field(default_factory=ChangeSlices, description="Concrete remove/add slices")
    created_at: str = Field(..., description="Creation datetime")
    updated_at: str = Field(..., description="Last update datetime")
    live_mode: bool = Field(default=False, description="Whether the change is live")


class AirlineInitiatedChange(BaseModel):
    """An involuntary schedule change made by the airline."""

    id: str = Field(..., description="aic_* change id")
    order_id: str = Field(..., description="ord_* order affected")
    created_at: str = Field(..., description="When the change was detected")
    updated_at: str = Field(..., description="Last update datetime")
    added: List[Slice] = Field(default_factory=list, description="The new slices that become the order's truth")
    removed: List[Slice] = Field(default_factory=list, description="Slices as they were before the change")
    available_actions: List[str] = Field(default_factory=list, description="accept, cancel, change and/or update")
    action_taken: Optional[str] = Field(default=None, description="accepted, cancelled or changed once resolved")
    action_taken_at: Optional[str] = Field(default=None, description="When the action was taken")
    travel_agent_ticket: Optional[Dict[str, str]] = Field(default=None, description="Present for slow-processing changes")


class PolicyWindows(BaseModel):
    """Named windows used for every derived deadline."""

    offer_expiry_minutes: int = Field(default=30, ge=1, description="Offer validity window in minutes")
    order_change_offer_expiry_hours: int = Field(default=72, ge=1, description="Change offer validity in hours")
    order_cancellation_quote_expiry_hours: int = Field(default=24, ge=1, description="Cancellation quote validity in hours")
    airline_initiated_change_response_hours: int = Field(default=72, ge=1, description="Schedule change response window in hours")
    max_airline_credit_validity_months: int = Field(default=12, ge=1, description="Airline credit validity in months")
    hold_payment_default_days: int = Field(default=7, ge=1, description="Hold payment deadline in days")
    price_guarantee_default_hours: int = Field(default=48, ge=1, description="Price guarantee window in hours")


class DeskProfile(BaseModel):
    """Account-level configuration for one travel agency."""

    organization_name: str = Field(default="Northwind Travel Ltd.", description="Agency of record")
    duffel_version: str = Field(default="v2", description="API version carried on every request")
    iata_agency_number: Optional[str] = Field(default=None, description="8-digit IATA agency number; null disables arc_bsp_cash")
    billing_currency: str = Field(default="GBP", description="ISO-4217 currency of the account balance")
    balance_amount: str = Field(default="50000.00", description="Managed-content balance available for balance payments")
    balance_currency: str = Field(default="GBP", description="Currency of balance_amount")
    test_mode: bool = Field(default=True, description="Whether the Duffel Airways sandbox behaviour is active")
    allowed_payment_types: List[str] = Field(default_factory=lambda: ["balance", "card", "arc_bsp_cash"], description="Payment types accepted for orders")
    default_cabin_class: str = Field(default="economy", description="Cabin used when a search omits cabin_class")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Named policy windows for derived deadlines")
    today: str = Field(default="2026-06-01", description="Simulated current date used for every deadline computation")


class DeskEvent(BaseModel):
    """An append-only ledger entry proving a state advance landed."""

    event_id: str = Field(..., description="evt_* event id")
    order_id: Optional[str] = Field(default=None, description="Order the event concerns")
    offer_request_id: Optional[str] = Field(default=None, description="Offer request the event concerns")
    type: str = Field(..., description="Event type from the closed list of reproduced operations")
    origin: str = Field(default="desk", description="desk or airline")
    source_system: str = Field(default="duffel", description="duffel or airline_res_system")
    created_at: str = Field(..., description="When the event was recorded")
    payload_ref: Optional[str] = Field(default=None, description="Reference to the object the event describes")


class OrderDeadline(BaseModel):
    """A derived dated obligation for one order or offer."""

    deadline_id: str = Field(..., description="DDL-##### identifier")
    order_id: Optional[str] = Field(default=None, description="Order the deadline belongs to")
    entity_ref: Optional[str] = Field(default=None, description="The object carrying the clock")
    category: str = Field(..., description="Deadline category")
    obligation: str = Field(..., description="Human readable action required")
    basis_field: Optional[str] = Field(default=None, description="Field the clock is measured from")
    basis_at: Optional[str] = Field(default=None, description="Datetime the clock started")
    due_at: str = Field(..., description="Datetime the obligation is due")
    hours_remaining: float = Field(default=0.0, description="Hours until due_at; negative means overdue")
    status: str = Field(default="upcoming", description="upcoming, due_soon, overdue, met, missed, expired or stale")
    consequence: str = Field(default="", description="What happens if the deadline is missed")
    source: str = Field(default="", description="Documentation source for the obligation")


# ---------------------------------------------------------------------------
# seed builders
# ---------------------------------------------------------------------------

def _seed_places() -> Dict[str, Place]:
    """Build the airport and city reference places."""
    cities: Dict[str, dict] = {}
    for row in _AIRPORTS:
        city_code, country, city_name = row[4], row[5], row[3]
        cid = "cit_%s_%s" % (city_code.lower(), country.lower())
        if cid not in cities:
            cities[cid] = {
                "id": cid,
                "iata_code": city_code,
                "name": city_name,
                "country": country,
                "airports": [],
                "latitude": row[7],
                "longitude": row[8],
                "time_zone": row[6],
            }
        cities[cid]["airports"].append(AirportRef(
            id="arp_%s_%s" % (row[0].lower(), row[5].lower()),
            iata_code=row[0],
            icao_code=row[1],
            name=row[2],
            time_zone=row[6],
        ))

    places: Dict[str, Place] = {}
    for cid in sorted(cities):
        c = cities[cid]
        places[cid] = Place(
            id=c["id"],
            type="city",
            iata_code=c["iata_code"],
            iata_city_code=c["iata_code"],
            iata_country_code=c["country"],
            icao_code=None,
            name=c["name"],
            city_name=c["name"],
            time_zone=c["time_zone"],
            latitude=float(c["latitude"]),
            longitude=float(c["longitude"]),
            city=None,
            airports=list(c["airports"]),
        )

    for row in _AIRPORTS:
        pid = "arp_%s_%s" % (row[0].lower(), row[5].lower())
        cid = "cit_%s_%s" % (row[4].lower(), row[5].lower())
        places[pid] = Place(
            id=pid,
            type="airport",
            iata_code=row[0],
            iata_city_code=row[4],
            iata_country_code=row[5],
            icao_code=row[1],
            name=row[2],
            city_name=row[3],
            time_zone=row[6],
            latitude=float(row[7]),
            longitude=float(row[8]),
            city=CityRef(id=cid, iata_code=row[4], name=cities[cid]["name"]),
            airports=[],
        )
    return places


def _seed_reference_tables() -> Dict[str, List[Dict[str, str]]]:
    """Build the controlled vocabularies served by get_reference_data."""
    tables: Dict[str, List[Dict[str, str]]] = {}

    tables["supported_airlines"] = [
        {"id": a[2], "name": a[0], "iata_code": a[1], "notes": a[3]} for a in _AIRLINES
    ]

    tables["airports"] = [
        {
            "id": "arp_%s_%s" % (r[0].lower(), r[5].lower()),
            "iata_code": r[0],
            "icao_code": r[1],
            "name": r[2],
            "city_name": r[3],
            "iata_city_code": r[4],
            "iata_country_code": r[5],
            "time_zone": r[6],
        }
        for r in _AIRPORTS
    ]

    tables["cabin_classes"] = [
        {"id": "economy", "name": "Economy Basic", "description": "Lowest cabin, hand baggage only unless sold."},
        {"id": "premium_economy", "name": "Premium Economy", "description": "Extra legroom cabin."},
        {"id": "business", "name": "Business", "description": "Business cabin used in the Duffel change example."},
        {"id": "first", "name": "First", "description": "Highest cabin."},
    ]

    tables["passenger_types"] = [
        {"id": "adult", "description": "A passenger aged 18 or over."},
        {"id": "child", "description": "A passenger aged 2 to 17 travelling in a seat."},
        {"id": "infant_without_seat", "description": "A passenger under 2 travelling on an adult's lap."},
    ]

    tables["order_types"] = [
        {"id": "instant", "description": "Paid and ticketed at creation."},
        {"id": "hold", "description": "Deferred ticketing; awaiting_payment until paid."},
    ]

    tables["order_available_actions"] = [
        {"action": "cancel", "description": "You can cancel the order."},
        {"action": "change", "description": "You can change the order."},
    ]

    tables["airline_initiated_change_actions"] = [
        {"action": "accept", "description": "The change can be accepted programmatically."},
        {"action": "cancel", "description": "The order can be cancelled instead of accepted."},
        {"action": "change", "description": "The order can be rebooked instead of accepted."},
        {"action": "update", "description": "The update endpoint can be used to report the action taken."},
        {"action": "accepted", "description": "action_taken value recorded when the change is accepted."},
        {"action": "cancelled", "description": "action_taken value recorded when the order is cancelled."},
        {"action": "changed", "description": "action_taken value recorded when the order is rebooked."},
    ]

    tables["document_types"] = [
        {"type": "electronic_ticket", "meaning": "E-ticket issued per passenger (13-digit number).", "source": SRC_ORDERS},
        {"type": "electronic_miscellaneous_document_associated", "meaning": "EMD-A: flight-associated ancillary such as bags or seats.", "source": "https://duffel.com/docs/guides/adding-extra-bags"},
        {"type": "electronic_miscellaneous_document_standalone", "meaning": "EMD-S: non-flight service such as a change fee or lounge access.", "source": "https://support.travelport.com/webhelp/smartpoint1g1v/Content/Air/EMD/EMD.htm"},
    ]

    tables["refund_to"] = [
        {"value": "arc_bsp_cash", "description": "Refund settles through the IATA BSP cash process."},
        {"value": "balance", "description": "Refund returns to the managed-content balance."},
        {"value": "card", "description": "Refund returns to the card used."},
        {"value": "voucher", "description": "Refund is issued as a voucher."},
        {"value": "awaiting_payment", "description": "The order was never paid, so nothing is refunded."},
        {"value": "airline_credits", "description": "Refund is issued as airline credits."},
        {"value": "original_form_of_payment", "description": "Refund returns to the original form of payment."},
    ]

    tables["payment_types"] = [
        {"type": "balance", "description": "Managed-content balance held by the agency."},
        {"type": "arc_bsp_cash", "description": "IATA agent settling through its own airline relationships."},
        {"type": "card", "description": "Card payment; may require a 3-D Secure session."},
        {"type": "airline_credit", "description": "An issued airline credit applied as a payment method."},
    ]

    tables["baggage_types"] = [
        {"type": "checked", "description": "Checked bag allowance."},
        {"type": "carry_on", "description": "Cabin bag allowance."},
    ]

    tables["available_service_types"] = [
        {"type": "baggage", "supported": "true", "description": "The only available service currently supported is baggages."},
    ]

    tables["deadline_categories"] = [
        {"category": "offer_expiry", "basis_field": "offer.created_at", "offset": "+30 minutes",
         "consequence": "offer unusable; a new search is required", "source": SRC_OFFERS},
        {"category": "price_guarantee", "basis_field": "order.created_at", "offset": "+48 hours",
         "consequence": "price may change when the order is refreshed", "source": SRC_ORDERS},
        {"category": "payment_required_by", "basis_field": "order.created_at", "offset": "+7 days",
         "consequence": "airline releases the space; awaiting_payment set to false; a new order is required",
         "source": SRC_HOLD},
        {"category": "order_change_offer_expiry", "basis_field": "oco_.created_at", "offset": "+72 hours",
         "consequence": "ORDER_CHANGE_OFFER_EXPIRED; re-search the change", "source": SRC_CHANGES},
        {"category": "order_change_confirmation", "basis_field": "oce_.created_at", "offset": "+expires_at",
         "consequence": "ORDER_CHANGE_STALE; re-quote the change", "source": SRC_CHANGES},
        {"category": "order_cancellation_quote_expiry", "basis_field": "ore_.created_at", "offset": "+24 hours",
         "consequence": "CANCELLATION_QUOTE_EXPIRED; re-quote the cancellation", "source": SRC_CANCELLATIONS},
        {"category": "airline_initiated_change_response", "basis_field": "aic_.created_at", "offset": "+72 hours",
         "consequence": "compliance violation AIRLINE_INITIATED_CHANGE_UNRESOLVED", "source": SRC_AIC},
        {"category": "airline_credit_expiry", "basis_field": "credit issuance", "offset": "+12 months",
         "consequence": "credit expires and the value is lost", "source": SRC_CREDITS},
    ]

    tables["error_codes"] = [
        {"code": "offer_no_longer_available", "status": "422", "description": "Offer expired or already booked."},
        {"code": "unsupported_action", "status": "422", "description": "The airline or source does not support the action."},
        {"code": "order_cancellation_stale", "status": "409", "description": "Only the most recent cancellation quote can be confirmed."},
        {"code": "price_changed", "status": "422", "description": "Hold payment with an out-of-date price."},
        {"code": "schedule_changed", "status": "422", "description": "The itinerary changed between booking and payment."},
        {"code": "airline_error", "status": "422", "description": "The airline returned an error."},
        {"code": "order_not_found", "status": "404", "description": "No order with that id or booking reference."},
        {"code": "offer_request_not_found", "status": "404", "description": "No offer request with that id."},
        {"code": "change_offer_not_found", "status": "404", "description": "No order change offer with that id."},
        {"code": "order_not_changeable", "status": "409", "description": "change is not in available_actions."},
        {"code": "order_not_cancellable", "status": "409", "description": "cancel is not in available_actions."},
        {"code": "payment_deadline_passed", "status": "409", "description": "payment_required_by has passed."},
        {"code": "action_not_available", "status": "409", "description": "The requested action is not in available_actions."},
        {"code": "validation_error", "status": "400", "description": "The request body is not valid."},
        {"code": "invalid_filter", "status": "400", "description": "A supplied filter is not valid."},
    ]

    tables["identity_document_types"] = [
        {"type": "passport", "description": "Passport number."},
        {"type": "tax_id", "description": "Tax identifier."},
        {"type": "known_traveler_number", "description": "Known traveller number."},
        {"type": "passenger_redress_number", "description": "Passenger redress number."},
    ]

    tables["fare_types"] = [
        {"type": "contract_bulk", "description": "Contract bulk fare as returned in the offer passenger example."},
        {"type": "private", "description": "Airline specific private fare."},
        {"type": "published", "description": "Published fare."},
    ]

    tables["emd_types"] = [
        {"type": "EMD-A", "description": "Associated EMD (ASVC SSR) such as seats or bags, linked to the e-ticket coupon.",
         "rfic_required": "true"},
        {"type": "EMD-S", "description": "Standalone EMD (SVC segment) such as change fees or lounge access.",
         "rfic_required": "true"},
    ]

    tables["aircraft_equipment"] = [
        {"id": a[2], "name": a[1], "iata_code": a[0]} for a in _AIRCRAFT
    ]

    return tables


# ---------------------------------------------------------------------------
# state model
# ---------------------------------------------------------------------------

def _default_counters() -> Dict[str, int]:
    """Counters hold the next numeric suffix to issue for each id namespace."""
    return {
        "orq": 1, "off": 1, "sli": 1, "seg": 1, "ord": 1, "pas": 1,
        "ocr": 1, "oco": 1, "oce": 1, "ore": 1, "acd": 1, "aic": 1,
        "evt": 1, "ase": 1, "doc": 1,
    }


class AirlineOrderTicketingDeskState(BaseModel):
    """Complete state of the airline order and ticketing desk."""

    current_time: str = Field(default="2026-06-01T00:00:00Z", description="Current desk time as an ISO-8601 string")
    desk_profile: DeskProfile = Field(default_factory=DeskProfile, description="Account level configuration")
    counters: Dict[str, int] = Field(default_factory=_default_counters, description="Next numeric id suffix per namespace")
    places: Dict[str, Place] = Field(default_factory=_seed_places, description="Airport and city reference places")
    reference_tables: Dict[str, List[Dict[str, str]]] = Field(default_factory=_seed_reference_tables, description="Controlled vocabularies")
    offer_requests: Dict[str, OfferRequest] = Field(default_factory=dict, description="Offer requests keyed by orq_* id")
    offers: Dict[str, Offer] = Field(default_factory=dict, description="Offers keyed by off_* id")
    orders: Dict[str, Order] = Field(default_factory=dict, description="Orders keyed by ord_* id")
    order_change_requests: Dict[str, OrderChangeRequest] = Field(default_factory=dict, description="Change requests keyed by ocr_* id")
    order_change_offers: Dict[str, OrderChangeOffer] = Field(default_factory=dict, description="Change offers keyed by oco_* id")
    order_changes: Dict[str, OrderChange] = Field(default_factory=dict, description="Order changes keyed by oce_* id")
    order_cancellations: Dict[str, OrderCancellation] = Field(default_factory=dict, description="Cancellations keyed by ore_* id")
    airline_credits: Dict[str, AirlineCredit] = Field(default_factory=dict, description="Airline credits keyed by acd_* id")
    airline_initiated_changes: Dict[str, AirlineInitiatedChange] = Field(default_factory=dict, description="Schedule changes keyed by aic_* id")
    events: Dict[str, DeskEvent] = Field(default_factory=dict, description="Append-only desk event ledger keyed by evt_* id")


DATABASE_SCHEMA = [
    Airline, AirportRef, CityRef, Place, SeatInfo, BaggageItem, SegmentPassenger, Stop, Aircraft,
    Segment, ConditionRule, Conditions, Slice, LoyaltyAccount, IdentityDocument, OfferPassenger,
    TaxBreakdownItem, AvailableService, OrderService, IntendedPayment, IntendedService,
    PaymentRequirements, PrivateFare, Offer, OfferRequestSlice, OfferRequestPassenger, OfferRequest,
    OrderDocument, OrderPassenger, OrderPaymentStatus, AirlineCredit, OrderCancellation, Order,
    SliceRef, SliceAddSpec, ChangeRequestSlices, ChangeSlices, OrderChangeOffer, OrderChangeRequest,
    OrderChange, AirlineInitiatedChange, PolicyWindows, DeskProfile, DeskEvent, OrderDeadline,
    AirlineOrderTicketingDeskState,
]


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/desk_profile",
        "/places",
        "/reference_tables",
        "/offer_requests",
        "/offers",
        "/orders",
        "/order_change_requests",
        "/order_change_offers",
        "/order_changes",
        "/order_cancellations",
        "/airline_credits",
        "/airline_initiated_changes",
        "/events",
    ],
    "advance": [
        "/offer_requests",
        "/offers",
        "/orders",
        "/order_change_requests",
        "/order_change_offers",
        "/order_changes",
        "/order_cancellations",
        "/airline_credits",
        "/airline_initiated_changes",
        "/events",
    ],
    "protected": [
        "/desk_profile/organization_name",
        "/desk_profile/duffel_version",
        "/desk_profile/iata_agency_number",
        "/desk_profile/billing_currency",
        "/desk_profile/balance_amount",
        "/desk_profile/balance_currency",
        "/desk_profile/test_mode",
        "/desk_profile/allowed_payment_types",
        "/desk_profile/default_cabin_class",
        "/desk_profile/policy_windows",
        "/desk_profile/today",
        "/current_time",
        "/counters",
        "/orders/*/booking_reference",
        "/orders/*/created_at",
        "/offers/*/offer_request_id",
        "/offers/*/expires_at",
        "/offers/*/created_at",
    ],
    "collections": {
        "/offer_requests": {"key": "id", "counter": "/counters/orq", "counter_prefix": "orq_"},
        "/offers": {"key": "id", "counter": "/counters/off", "counter_prefix": "off_"},
        "/orders": {"key": "id", "counter": "/counters/ord", "counter_prefix": "ord_"},
        "/order_change_requests": {"key": "id", "counter": "/counters/ocr", "counter_prefix": "ocr_"},
        "/order_change_offers": {"key": "id", "counter": "/counters/oco", "counter_prefix": "oco_"},
        "/order_changes": {"key": "id", "counter": "/counters/oce", "counter_prefix": "oce_"},
        "/order_cancellations": {"key": "id", "counter": "/counters/ore", "counter_prefix": "ore_"},
        "/airline_credits": {"key": "id", "counter": "/counters/acd", "counter_prefix": "acd_"},
        "/airline_initiated_changes": {"key": "id", "counter": "/counters/aic", "counter_prefix": "aic_"},
        "/events": {"key": "event_id", "counter": "/counters/evt", "counter_prefix": "evt_"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for an authored state transition.

    Args:
        before: The state before the edit, as a plain dictionary.
        after: The state after the edit, as a plain dictionary.
        mode: Either "seed" or "advance".

    Raises:
        ValueError: When an authored link, identity or committed-history invariant is broken.
    """
    if mode not in ("seed", "advance"):
        raise ValueError("unknown authoring mode %r" % (mode,))
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("authoring states must be dictionaries")

    b = before
    a = after

    a_plans = a.get("offer_requests") or {}
    a_offers = a.get("offers") or {}
    a_orders = a.get("orders") or {}
    a_ocr = a.get("order_change_requests") or {}
    a_oco = a.get("order_change_offers") or {}
    a_oce = a.get("order_changes") or {}
    a_ore = a.get("order_cancellations") or {}
    a_acd = a.get("airline_credits") or {}
    a_aic = a.get("airline_initiated_changes") or {}

    b_orders = b.get("orders") or {}
    b_oce = b.get("order_changes") or {}
    b_ore = b.get("order_cancellations") or {}
    b_acd = b.get("airline_credits") or {}
    b_aic = b.get("airline_initiated_changes") or {}

    # -- link integrity ----------------------------------------------------
    for oid, offer in a_offers.items():
        if offer.get("offer_request_id") not in a_plans:
            raise ValueError("offer %s references a missing offer request" % (oid,))
    for oid, order in a_orders.items():
        off_id = order.get("offer_id")
        if off_id and off_id not in a_offers:
            raise ValueError("order %s references a missing offer %s" % (oid, off_id))
    for rid, req in a_ocr.items():
        if req.get("order_id") not in a_orders:
            raise ValueError("order change request %s references a missing order" % (rid,))
        for coid in req.get("order_change_offer_ids") or []:
            if coid not in a_oco:
                raise ValueError("order change request %s references a missing change offer %s" % (rid, coid))
    for coid, co in a_oco.items():
        if co.get("request_id") not in a_ocr:
            raise ValueError("order change offer %s references a missing change request" % (coid,))
        if co.get("order_id") not in a_orders:
            raise ValueError("order change offer %s references a missing order" % (coid,))
    for cid, change in a_oce.items():
        if change.get("order_id") not in a_orders:
            raise ValueError("order change %s references a missing order" % (cid,))
        sel = change.get("selected_order_change_offer_id")
        if sel and sel not in a_oco:
            raise ValueError("order change %s references a missing change offer %s" % (cid, sel))
    for cid, canc in a_ore.items():
        if canc.get("order_id") not in a_orders:
            raise ValueError("order cancellation %s references a missing order" % (cid,))
    for cid, credit in a_acd.items():
        if credit.get("order_id") and credit.get("order_id") not in a_orders:
            raise ValueError("airline credit %s references a missing order" % (cid,))
        if credit.get("order_cancellation_id") and credit.get("order_cancellation_id") not in a_ore:
            raise ValueError("airline credit %s references a missing cancellation" % (cid,))
    for cid, aic in a_aic.items():
        if aic.get("order_id") not in a_orders:
            raise ValueError("airline initiated change %s references a missing order" % (cid,))

    # -- single-use offers -------------------------------------------------
    used = {}
    for oid, order in sorted(a_orders.items()):
        off_id = order.get("offer_id")
        if not off_id:
            continue
        if off_id in used:
            raise ValueError("offer %s is consumed by both %s and %s" % (off_id, used[off_id], oid))
        used[off_id] = oid

    # -- conflicting identity copies ---------------------------------------
    for oid, offer in a_offers.items():
        old = (b.get("offers") or {}).get(oid)
        if old is None:
            continue
        for field in ("id", "offer_request_id", "expires_at", "created_at", "total_currency"):
            if old.get(field) != offer.get(field):
                raise ValueError("offer %s may not rewrite %s" % (oid, field))

    # -- committed history -------------------------------------------------
    for oid, order in b_orders.items():
        now = a_orders.get(oid)
        if now is None:
            raise ValueError("order %s may not be removed" % (oid,))
        if order.get("booking_reference") != now.get("booking_reference"):
            raise ValueError("order %s may not rewrite its booking reference" % (oid,))
        if order.get("cancelled_at") and not now.get("cancelled_at"):
            raise ValueError("order %s may not be un-cancelled" % (oid,))
        if len(now.get("documents") or []) < len(order.get("documents") or []):
            raise ValueError("order %s may not drop issued documents" % (oid,))
        if order.get("cancelled_at") and (now.get("available_actions") or []):
            raise ValueError("cancelled order %s must not expose available actions" % (oid,))

    for cid, canc in b_ore.items():
        now = a_ore.get(cid)
        if now is None:
            raise ValueError("order cancellation %s may not be removed" % (cid,))
        if canc.get("confirmed_at") and not now.get("confirmed_at"):
            raise ValueError("order cancellation %s may not be un-confirmed" % (cid,))

    for cid, change in b_oce.items():
        now = a_oce.get(cid)
        if now is None:
            raise ValueError("order change %s may not be removed" % (cid,))
        if change.get("confirmed_at") and not now.get("confirmed_at"):
            raise ValueError("order change %s may not be un-confirmed" % (cid,))

    for cid, credit in b_acd.items():
        now = a_acd.get(cid)
        if now is None:
            raise ValueError("airline credit %s may not be removed" % (cid,))
        if credit.get("credit_code") and not now.get("credit_code"):
            raise ValueError("airline credit %s may not lose its code" % (cid,))
        if credit.get("status") == "issued" and now.get("status") == "pending":
            raise ValueError("airline credit %s may not revert to pending" % (cid,))

    for cid, aic in b_aic.items():
        now = a_aic.get(cid)
        if now is None:
            raise ValueError("airline initiated change %s may not be removed" % (cid,))
        if aic.get("action_taken") and not now.get("action_taken"):
            raise ValueError("airline initiated change %s may not be unresolved" % (cid,))

    # -- domain effects ----------------------------------------------------
    for cid, credit in a_acd.items():
        if (credit.get("status") or "pending") == "pending" and credit.get("credit_code"):
            raise ValueError("pending airline credit %s must not carry a credit code" % (cid,))

    for oid, order in a_orders.items():
        if order.get("type") == "hold" and (order.get("payment_status") or {}).get("awaiting_payment"):
            if order.get("documents"):
                raise ValueError("unpaid hold order %s must not carry documents" % (oid,))

    for cid, canc in a_ore.items():
        if canc.get("confirmed_at") and canc.get("refund_to") == "airline_credits":
            codes = [c.get("credit_code") for c in (canc.get("airline_credits") or [])]
            if not codes or any(not code for code in codes):
                raise ValueError("confirmed credit refund %s must carry credit codes" % (cid,))


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class AirlineOrderTicketingDesk:
    """Airline-retailing order and ticketing desk for one travel agency account."""

    def __init__(self, config: dict):
        """Initialise the desk; all state lives in self.config."""
        self.config = AirlineOrderTicketingDeskState(**config)

    # -- private helpers ---------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> str:
        return self.config.desk_profile.today

    def _windows(self) -> PolicyWindows:
        return self.config.desk_profile.policy_windows

    def _new_id(self, prefix: str) -> str:
        n = int(self.config.counters.get(prefix, 1))
        self.config.counters[prefix] = n + 1
        return "%s_%05d" % (prefix, n)

    def _error(self, code, etype, duffel_code, message, source, details=None):
        return {
            "error": {
                "code": code,
                "type": etype,
                "duffel_code": duffel_code,
                "message": message,
                "source": source,
                "details": details or {},
            }
        }

    def _event(self, event_type, order_id=None, offer_request_id=None, payload_ref=None,
               origin="desk", source_system="duffel"):
        eid = self._new_id("evt")
        self.config.events[eid] = DeskEvent(
            event_id=eid,
            order_id=order_id,
            offer_request_id=offer_request_id,
            type=event_type,
            origin=origin,
            source_system=source_system,
            created_at=self._now(),
            payload_ref=payload_ref,
        )
        return eid

    def _add_hours(self, iso: str, hours: int) -> str:
        return _fmt_dt(_parse_dt(iso) + timedelta(hours=hours))

    def _add_minutes(self, iso: str, minutes: int) -> str:
        return _fmt_dt(_parse_dt(iso) + timedelta(minutes=minutes))

    def _add_days(self, iso: str, days: int) -> str:
        return _fmt_dt(_parse_dt(iso) + timedelta(days=days))

    def _is_past(self, iso: Optional[str]) -> bool:
        if not iso:
            return False
        return _parse_dt(iso) <= _parse_dt(self._now())

    def _hours_until(self, iso: str) -> float:
        delta = _parse_dt(iso) - _parse_dt(self._now())
        return round(delta.total_seconds() / 3600.0, 1)

    def _find_place(self, code) -> Optional[Place]:
        target = str(code or "").upper()
        if not target:
            return None
        fallback = None
        for pid in sorted(self.config.places):
            place = self.config.places[pid]
            if str(place.iata_code).upper() != target:
                continue
            if place.type == "airport":
                return place
            if fallback is None:
                fallback = place
        return fallback

    def _as_endpoint(self, place: Place) -> Place:
        data = place.model_dump()
        data["airports"] = []
        return Place(**data)

    def _airline(self, index: int) -> Airline:
        entry = _AIRLINES[index % len(_AIRLINES)]
        return Airline(id=entry[2], name=entry[0], iata_code=entry[1])

    def _normalise_private_fares(self, raw) -> List[PrivateFare]:
        if raw is None:
            return []
        if isinstance(raw, dict):
            items = [raw] if raw else []
        elif isinstance(raw, list):
            items = [item for item in raw if isinstance(item, dict)]
        else:
            return []
        out = []
        for item in items:
            out.append(PrivateFare(
                type=item.get("type"),
                corporate_code=item.get("corporate_code"),
                tour_code=item.get("tour_code"),
                tracking_reference=item.get("tracking_reference"),
            ))
        return out

    def _marketing_cabin(self, cabin: str) -> str:
        return _CABIN_MARKETING.get(cabin, "Economy Basic")

    def _build_segment(self, origin, destination, departing, airline, cabin, pas_ids, seq):
        arriving = departing + timedelta(hours=2, minutes=30)
        ac = _AIRCRAFT[seq % len(_AIRCRAFT)]
        distance = None
        if origin.latitude is not None and destination.latitude is not None:
            distance = "%.1f" % _haversine_km(
                origin.latitude, origin.longitude, destination.latitude, destination.longitude)
        flight = str(1000 + (seq % 8000))
        segment_passengers = []
        for pid in pas_ids:
            segment_passengers.append(SegmentPassenger(
                passenger_id=pid,
                cabin_class=cabin,
                cabin_class_marketing_name=self._marketing_cabin(cabin),
                fare_basis_code="OXZ%dRO" % (seq % 10),
                baggages=[BaggageItem(type="checked", quantity=1)],
                seat=None,
            ))
        return Segment(
            id=self._new_id("seg"),
            origin=self._as_endpoint(origin),
            destination=self._as_endpoint(destination),
            origin_terminal="1",
            destination_terminal="2",
            departing_at=_fmt_dt(departing).replace("Z", ""),
            arriving_at=_fmt_dt(arriving).replace("Z", ""),
            departure_datetime=_fmt_dt(departing).replace("Z", ""),
            arrival_datetime=_fmt_dt(arriving).replace("Z", ""),
            duration="PT02H30M",
            distance=distance,
            marketing_carrier=airline,
            operating_carrier=airline,
            marketing_carrier_flight_number=flight,
            operating_carrier_flight_number=flight,
            aircraft=Aircraft(id=ac[2], name=ac[1], iata_code=ac[0]),
            stops=[],
            passengers=segment_passengers,
        )

    def _pick_intermediate(self, origin: Place, destination: Place) -> Optional[Place]:
        for code in _INTERMEDIATE_HUBS:
            candidate = self._find_place(code)
            if candidate is None:
                continue
            if candidate.iata_code in (origin.iata_code, destination.iata_code):
                continue
            return candidate
        return None

    def _build_slice(self, origin, destination, departure_date, cabin, airline, pas_ids,
                     connections, seq, currency):
        points = [origin]
        if connections > 0:
            middle = self._pick_intermediate(origin, destination)
            if middle is not None:
                points.append(middle)
        points.append(destination)

        base = datetime.fromisoformat("%sT10:00:00" % departure_date).replace(tzinfo=timezone.utc)
        segments = []
        for k in range(len(points) - 1):
            segments.append(self._build_segment(
                points[k], points[k + 1],
                base + timedelta(hours=2 * k, minutes=30 * k),
                airline, cabin, pas_ids, seq + k))

        change_rule = ConditionRule(allowed=True, penalty_amount="25.00", penalty_currency=currency)
        return Slice(
            id=self._new_id("sli"),
            origin=self._as_endpoint(points[0]),
            origin_type=points[0].type,
            destination=self._as_endpoint(points[-1]),
            destination_type=points[-1].type,
            duration=_duration_str(150 * len(segments)),
            fare_brand_name=_FARE_BRAND.get(cabin, "Basic"),
            conditions=Conditions(change_before_departure=change_rule, refund_before_departure=None),
            segments=segments,
        )

    def _clone_slice(self, source: Slice) -> Slice:
        new_segments = []
        for segment in source.segments:
            data = segment.model_dump()
            data["id"] = self._new_id("seg")
            new_segments.append(Segment(**data))
        data = source.model_dump()
        data["id"] = self._new_id("sli")
        data["segments"] = new_segments
        return Slice(**data)

    def _reschedule_slices(self, slices: List[Slice], hours: int) -> List[Slice]:
        """Clone slices with fresh ids and every segment time shifted by whole hours."""
        out: List[Slice] = []
        for source in slices:
            new_segments = []
            for segment in source.segments:
                data = segment.model_dump()
                data["id"] = self._new_id("seg")
                data["departing_at"] = _shift_local(segment.departing_at, hours)
                data["arriving_at"] = _shift_local(segment.arriving_at, hours)
                if segment.departure_datetime:
                    data["departure_datetime"] = _shift_local(segment.departure_datetime, hours)
                if segment.arrival_datetime:
                    data["arrival_datetime"] = _shift_local(segment.arrival_datetime, hours)
                new_segments.append(Segment(**data))
            data = source.model_dump()
            data["id"] = self._new_id("sli")
            data["segments"] = new_segments
            out.append(Slice(**data))
        return out

    def _offer_booked(self, offer: Offer) -> bool:
        for oid in sorted(self.config.orders):
            if self.config.orders[oid].offer_id == offer.id:
                return True
        return False

    def _offer_blocked(self, offer: Offer):
        if offer.partial:
            return self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                               "Offer %s is partial and cannot be booked directly." % offer.id,
                               SRC_OFFERS, {"offer_id": offer.id})
        if self._is_past(offer.expires_at):
            return self._error(422, "OFFER_EXPIRED", "offer_no_longer_available",
                               "Offer %s expired at %s and can no longer be used to create an order."
                               % (offer.id, offer.expires_at),
                               SRC_OFFERS, {"offer_id": offer.id, "expires_at": offer.expires_at})
        if self._offer_booked(offer):
            return self._error(422, "OFFER_EXPIRED", "offer_no_longer_available",
                               "Offer %s has already been used to create an order."
                               % (offer.id,),
                               SRC_OFFERS, {"offer_id": offer.id})
        return None

    @staticmethod
    def _actions_from_conditions(conditions: Conditions) -> List[str]:
        actions = []
        if conditions is None:
            return actions
        if conditions.refund_before_departure is not None:
            actions.append("cancel")
        if conditions.change_before_departure is not None:
            actions.append("change")
        return actions

    def _effective_awaiting(self, order: Order) -> bool:
        if order.type != "hold" or not order.payment_status.awaiting_payment:
            return False
        deadline = order.payment_status.payment_required_by
        if deadline and self._is_past(deadline):
            return False
        return True

    def _order_public(self, order: Order) -> dict:
        data = order.model_dump()
        payment_status = dict(data.get("payment_status") or {})
        payment_status["awaiting_payment"] = self._effective_awaiting(order)
        data["payment_status"] = payment_status
        return data

    def _issue_tickets(self, order: Order, count_per_passenger: int = 1) -> List[OrderDocument]:
        documents = []
        for _passenger in order.passengers:
            for _ in range(count_per_passenger):
                seq = self.config.counters.get("doc", 1)
                self.config.counters["doc"] = seq + 1
                documents.append(OrderDocument(
                    unique_identifier="123-%010d" % (1000000000 + seq),
                    type="electronic_ticket",
                ))
        return documents

    def _resolve_services(self, offer: Offer, services):
        """Return (order_services, total, error)."""
        out: List[OrderService] = []
        total = Decimal("0.00")
        if services is None:
            return out, total, None
        if not isinstance(services, list):
            return None, None, self._error(400, "VALIDATION_ERROR", "validation_error",
                                           "services must be a list of {id, quantity} objects.",
                                           SRC_ORDERS, {"services": services})
        for item in services:
            if not isinstance(item, dict):
                return None, None, self._error(400, "VALIDATION_ERROR", "validation_error",
                                               "Each service must be an object with an id and a quantity.",
                                               SRC_ORDERS, {"service": item})
            sid = item.get("id")
            quantity = item.get("quantity", 1)
            if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
                return None, None, self._error(400, "VALIDATION_ERROR", "validation_error",
                                               "Service quantity must be a positive integer.",
                                               SRC_ORDERS, {"service_id": sid, "quantity": quantity})
            matched = None
            for candidate in offer.available_services:
                if candidate.id == sid:
                    matched = candidate
                    break
            if matched is None:
                return None, None, self._error(422, "UNKNOWN_SERVICE", "unsupported_action",
                                               "Service %s is not available on offer %s." % (sid, offer.id),
                                               SRC_OFFERS, {"service_id": sid, "offer_id": offer.id})
            if quantity > matched.maximum_quantity:
                return None, None, self._error(422, "SERVICE_QUANTITY_EXCEEDED", "unsupported_action",
                                               "Requested quantity %d exceeds the maximum_quantity %d for service %s."
                                               % (quantity, matched.maximum_quantity, sid),
                                               SRC_ORDERS, {"service_id": sid,
                                                            "maximum_quantity": matched.maximum_quantity,
                                                            "requested_quantity": quantity})
            unit = Decimal(str(matched.total_amount))
            out.append(OrderService(
                id=matched.id,
                type=matched.type,
                quantity=quantity,
                total_amount=_money(unit * quantity),
                total_currency=matched.total_currency,
                segment_ids=list(matched.segment_ids),
                passenger_ids=list(matched.passenger_ids),
                metadata=dict(matched.metadata),
            ))
            total += unit * quantity
        return out, total, None

    def _validate_payments(self, offer: Offer, payments, expected_total: Decimal, allowed_airline_credit_ids):
        """Return (credit_ids_to_redeem, error)."""
        if not isinstance(payments, list) or not payments:
            return None, self._error(400, "VALIDATION_ERROR", "validation_error",
                                     "At least one payment element is required for an instant order.",
                                     SRC_ORDERS, {"payments": payments})
        currency = offer.total_currency
        submitted = Decimal("0.00")
        redeem = []
        for payment in payments:
            if not isinstance(payment, dict):
                return None, self._error(400, "VALIDATION_ERROR", "validation_error",
                                         "Each payment must be an object.", SRC_ORDERS, {"payment": payment})
            ptype = payment.get("type")
            amount = payment.get("amount")
            pcur = payment.get("currency")
            try:
                pdec = Decimal(str(amount))
            except Exception:
                return None, self._error(400, "VALIDATION_ERROR", "validation_error",
                                         "Payment amount must be a decimal value.",
                                         SRC_ORDERS, {"amount": amount})
            if pcur != currency:
                return None, self._error(422, "PAYMENT_AMOUNT_MISMATCH", "validation_error",
                                         "Payment currency %s does not match the offer currency %s."
                                         % (pcur, currency),
                                         SRC_ORDERS, {"currency": pcur, "expected_currency": currency})
            if ptype == "airline_credit":
                credit_id = payment.get("airline_credit_id")
                credit = self.config.airline_credits.get(str(credit_id))
                if credit is None:
                    return None, self._error(422, "UNKNOWN_SERVICE", "unsupported_action",
                                             "Airline credit %s does not exist." % (credit_id,),
                                             SRC_CREDITS, {"airline_credit_id": credit_id})
                if credit.id not in allowed_airline_credit_ids:
                    return None, self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                                             "Airline credit %s cannot be applied to offer %s."
                                             % (credit.id, offer.id),
                                             SRC_CREDITS, {"airline_credit_id": credit.id, "offer_id": offer.id})
                if credit.status != "issued":
                    return None, self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                                             "Airline credit %s is %s and cannot be spent."
                                             % (credit.id, credit.status or "pending"),
                                             SRC_CREDITS, {"airline_credit_id": credit.id, "status": credit.status})
                if credit.credit_currency != currency:
                    return None, self._error(422, "PAYMENT_AMOUNT_MISMATCH", "validation_error",
                                             "Airline credit %s is in %s, not %s."
                                             % (credit.id, credit.credit_currency, currency),
                                             SRC_CREDITS, {"airline_credit_id": credit.id})
                if Decimal(str(credit.credit_amount)) < pdec:
                    return None, self._error(422, "PAYMENT_AMOUNT_MISMATCH", "validation_error",
                                             "Airline credit %s holds %s %s, less than the %s applied."
                                             % (credit.id, credit.credit_amount, credit.credit_currency, amount),
                                             SRC_CREDITS, {"airline_credit_id": credit.id})
                redeem.append(credit.id)
            else:
                if ptype not in self.config.desk_profile.allowed_payment_types:
                    return None, self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                                             "Payment type %s is not permitted for this account." % (ptype,),
                                             SRC_ORDERS, {"type": ptype,
                                                          "allowed_payment_types": list(self.config.desk_profile.allowed_payment_types)})
                if ptype == "arc_bsp_cash" and not self.config.desk_profile.iata_agency_number:
                    return None, self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                                             "arc_bsp_cash payments require an IATA agency number on the desk profile.",
                                             SRC_ORDERS, {"type": ptype})
                if ptype == "balance":
                    if Decimal(str(self.config.desk_profile.balance_amount)) < pdec:
                        return None, self._error(422, "INSUFFICIENT_BALANCE", "validation_error",
                                                 "Balance %s %s is not enough to cover a %s payment."
                                                 % (self.config.desk_profile.balance_amount,
                                                    self.config.desk_profile.balance_currency, amount),
                                                 SRC_ORDERS, {"balance_amount": self.config.desk_profile.balance_amount,
                                                              "requested_amount": amount})
            submitted += pdec

        if submitted != expected_total:
            return None, self._error(422, "PAYMENT_AMOUNT_MISMATCH", "validation_error",
                                     "Payment total %s %s does not match the order total %s %s."
                                     % (_money(submitted), currency, _money(expected_total), currency),
                                     SRC_ORDERS, {"submitted_amount": _money(submitted),
                                                  "expected_amount": _money(expected_total),
                                                  "currency": currency})
        return redeem, None

    # -- deadline machinery ------------------------------------------------

    def _deadline_rows(self, order_ids: Optional[List[str]] = None) -> List[dict]:
        rows = []
        if order_ids is None:
            for oid in sorted(self.config.offers):
                offer = self.config.offers[oid]
                if self._offer_booked(offer):
                    continue
                rows.append({
                    "order_id": None,
                    "entity_ref": offer.id,
                    "category": "offer_expiry",
                    "obligation": "Book or discard the offer before it expires",
                    "basis_field": "offer.expires_at",
                    "basis_at": offer.created_at,
                    "due_at": offer.expires_at,
                    "consequence": "offer unusable; a new search is required",
                    "source": SRC_OFFERS,
                })

        ids = order_ids if order_ids is not None else sorted(self.config.orders)
        for oid in ids:
            order = self.config.orders.get(oid)
            if order is None:
                continue
            ps = order.payment_status
            if order.type == "hold" and ps.awaiting_payment and ps.payment_required_by:
                rows.append({
                    "order_id": oid,
                    "entity_ref": oid,
                    "category": "payment_required_by",
                    "obligation": "Pay hold order before the airline releases the space",
                    "basis_field": "payment_status.payment_required_by",
                    "basis_at": ps.payment_required_by,
                    "due_at": ps.payment_required_by,
                    "consequence": "airline releases the space; awaiting_payment set to false; a new order is required",
                    "source": SRC_HOLD,
                })
            if ps.price_guarantee_expires_at:
                rows.append({
                    "order_id": oid,
                    "entity_ref": oid,
                    "category": "price_guarantee",
                    "obligation": "Refresh the order before the price guarantee lapses",
                    "basis_field": "payment_status.price_guarantee_expires_at",
                    "basis_at": order.created_at,
                    "due_at": ps.price_guarantee_expires_at,
                    "consequence": "price may change when the order is refreshed",
                    "source": SRC_ORDERS,
                })
            for cid in sorted(self.config.order_cancellations):
                canc = self.config.order_cancellations[cid]
                if canc.order_id != oid or canc.confirmed_at is not None or not canc.expires_at:
                    continue
                rows.append({
                    "order_id": oid,
                    "entity_ref": canc.id,
                    "category": "order_cancellation_quote_expiry",
                    "obligation": "Confirm or discard cancellation quote",
                    "basis_field": "ore_.created_at",
                    "basis_at": canc.created_at,
                    "due_at": canc.expires_at,
                    "consequence": "CANCELLATION_QUOTE_EXPIRED; a fresh quote must be requested",
                    "source": SRC_CANCELLATIONS,
                })
            for chid in sorted(self.config.order_changes):
                change = self.config.order_changes[chid]
                if change.order_id != oid or change.confirmed_at is not None:
                    continue
                rows.append({
                    "order_id": oid,
                    "entity_ref": change.id,
                    "category": "order_change_confirmation",
                    "obligation": "Confirm the pending order change",
                    "basis_field": "oce_.expires_at",
                    "basis_at": change.created_at,
                    "due_at": change.expires_at,
                    "consequence": "ORDER_CHANGE_STALE; the change must be re-quoted",
                    "source": SRC_CHANGES,
                })
            for coid in sorted(self.config.order_change_offers):
                co = self.config.order_change_offers[coid]
                if co.order_id != oid or co.order_change_id is not None:
                    continue
                rows.append({
                    "order_id": oid,
                    "entity_ref": co.id,
                    "category": "order_change_offer_expiry",
                    "obligation": "Reserve the selected change offer before it lapses",
                    "basis_field": "oco_.created_at",
                    "basis_at": co.created_at,
                    "due_at": co.expires_at,
                    "consequence": "ORDER_CHANGE_OFFER_EXPIRED; re-search the change",
                    "source": SRC_CHANGES,
                })
            for aid in sorted(self.config.airline_initiated_changes):
                aic = self.config.airline_initiated_changes[aid]
                if aic.order_id != oid or aic.action_taken is not None:
                    continue
                if not ("accept" in aic.available_actions or "update" in aic.available_actions):
                    continue
                due = self._add_hours(aic.created_at, self._windows().airline_initiated_change_response_hours)
                rows.append({
                    "order_id": oid,
                    "entity_ref": aic.id,
                    "category": "airline_initiated_change_response",
                    "obligation": "Accept or resolve airline schedule change",
                    "basis_field": "aic_.created_at",
                    "basis_at": aic.created_at,
                    "due_at": due,
                    "consequence": "compliance violation AIRLINE_INITIATED_CHANGE_UNRESOLVED",
                    "source": SRC_AIC,
                })
            for crid in sorted(self.config.airline_credits):
                credit = self.config.airline_credits[crid]
                if credit.order_id != oid or credit.status != "issued" or not credit.expires_at:
                    continue
                rows.append({
                    "order_id": oid,
                    "entity_ref": credit.id,
                    "category": "airline_credit_expiry",
                    "obligation": "Redeem the airline credit before it expires",
                    "basis_field": "airline_credits.expires_at",
                    "basis_at": credit.expires_at,
                    "due_at": "%sT00:00:00Z" % credit.expires_at,
                    "consequence": "credit expires and the value is lost",
                    "source": SRC_CREDITS,
                })
        return rows

    @staticmethod
    def _deadline_status(hours: float) -> str:
        if hours < 0:
            return "overdue"
        if hours <= 24:
            return "due_soon"
        return "upcoming"

    def _ordered_deadlines(self, rows: List[dict]) -> List[OrderDeadline]:
        rows = sorted(rows, key=lambda r: (str(r["due_at"]), r["category"], str(r["entity_ref"])))
        out = []
        for index, row in enumerate(rows, start=1):
            hours = self._hours_until(row["due_at"])
            out.append(OrderDeadline(
                deadline_id="DDL-%05d" % index,
                order_id=row["order_id"],
                entity_ref=row["entity_ref"],
                category=row["category"],
                obligation=row["obligation"],
                basis_field=row["basis_field"],
                basis_at=row["basis_at"],
                due_at=row["due_at"],
                hours_remaining=hours,
                status=self._deadline_status(hours),
                consequence=row["consequence"],
                source=row["source"],
            ))
        return out

    def _find_order(self, order_id) -> Optional[Order]:
        if order_id is None:
            return None
        return self.config.orders.get(str(order_id))

    # -- reference and desk reads -----------------------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Return the travel agency account configuration, policy windows and simulated date.

        Returns:
            Dictionary with organisation fields, billing, payment permissions, policy_windows and today.
        """
        profile = self.config.desk_profile
        return {
            "organization_name": profile.organization_name,
            "duffel_version": profile.duffel_version,
            "iata_agency_number": profile.iata_agency_number,
            "billing_currency": profile.billing_currency,
            "balance_amount": profile.balance_amount,
            "balance_currency": profile.balance_currency,
            "test_mode": profile.test_mode,
            "default_cabin_class": profile.default_cabin_class,
            "allowed_payment_types": list(profile.allowed_payment_types),
            "policy_windows": profile.policy_windows.model_dump(),
            "today": profile.today,
        }

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None, limit: int = 50) -> dict:
        """Return controlled vocabulary rows used to build requests and interpret refusals.

        Args:
            table: Lookup table name; null returns an index of all tables.
            query: Case-insensitive substring filter applied to row values.
            limit: Maximum number of rows returned.

        Returns:
            Dictionary with the table name, the row count and the matching rows.
        """
        size = limit if isinstance(limit, int) and limit > 0 else 50
        tables = self.config.reference_tables
        if table is None:
            index = [{"table": name, "total_results": len(tables[name])} for name in sorted(tables)]
            return {"table": None, "total_results": len(index), "items": index[:size]}
        if table not in tables:
            valid_tables = ", ".join(sorted(str(name) for name in tables))
            return self._error(400, "UNKNOWN_TABLE", "validation_error",
                               "No reference table named '%s' exists. Valid tables: %s."
                               % (table, valid_tables),
                               "https://duffel.com/docs/api/overview/welcome", {"table": table})
        rows = tables[table]
        items = rows
        if query:
            needle = str(query).lower()
            items = [row for row in rows if any(needle in str(value).lower() for value in row.values())]
        return {"table": table, "total_results": len(rows), "items": [dict(row) for row in items[:size]]}

    @tool
    def search_places(self, query: Optional[str] = None, limit: int = 20) -> dict:
        """Search the shipped airport and city reference table for valid IATA codes.

        Args:
            query: IATA code, city name or airport name to match.
            limit: Maximum number of places returned.

        Returns:
            Dictionary with the matching places, airports first and cities afterwards.
        """
        if query is None or not str(query).strip():
            return self._error(400, "INVALID_FILTER", "invalid_filter", "query must not be empty.",
                               SRC_OFFERS, {"query": query})
        needle = str(query).strip().lower()
        size = limit if isinstance(limit, int) and limit > 0 else 20

        airports = []
        cities = []
        for pid in sorted(self.config.places):
            place = self.config.places[pid]
            if place.type == "city":
                if needle in str(place.iata_code).lower() or needle in str(place.name).lower():
                    cities.append(place)
                continue
            haystack = [place.iata_code, place.icao_code or "", place.name,
                        place.city_name or "", place.iata_city_code or ""]
            if any(needle in str(value).lower() for value in haystack):
                airports.append(place)

        out = []
        for place in airports + cities:
            row = {
                "id": place.id,
                "type": place.type,
                "iata_code": place.iata_code,
                "iata_city_code": place.iata_city_code,
                "iata_country_code": place.iata_country_code,
                "icao_code": place.icao_code,
                "name": place.name,
                "city_name": place.city_name,
                "time_zone": place.time_zone,
                "latitude": place.latitude,
                "longitude": place.longitude,
            }
            if place.type == "city":
                row["airports"] = [ref.model_dump() for ref in place.airports]
            out.append(row)
        return {"places": out[:size]}

    # -- offer workflow ----------------------------------------------------

    def _build_offer(self, request: OfferRequest, index: int, pas_ids, cabin_class, currency,
                     seq_base, private_fares):
        airline = self._airline(seq_base + index)
        passengers = []
        for pid in pas_ids:
            passengers.append(OfferPassenger(id=pid, type="adult", fare_type="contract_bulk"))

        connections = index % 2
        slices = []
        for slice_index, spec in enumerate(request.slices):
            origin = self._find_place(spec.origin)
            destination = self._find_place(spec.destination)
            slices.append(self._build_slice(
                origin, destination, spec.departure_date, cabin_class, airline, pas_ids,
                connections, seq_base * 10 + slice_index * 3 + index, currency))

        multiplier = _CABIN_MULTIPLIER.get(cabin_class, Decimal("1.0"))
        factor = Decimal("1") + Decimal("0.15") * index
        base = (Decimal("100") * multiplier * Decimal(len(pas_ids)) * Decimal(len(slices)) * factor)
        base = _dec(base)
        tax = _dec(base * Decimal("0.2"))
        total = _dec(base + tax)

        refund_allowed = (index % 2 == 0)
        conditions = Conditions(
            change_before_departure=ConditionRule(allowed=True, penalty_amount="25.00", penalty_currency=currency),
            refund_before_departure=ConditionRule(
                allowed=refund_allowed,
                penalty_amount="50.00" if refund_allowed else None,
                penalty_currency=currency if refund_allowed else None),
        )

        instant = (index % 2 == 1)
        window = self._windows()
        now = self._now()
        if instant:
            guarantee = self._add_minutes(now, window.offer_expiry_minutes)
            required_by = self._add_minutes(now, window.offer_expiry_minutes)
        else:
            guarantee = self._add_hours(now, window.price_guarantee_default_hours)
            required_by = self._add_days(now, window.hold_payment_default_days)

        offer_id = self._new_id("off")
        first_segment_id = slices[0].segments[0].id if slices else ""
        service = AvailableService(
            id=self._new_id("ase"),
            type="baggage",
            total_amount="15.00" if index == 0 else "35.00",
            total_currency=currency,
            maximum_quantity=2,
            segment_ids=[first_segment_id],
            passenger_ids=[pas_ids[0]] if pas_ids else [],
            metadata={"maximum_weight_kg": "23", "maximum_height_cm": "90", "maximum_length_cm": "75"},
        )

        credits = []
        for cid in sorted(self.config.airline_credits):
            credit = self.config.airline_credits[cid]
            if credit.status == "issued" and credit.credit_currency == currency:
                credits.append(credit.id)

        offer = Offer(
            id=offer_id,
            offer_request_id=request.id,
            owner=airline,
            base_amount=_money(base),
            base_currency=currency,
            tax_amount=_money(tax),
            tax_currency=currency,
            total_amount=_money(total),
            total_currency=currency,
            tax_breakdown=[TaxBreakdownItem(
                code=slices[0].origin.iata_country_code or "GB",
                amount=_money(tax),
                currency=currency,
                description="Air passenger duty and carrier surcharges preview.",
                carrier_imposed=False)],
            total_emissions_kg="460",
            expires_at=self._add_minutes(now, window.offer_expiry_minutes),
            created_at=now,
            updated_at=now,
            live_mode=False,
            partial=False,
            slices=slices,
            conditions=conditions,
            payment_requirements=PaymentRequirements(
                requires_instant_payment=instant,
                price_guarantee_expires_at=guarantee,
                payment_required_by=required_by,
            ),
            passengers=passengers,
            available_services=[service],
            available_airline_credit_ids=credits,
            intended_payment_methods=[],
            intended_services=[],
            passenger_identity_documents_required=(index % 2 == 1),
            supported_passenger_identity_document_types=["passport"],
            supported_loyalty_programmes=[airline.iata_code],
            private_fares=list(private_fares),
            comparison_key=None,
        )
        self.config.offers[offer.id] = offer
        return offer

    def _offer_summary(self, offer: Offer) -> dict:
        return {
            "id": offer.id,
            "expires_at": offer.expires_at,
            "total_amount": offer.total_amount,
            "total_currency": offer.total_currency,
            "base_amount": offer.base_amount,
            "tax_amount": offer.tax_amount,
            "owner": offer.owner.model_dump(),
            "slices": [sl.model_dump() for sl in offer.slices],
        }

    @tool
    def create_offer_request(self, slices: Optional[List[dict]] = None, passengers: Optional[List[dict]] = None,
                             cabin_class: Optional[str] = None, max_connections: int = 1,
                             private_fares: Optional[dict] = None, return_offers: bool = True) -> dict:
        """Search a range of airlines and obtain offer ids plus passenger ids for booking.

        Args:
            slices: Search slices as {origin, destination, departure_date}, between 1 and 6.
            passengers: Passengers as {type} for adults and children or {age} for under-18s, between 1 and 9.
            cabin_class: Cabin class; defaults to the desk profile default when omitted.
            max_connections: Maximum connections allowed in returned offers.
            private_fares: Corporate or tour private fare codes for the search.
            return_offers: Whether offers are produced and embedded in the response.

        Returns:
            Dictionary with the offer request, its generated pas_* ids and its offer summaries.
        """
        if not isinstance(slices, list) or not slices:
            return self._error(400, "INVALID_FILTER", "invalid_filter",
                               "slices must be a non-empty list of {origin, destination, departure_date} objects.",
                               SRC_OFFERS, {"slices": slices})
        if len(slices) > 6:
            return self._error(400, "INVALID_FILTER", "invalid_filter",
                               "An offer request supports at most 6 slices.",
                               SRC_OFFERS, {"slices": len(slices)})
        if not isinstance(max_connections, int) or isinstance(max_connections, bool) or max_connections < 0:
            return self._error(400, "INVALID_FILTER", "invalid_filter",
                               "max_connections must be a non-negative integer.",
                               SRC_OFFERS, {"max_connections": max_connections})

        normalised_slices = []
        for item in slices:
            if not isinstance(item, dict):
                return self._error(400, "INVALID_FILTER", "invalid_filter",
                                   "Each slice must be an object with origin, destination and departure_date.",
                                   SRC_OFFERS, {"slice": item})
            origin = item.get("origin")
            destination = item.get("destination")
            departure_date = item.get("departure_date")
            if not origin or not destination or not departure_date:
                return self._error(400, "INVALID_FILTER", "invalid_filter",
                                   "Each slice requires origin, destination and departure_date.",
                                   SRC_OFFERS, {"slice": item})
            if self._find_place(origin) is None:
                return self._error(400, "UNKNOWN_PLACE", "validation_error",
                                   "The IATA code %s is not a known airport or city." % (origin,),
                                   SRC_OFFERS, {"origin": origin})
            if self._find_place(destination) is None:
                return self._error(400, "UNKNOWN_PLACE", "validation_error",
                                   "The IATA code %s is not a known airport or city." % (destination,),
                                   SRC_OFFERS, {"destination": destination})
            try:
                departure = date.fromisoformat(str(departure_date))
            except Exception:
                return self._error(400, "INVALID_DEPARTURE_DATE", "validation_error",
                                   "departure_date %s is not an ISO-8601 date." % (departure_date,),
                                   SRC_OFFERS, {"departure_date": departure_date})
            if departure < date.fromisoformat(self._today()):
                return self._error(400, "INVALID_DEPARTURE_DATE", "validation_error",
                                   "departure_date %s is in the past; today is %s."
                                   % (departure_date, self._today()),
                                   SRC_OFFERS, {"departure_date": departure_date, "today": self._today()})
            normalised_slices.append({
                "origin": str(origin).upper(),
                "destination": str(destination).upper(),
                "departure_date": departure.isoformat(),
                "cabin_class": item.get("cabin_class"),
            })

        if not isinstance(passengers, list) or not passengers:
            return self._error(400, "INVALID_FILTER", "invalid_filter",
                               "passengers must be a non-empty list.", SRC_OFFERS, {"passengers": passengers})
        if len(passengers) > 9:
            return self._error(400, "INVALID_FILTER", "invalid_filter",
                               "An offer request supports at most 9 passengers.",
                               SRC_OFFERS, {"passengers": len(passengers)})

        infants = 0
        adults = 0
        for item in passengers:
            if not isinstance(item, dict):
                return self._error(400, "INVALID_PASSENGER_MIX", "validation_error",
                                   "Each passenger must be an object with type or age.",
                                   SRC_OFFERS, {"passenger": item})
            ptype = item.get("type")
            age = item.get("age")
            if ptype is None and age is None:
                return self._error(400, "INVALID_PASSENGER_MIX", "validation_error",
                                   "Each passenger requires either a type or an age.",
                                   SRC_OFFERS, {"passenger": item})
            if ptype is not None and ptype not in ("adult", "child", "infant_without_seat"):
                return self._error(400, "INVALID_PASSENGER_MIX", "validation_error",
                                   "Passenger type %s is not one of adult, child, infant_without_seat." % (ptype,),
                                   SRC_OFFERS, {"type": ptype})
            if age is not None:
                if not isinstance(age, int) or isinstance(age, bool) or age < 0 or age > 17:
                    return self._error(400, "INVALID_PASSENGER_MIX", "validation_error",
                                       "Passenger age must be an integer between 0 and 17.",
                                       SRC_OFFERS, {"age": age})
            if ptype == "infant_without_seat" or (age is not None and age < 2):
                infants += 1
            if ptype == "adult" or (age is not None and age >= 18):
                adults += 1
        if infants > adults:
            return self._error(400, "INVALID_PASSENGER_MIX", "validation_error",
                               "Each infant_without_seat passenger needs its own responsible adult.",
                               SRC_OFFERS, {"infants": infants, "adults": adults})

        resolved_cabin = self.config.desk_profile.default_cabin_class if cabin_class is None else str(cabin_class)
        if resolved_cabin not in _CABIN_MULTIPLIER:
            return self._error(400, "INVALID_CABIN_CLASS", "validation_error",
                               "cabin_class %s is not one of economy, premium_economy, business, first."
                               % (resolved_cabin,),
                               SRC_OFFERS, {"cabin_class": cabin_class})

        fares = self._normalise_private_fares(private_fares)

        request_id = self._new_id("orq")
        pas_ids = [self._new_id("pas") for _ in passengers]
        request = OfferRequest(
            id=request_id,
            created_at=self._now(),
            live_mode=False,
            slices=[OfferRequestSlice(**spec) for spec in normalised_slices],
            passengers=[OfferRequestPassenger(id=pid, type=item.get("type"), age=item.get("age"))
                        for pid, item in zip(pas_ids, passengers)],
            cabin_class=resolved_cabin,
            max_connections=max_connections,
            private_fares=fares,
            offer_ids=[],
        )
        self.config.offer_requests[request_id] = request

        offer_summaries = []
        if return_offers:
            seq_base = self.config.counters.get("orq", 1)
            currency = self.config.desk_profile.billing_currency
            for index in range(2):
                offer = self._build_offer(request, index, pas_ids, resolved_cabin, currency, seq_base, fares)
                request.offer_ids.append(offer.id)
                offer_summaries.append(self._offer_summary(offer))

        self._event("offer_request.created", offer_request_id=request_id, payload_ref=request_id)

        return {
            "data": {
                "id": request.id,
                "created_at": request.created_at,
                "live_mode": request.live_mode,
                "cabin_class": request.cabin_class,
                "max_connections": request.max_connections,
                "slices": [sl.model_dump() for sl in request.slices],
                "passengers": [p.model_dump() for p in request.passengers],
                "offers": offer_summaries,
                "supplier_timeout": len(offer_summaries) == 0,
            }
        }

    @tool
    def list_offers(self, offer_request_id: Optional[str] = None, sort: Optional[str] = None,
                    max_connections: int = 1, limit: int = 50,
                    after: Optional[str] = None, before: Optional[str] = None) -> dict:
        """List the offer summaries produced by one offer request, ranked by price or duration.

        Args:
            offer_request_id: orq_* id whose offers are listed.
            sort: total_amount or total_duration, optionally prefixed with - for descending.
            max_connections: Maximum connections allowed in the returned offers.
            limit: Page size, at most 200.
            after: Cursor holding the last id of the previous page.
            before: Cursor holding the first id of the next page.

        Returns:
            Dictionary with meta pagination and the ordered offer summaries.
        """
        request = self.config.offer_requests.get(str(offer_request_id)) if offer_request_id else None
        if request is None:
            return self._error(404, "OFFER_REQUEST_NOT_FOUND", "offer_request_not_found",
                               "No offer request found with id %s." % (offer_request_id,),
                               SRC_OFFERS, {"offer_request_id": offer_request_id})

        offers = [self.config.offers[oid] for oid in request.offer_ids if oid in self.config.offers]

        def connections(offer: Offer) -> int:
            return max((max(0, len(sl.segments) - 1)) for sl in offer.slices) if offer.slices else 0

        offers = [offer for offer in offers if connections(offer) <= max_connections]

        key = (sort or "").strip()
        descending = key.startswith("-")
        field = key[1:] if descending else key
        if field == "total_amount":
            offers.sort(key=lambda o: (Decimal(str(o.total_amount)), o.id), reverse=descending)
        elif field == "total_duration":
            offers.sort(key=lambda o: (sum(_duration_minutes(sl.duration) for sl in o.slices), o.id),
                        reverse=descending)
        else:
            offers.sort(key=lambda o: o.id)

        size = limit if isinstance(limit, int) and limit > 0 else 50
        size = min(size, 200)
        data = [self._offer_summary(offer) for offer in offers]
        if after:
            ids = [row["id"] for row in data]
            if after in ids:
                data = data[ids.index(after) + 1:]
        if before:
            ids = [row["id"] for row in data]
            if before in ids:
                data = data[:ids.index(before)]

        return {"meta": {"limit": size, "after": after, "before": before}, "data": data[:size]}

    @tool
    def get_offer(self, offer_id: Optional[str] = None, return_available_services: bool = False) -> dict:
        """Refresh a single offer, optionally revealing the ancillaries the airline sells.

        Args:
            offer_id: off_* offer to refresh.
            return_available_services: Whether available_services is included in the response.

        Returns:
            Dictionary with the complete current offer.
        """
        offer = self.config.offers.get(str(offer_id)) if offer_id else None
        if offer is None:
            return self._error(404, "OFFER_NOT_FOUND", "offer_request_not_found",
                               "No offer found with id %s." % (offer_id,),
                               SRC_OFFERS, {"offer_id": offer_id})
        data = offer.model_dump()
        if not return_available_services:
            data["available_services"] = []
        return {"data": data}

    @tool
    def price_offer(self, offer_id: Optional[str] = None,
                    intended_payment_methods: Optional[List[dict]] = None,
                    intended_services: Optional[List[dict]] = None) -> dict:
        """Price an offer for the intended payment methods and ancillaries before booking.

        Args:
            offer_id: off_* offer to price.
            intended_payment_methods: Payment methods such as [{type, currency, amount, airline_credit_id}].
            intended_services: Services to price such as [{id, quantity}].

        Returns:
            Dictionary with the priced offer, including intended_payment_methods and intended_services.
        """
        offer = self.config.offers.get(str(offer_id)) if offer_id else None
        if offer is None:
            return self._error(404, "OFFER_NOT_FOUND", "offer_request_not_found",
                               "No offer found with id %s." % (offer_id,),
                               SRC_OFFERS, {"offer_id": offer_id})
        blocked = self._offer_blocked(offer)
        if blocked is not None:
            return blocked

        if not isinstance(intended_payment_methods, list) or not intended_payment_methods:
            return self._error(400, "VALIDATION_ERROR", "validation_error",
                               "intended_payment_methods must be a non-empty list of payment method objects.",
                               SRC_OFFERS, {"intended_payment_methods": intended_payment_methods})

        currency = offer.total_currency
        priced_payments = []
        for method in intended_payment_methods:
            if not isinstance(method, dict):
                return self._error(400, "VALIDATION_ERROR", "validation_error",
                                   "Each intended payment method must be an object.",
                                   SRC_OFFERS, {"intended_payment_method": method})
            ptype = method.get("type")
            if ptype not in ("balance", "card", "arc_bsp_cash", "airline_credit"):
                return self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                                   "Payment type %s is not supported." % (ptype,),
                                   SRC_OFFERS, {"type": ptype})
            if ptype == "arc_bsp_cash" and not self.config.desk_profile.iata_agency_number:
                return self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                                   "arc_bsp_cash payments require an IATA agency number on the desk profile.",
                                   SRC_OFFERS, {"type": ptype})
            if method.get("currency", currency) != currency:
                return self._error(422, "PAYMENT_AMOUNT_MISMATCH", "validation_error",
                                   "Payment currency %s does not match the offer currency %s."
                                   % (method.get("currency"), currency),
                                   SRC_OFFERS, {"currency": method.get("currency"),
                                                "expected_currency": currency})
            priced_payments.append(IntendedPayment(
                type=ptype,
                currency=currency,
                amount="0.00",
                surcharge_amount="0.00",
                airline_credit_id=method.get("airline_credit_id"),
            ))

        if intended_services is None:
            intended_services = []
        services, services_total, error = self._resolve_services(offer, intended_services)
        if error is not None:
            return error

        fare_total = Decimal(str(offer.base_amount)) + Decimal(str(offer.tax_amount or "0.00"))
        priced_total = _dec(fare_total + services_total)
        for payment in priced_payments:
            payment.amount = _money(priced_total)

        offer.intended_payment_methods = priced_payments
        offer.intended_services = [IntendedService(id=svc.id, quantity=svc.quantity) for svc in services]
        offer.total_amount = _money(priced_total)
        offer.updated_at = self._now()

        return {"data": {
            "id": offer.id,
            "total_amount": offer.total_amount,
            "total_currency": offer.total_currency,
            "base_amount": offer.base_amount,
            "tax_amount": offer.tax_amount,
            "intended_payment_methods": [p.model_dump() for p in offer.intended_payment_methods],
            "intended_services": [s.model_dump() for s in offer.intended_services],
            "available_services": [s.model_dump() for s in offer.available_services],
            "payment_requirements": offer.payment_requirements.model_dump(),
        }}

    # -- order workflow ----------------------------------------------------

    @tool
    def create_order(self, selected_offer: Optional[str] = None, type: str = "instant",
                     passengers: Optional[List[dict]] = None, payments: Optional[List[dict]] = None,
                     services: Optional[List[dict]] = None, metadata: Optional[dict] = None,
                     users: Optional[List[str]] = None) -> dict:
        """Convert a refreshed offer into an airline booking, instantly ticketed or held.

        Args:
            selected_offer: off_* id of the refreshed offer to book.
            type: instant to pay and ticket now, or hold for deferred ticketing.
            passengers: Passengers carrying the offer's pas_* id plus title, given_name, family_name,
                born_on, gender, email, phone_number and optional infant_passenger_id and identity_documents.
            payments: Payment elements {type, currency, amount}, required for instant and omitted for hold.
            services: Ancillaries to book as {id, quantity}.
            metadata: Client metadata stored on the order.
            users: Optional customer user ids to associate with the order.

        Returns:
            Dictionary with the created order, and its derived deadlines for a hold order.
        """
        offer = self.config.offers.get(str(selected_offer)) if selected_offer else None
        if offer is None:
            return self._error(404, "OFFER_NOT_FOUND", "offer_request_not_found",
                               "No offer found with id %s." % (selected_offer,),
                               SRC_OFFERS, {"offer_id": selected_offer})
        blocked = self._offer_blocked(offer)
        if blocked is not None:
            return blocked

        order_type = str(type or "instant")
        if order_type not in ("instant", "hold"):
            return self._error(400, "VALIDATION_ERROR", "validation_error",
                               "type must be instant or hold.",
                               SRC_ORDERS, {"type": type})
        if order_type == "hold" and offer.payment_requirements.requires_instant_payment:
            return self._error(422, "HOLD_NOT_SUPPORTED", "unsupported_action",
                               "Offer %s requires instant payment and cannot be held." % (offer.id,),
                               SRC_ORDERS, {"offer_id": offer.id})

        if not isinstance(passengers, list) or not passengers:
            return self._error(400, "INVALID_PASSENGER", "validation_error",
                               "passengers must be a non-empty list carrying the offer's pas_* ids.",
                               SRC_ORDERS, {"passengers": passengers})

        offer_passenger_ids = [p.id for p in offer.passengers]
        offer_passenger_types = {p.id: (p.type or "adult") for p in offer.passengers}
        resolved_passengers = []
        seen = []
        for item in passengers:
            if not isinstance(item, dict):
                return self._error(400, "INVALID_PASSENGER", "validation_error",
                                   "Each passenger must be an object carrying an offer pas_* id.",
                                   SRC_ORDERS, {"passenger": item})
            pid = item.get("id")
            if pid not in offer_passenger_ids:
                return self._error(400, "INVALID_PASSENGER", "validation_error",
                                   "Passenger id %s does not belong to offer %s." % (pid, offer.id),
                                   SRC_ORDERS, {"passenger_id": pid, "offer_id": offer.id,
                                                "offer_passenger_ids": offer_passenger_ids})
            if pid in seen:
                return self._error(400, "INVALID_PASSENGER", "validation_error",
                                   "Passenger id %s is supplied more than once." % (pid,),
                                   SRC_ORDERS, {"passenger_id": pid})
            seen.append(pid)

            loyalty = []
            for account in item.get("loyalty_programme_accounts") or []:
                if not isinstance(account, dict):
                    continue
                code = account.get("airline_iata_code")
                if code and code in offer.supported_loyalty_programmes:
                    loyalty.append(LoyaltyAccount(airline_iata_code=code,
                                                  account_number=str(account.get("account_number", ""))))

            identity_documents = []
            for document in item.get("identity_documents") or []:
                if not isinstance(document, dict):
                    continue
                identity_documents.append(IdentityDocument(
                    type=str(document.get("type", "")),
                    unique_identifier=str(document.get("unique_identifier", "")),
                    expires_on=document.get("expires_on"),
                    issuing_country_code=document.get("issuing_country_code"),
                ))

            resolved_passengers.append(OrderPassenger(
                id=pid,
                type=str(item.get("type") or offer_passenger_types.get(pid, "adult")),
                title=item.get("title"),
                given_name=item.get("given_name"),
                family_name=item.get("family_name"),
                born_on=item.get("born_on"),
                gender=item.get("gender"),
                email=item.get("email"),
                phone_number=item.get("phone_number"),
                infant_passenger_id=item.get("infant_passenger_id"),
                loyalty_programme_accounts=loyalty,
                identity_documents=identity_documents,
            ))

        by_id = {p.id: p for p in resolved_passengers}
        assigned_adults = {}
        for passenger in resolved_passengers:
            if passenger.type != "infant_without_seat":
                continue
            responsible = passenger.infant_passenger_id
            if not responsible or responsible not in by_id:
                return self._error(422, "INVALID_INFANT_ASSIGNMENT", "validation_error",
                                   "Infant %s must name a responsible adult with infant_passenger_id."
                                   % (passenger.id,),
                                   SRC_ORDERS, {"passenger_id": passenger.id,
                                                "infant_passenger_id": passenger.infant_passenger_id})
            if by_id[responsible].type != "adult":
                return self._error(422, "INVALID_INFANT_ASSIGNMENT", "validation_error",
                                   "Infant %s is assigned to %s, who is not an adult."
                                   % (passenger.id, responsible),
                                   SRC_ORDERS, {"passenger_id": passenger.id, "infant_passenger_id": responsible})
            if responsible in assigned_adults:
                return self._error(422, "INVALID_INFANT_ASSIGNMENT", "validation_error",
                                   "Adult %s is responsible for more than one infant." % (responsible,),
                                   SRC_ORDERS, {"infant_passenger_id": responsible})
            assigned_adults[responsible] = passenger.id

        if offer.passenger_identity_documents_required:
            for passenger in resolved_passengers:
                allowed = offer.supported_passenger_identity_document_types
                if not passenger.identity_documents:
                    return self._error(422, "MISSING_IDENTITY_DOCUMENT", "validation_error",
                                       "Offer %s requires an identity document for passenger %s."
                                       % (offer.id, passenger.id),
                                       SRC_ORDERS, {"passenger_id": passenger.id,
                                                    "supported_passenger_identity_document_types": allowed})
                for document in passenger.identity_documents:
                    if document.type not in allowed:
                        return self._error(422, "MISSING_IDENTITY_DOCUMENT", "validation_error",
                                           "Identity document type %s is not accepted; offer %s accepts %s."
                                           % (document.type, offer.id, allowed),
                                           SRC_ORDERS, {"passenger_id": passenger.id, "type": document.type})

        order_services, services_total, error = self._resolve_services(offer, services)
        if error is not None:
            return error

        fare_total = Decimal(str(offer.base_amount)) + Decimal(str(offer.tax_amount or "0.00"))
        expected_total = _dec(fare_total + services_total)

        redeem_credit_ids = []
        if order_type == "instant":
            redeem_credit_ids, error = self._validate_payments(
                offer, payments, expected_total, list(offer.available_airline_credit_ids))
            if error is not None:
                return error
        elif payments:
            return self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                               "Omit payments when creating a hold order; no payment takes place at booking.",
                               SRC_HOLD, {"order_id": None, "type": order_type})

        order_id = self._new_id("ord")
        sequence = self.config.counters.get("ord", 1)
        now = self._now()
        order = Order(
            id=order_id,
            offer_id=offer.id,
            booking_reference=_pnr(sequence),
            type=order_type,
            owner=offer.owner,
            total_amount=_money(expected_total),
            total_currency=offer.total_currency,
            base_amount=offer.base_amount,
            base_currency=offer.base_currency,
            tax_amount=offer.tax_amount,
            tax_currency=offer.tax_currency,
            created_at=now,
            updated_at=now,
            synced_at=now,
            cancelled_at=None,
            available_actions=self._actions_from_conditions(offer.conditions),
            conditions=offer.conditions.model_copy(deep=True),
            slices=[self._clone_slice(sl) for sl in offer.slices],
            services=list(order_services),
            passengers=resolved_passengers,
            documents=[],
            payment_status=OrderPaymentStatus(
                awaiting_payment=(order_type == "hold"),
                payment_required_by=(self._add_days(now, self._windows().hold_payment_default_days)
                                     if order_type == "hold" else None),
                price_guarantee_expires_at=(self._add_hours(now, self._windows().price_guarantee_default_hours)
                                            if order_type == "hold" else None),
            ),
            cancellation=None,
            metadata=({str(k): str(v) for k, v in metadata.items()} if isinstance(metadata, dict) else None),
            live_mode=False,
        )
        if order_type == "instant":
            order.documents = self._issue_tickets(order)
        self.config.orders[order_id] = order

        for credit_id in redeem_credit_ids:
            credit = self.config.airline_credits.get(credit_id)
            if credit is not None:
                credit.status = "redeemed"

        self._event("order.created", order_id=order_id, offer_request_id=offer.offer_request_id,
                    payload_ref=order_id)
        if order_type == "instant":
            self._event("order.ticketed", order_id=order_id, payload_ref=order_id)

        data = self._order_public(order)
        if order_type == "hold":
            data["deadlines_created"] = [
                {
                    "deadline_id": d.deadline_id,
                    "category": d.category,
                    "due_at": d.due_at,
                    "hours_remaining": d.hours_remaining,
                    "status": d.status,
                    "source": d.source,
                }
                for d in self._ordered_deadlines(self._deadline_rows([order_id]))
            ]
        return {"data": data}

    @tool
    def list_orders(self, awaiting_payment: Optional[bool] = None, requires_action: Optional[bool] = None,
                    booking_reference: Optional[str] = None, offer_id: Optional[str] = None,
                    passenger_name: Optional[str] = None, origin: Optional[str] = None,
                    destination: Optional[str] = None, departing_at_from: Optional[str] = None,
                    departing_at_to: Optional[str] = None, created_at_from: Optional[str] = None,
                    created_at_to: Optional[str] = None, sort: str = "-created_at", limit: int = 50,
                    after: Optional[str] = None, before: Optional[str] = None) -> dict:
        """List orders with their next deadline, filtered by payment state, action, PNR or route.

        Args:
            awaiting_payment: Filter to hold orders still awaiting payment.
            requires_action: Filter to orders with an open airline-initiated change.
            booking_reference: Filter by airline PNR.
            offer_id: Filter by the offer the order was created from.
            passenger_name: Filter by passenger given or family name.
            origin: Filter by itinerary origin IATA code.
            destination: Filter by itinerary destination IATA code.
            departing_at_from: Earliest departure datetime.
            departing_at_to: Latest departure datetime.
            created_at_from: Earliest order creation datetime.
            created_at_to: Latest order creation datetime.
            sort: payment_required_by or created_at, prefixed with - for descending.
            limit: Page size, at most 200.
            after: Cursor holding the last id of the previous page.
            before: Cursor holding the first id of the next page.

        Returns:
            Dictionary with meta pagination and the matching order rows.
        """
        if departing_at_from and departing_at_to and str(departing_at_from) > str(departing_at_to):
            return self._error(400, "INVALID_FILTER", "invalid_filter",
                               "departing_at_from must be before departing_at_to.",
                               SRC_ORDERS, {"departing_at_from": departing_at_from,
                                            "departing_at_to": departing_at_to})
        if created_at_from and created_at_to and str(created_at_from) > str(created_at_to):
            return self._error(400, "INVALID_FILTER", "invalid_filter",
                               "created_at_from must be before created_at_to.",
                               SRC_ORDERS, {"created_at_from": created_at_from, "created_at_to": created_at_to})

        rows = []
        for oid in sorted(self.config.orders):
            order = self.config.orders[oid]
            if awaiting_payment is not None and self._effective_awaiting(order) != bool(awaiting_payment):
                continue
            open_change = any(
                aic.order_id == oid and aic.action_taken is None
                for aic in self.config.airline_initiated_changes.values())
            if requires_action is not None and open_change != bool(requires_action):
                continue
            if booking_reference and order.booking_reference != str(booking_reference):
                continue
            if offer_id and order.offer_id != str(offer_id):
                continue
            if passenger_name:
                needle = str(passenger_name).lower()
                if not any(needle in str(p.given_name or "").lower() or needle in str(p.family_name or "").lower()
                           for p in order.passengers):
                    continue
            departs = [seg.departing_at for sl in order.slices for seg in sl.segments]
            origins = [sl.origin.iata_code for sl in order.slices]
            destinations = [sl.destination.iata_code for sl in order.slices]
            if origin and str(origin).upper() not in origins:
                continue
            if destination and str(destination).upper() not in destinations:
                continue
            if departing_at_from and not any(d >= str(departing_at_from) for d in departs):
                continue
            if departing_at_to and not any(d <= str(departing_at_to) for d in departs):
                continue
            if created_at_from and order.created_at < str(created_at_from):
                continue
            if created_at_to and order.created_at > str(created_at_to):
                continue
            rows.append((order, open_change))

        key = (sort or "-created_at").strip()
        descending = key.startswith("-")
        field = key[1:] if descending else key
        if field == "payment_required_by":
            rows.sort(key=lambda pair: (pair[0].payment_status.payment_required_by or "9999", pair[0].id),
                      reverse=descending)
        else:
            rows.sort(key=lambda pair: (pair[0].created_at, pair[0].id), reverse=descending)

        size = limit if isinstance(limit, int) and limit > 0 else 50
        size = min(size, 200)

        data = []
        for order, open_change in rows:
            deadlines = self._ordered_deadlines(self._deadline_rows([order.id]))
            next_due = None
            if deadlines:
                first = deadlines[0]
                next_due = {
                    "category": first.category,
                    "due_at": first.due_at,
                    "hours_remaining": first.hours_remaining,
                    "is_overdue": first.hours_remaining < 0,
                }
            row = {
                "id": order.id,
                "booking_reference": order.booking_reference,
                "type": order.type,
                "owner": {"name": order.owner.name, "iata_code": order.owner.iata_code},
                "total_amount": order.total_amount,
                "total_currency": order.total_currency,
                "awaiting_payment": self._effective_awaiting(order),
                "available_actions": list(order.available_actions),
                "documents_count": len(order.documents),
                "requires_action": open_change,
                "cancelled_at": order.cancelled_at,
                "next_due": next_due,
            }
            data.append(row)

        if after:
            ids = [row["id"] for row in data]
            if after in ids:
                data = data[ids.index(after) + 1:]
        if before:
            ids = [row["id"] for row in data]
            if before in ids:
                data = data[:ids.index(before)]

        return {"meta": {"limit": size, "after": after, "before": before}, "data": data[:size]}

    @tool
    def get_order(self, order_id: Optional[str] = None, booking_reference: Optional[str] = None) -> dict:
        """Return one order with slices, passengers, services, documents and payment status.

        Args:
            order_id: ord_* order to fetch.
            booking_reference: Airline PNR to fetch.

        Returns:
            Dictionary with the full order, including the embedded confirmed cancellation when cancelled.
        """
        if (order_id is None) == (booking_reference is None):
            return self._error(400, "INVALID_IDENTIFIER", "validation_error",
                               "Supply exactly one of order_id or booking_reference.",
                               SRC_ORDERS, {"order_id": order_id, "booking_reference": booking_reference})
        order = None
        if order_id is not None:
            order = self.config.orders.get(str(order_id))
        else:
            for oid in sorted(self.config.orders):
                if self.config.orders[oid].booking_reference == str(booking_reference):
                    order = self.config.orders[oid]
                    break
        if order is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with that identifier.",
                               SRC_ORDERS, {"order_id": order_id, "booking_reference": booking_reference})
        return {"data": self._order_public(order)}

    @tool
    def create_order_payment(self, order_id: Optional[str] = None, payment: Optional[dict] = None) -> dict:
        """Capture payment for a hold order and trigger document issuance before the deadline.

        Args:
            order_id: ord_* hold order to pay.
            payment: Payment as {type, amount, currency}; the amount must equal the order total.

        Returns:
            Dictionary with the payment echo and the updated order.
        """
        order = self._find_order(order_id)
        if order is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (order_id,),
                               SRC_ORDERS, {"order_id": order_id})
        if order.type != "hold":
            return self._error(409, "ORDER_NOT_PAYABLE", "unsupported_action",
                               "Order %s is not a hold order and cannot be paid separately." % (order.id,),
                               SRC_HOLD, {"order_id": order.id, "type": order.type})
        if not order.payment_status.awaiting_payment:
            return self._error(409, "ORDER_NOT_PAYABLE", "unsupported_action",
                               "Order %s is no longer awaiting payment." % (order.id,),
                               SRC_HOLD, {"order_id": order.id})
        if self._is_past(order.payment_status.payment_required_by):
            return self._error(409, "PAYMENT_DEADLINE_PASSED", "payment_deadline_passed",
                               "Order %s passed payment_required_by %s; the airline has released the space."
                               % (order.id, order.payment_status.payment_required_by),
                               SRC_HOLD, {"order_id": order.id,
                                          "payment_required_by": order.payment_status.payment_required_by})

        open_change = None
        for aid in sorted(self.config.airline_initiated_changes):
            aic = self.config.airline_initiated_changes[aid]
            if aic.order_id == order.id and aic.action_taken is None:
                open_change = aic
                break
        if open_change is not None:
            return self._error(422, "SCHEDULE_CHANGED", "schedule_changed",
                               "The airline changed the itinerary between order creation and payment; "
                               "resolve the airline-initiated change before paying.",
                               SRC_HOLD, {"order_id": order.id, "airline_initiated_change_id": open_change.id})

        if not isinstance(payment, dict):
            return self._error(400, "VALIDATION_ERROR", "validation_error",
                               "payment must be an object with type, amount and currency.",
                               SRC_ORDERS, {"payment": payment})

        amount = payment.get("amount")
        currency = payment.get("currency")
        ptype = payment.get("type")
        try:
            amount_dec = Decimal(str(amount))
        except Exception:
            return self._error(400, "VALIDATION_ERROR", "validation_error",
                               "Payment amount must be a decimal value.",
                               SRC_ORDERS, {"amount": amount})
        if currency != order.total_currency:
            return self._error(422, "PAYMENT_AMOUNT_MISMATCH", "validation_error",
                               "Payment currency %s does not match the order currency %s."
                               % (currency, order.total_currency),
                               SRC_ORDERS, {"currency": currency,
                                            "expected_currency": order.total_currency})
        if amount_dec != Decimal(str(order.total_amount)):
            return self._error(422, "PRICE_CHANGED", "price_changed",
                               "The order price is now %s %s; retrieve the order for the latest price before paying."
                               % (order.total_amount, order.total_currency),
                               SRC_HOLD, {"order_id": order.id, "submitted_amount": _money(amount_dec),
                                          "current_amount": order.total_amount})
        if ptype not in self.config.desk_profile.allowed_payment_types:
            return self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                               "Payment type %s is not permitted for this account." % (ptype,),
                               SRC_ORDERS, {"type": ptype})
        if ptype == "arc_bsp_cash" and not self.config.desk_profile.iata_agency_number:
            return self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                               "arc_bsp_cash payments require an IATA agency number on the desk profile.",
                               SRC_ORDERS, {"type": ptype})
        if ptype == "balance" and Decimal(str(self.config.desk_profile.balance_amount)) < amount_dec:
            return self._error(422, "INSUFFICIENT_BALANCE", "validation_error",
                               "Balance %s %s is not enough to cover a %s payment."
                               % (self.config.desk_profile.balance_amount,
                                  self.config.desk_profile.balance_currency, amount),
                               SRC_ORDERS, {"balance_amount": self.config.desk_profile.balance_amount,
                                            "requested_amount": amount})

        now = self._now()
        order.payment_status.awaiting_payment = False
        order.updated_at = now
        order.synced_at = now
        order.documents = self._issue_tickets(order)

        self._event("order.paid", order_id=order.id, payload_ref=order.id)
        self._event("order.ticketed", order_id=order.id, payload_ref=order.id)

        return {
            "data": {
                "payment": {
                    "type": ptype,
                    "amount": _money(amount_dec),
                    "currency": currency,
                    "created_at": now,
                },
                "order": self._order_public(order),
            },
            "errors": None,
        }

    @tool
    def list_order_available_services(self, order_id: Optional[str] = None) -> dict:
        """List the post-booking ancillaries the airline offers for a booked order.

        Args:
            order_id: ord_* order whose services are listed.

        Returns:
            Dictionary with the order id and the available services, empty when unsupported.
        """
        order = self._find_order(order_id)
        if order is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (order_id,),
                               SRC_ORDERS, {"order_id": order_id})
        services = []
        offer = self.config.offers.get(order.offer_id) if order.offer_id else None
        if offer is not None:
            services = [svc.model_dump() for svc in offer.available_services]
        return {"order_id": order.id, "available_services": services}

    # -- change workflow ---------------------------------------------------

    def _change_offer_public(self, offer: OrderChangeOffer) -> dict:
        return offer.model_dump()

    def _change_request_public(self, request: OrderChangeRequest) -> dict:
        data = request.model_dump()
        data["order_change_offers"] = [
            self._change_offer_public(self.config.order_change_offers[oid])
            for oid in request.order_change_offer_ids
            if oid in self.config.order_change_offers
        ]
        data.pop("order_change_offer_ids", None)
        return data

    @tool
    def create_order_change_request(self, order_id: Optional[str] = None, slices: Optional[dict] = None,
                                    private_fares: Optional[dict] = None) -> dict:
        """Open a voluntary reissue search that replaces slices of a paid order.

        Args:
            order_id: ord_* order to change.
            slices: {remove: [{slice_id}], add: [{origin, destination, departure_date, cabin_class}]}.
            private_fares: Corporate or tour private fare codes for the reissue search.

        Returns:
            Dictionary with the change request and its priced order_change_offers.
        """
        order = self._find_order(order_id)
        if order is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (order_id,),
                               SRC_CHANGES, {"order_id": order_id})
        if order.cancelled_at is not None:
            return self._error(409, "ORDER_NOT_CHANGEABLE", "unsupported_action",
                               "Order %s is cancelled and cannot be changed." % (order.id,),
                               SRC_CHANGES, {"order_id": order.id, "available_actions": []})
        if "change" not in order.available_actions:
            return self._error(409, "ORDER_NOT_CHANGEABLE", "unsupported_action",
                               "This order cannot be changed: change is not in available_actions.",
                               SRC_CHANGES, {"order_id": order.id,
                                             "available_actions": list(order.available_actions)})
        if not isinstance(slices, dict):
            return self._error(400, "VALIDATION_ERROR", "validation_error",
                               "slices must be an object with remove and add lists.",
                               SRC_CHANGES, {"slices": slices})

        raw_remove = slices.get("remove") or []
        raw_add = slices.get("add") or []
        if not isinstance(raw_remove, list) or not isinstance(raw_add, list):
            return self._error(400, "VALIDATION_ERROR", "validation_error",
                               "slices.remove and slices.add must be lists.",
                               SRC_CHANGES, {"slices": slices})
        if not raw_remove and not raw_add:
            return self._error(400, "VALIDATION_ERROR", "validation_error",
                               "A change request must remove or add at least one slice.",
                               SRC_CHANGES, {"slices": slices})

        order_slice_ids = [sl.id for sl in order.slices]
        remove_refs = []
        for item in raw_remove:
            if not isinstance(item, dict) or not item.get("slice_id"):
                return self._error(400, "VALIDATION_ERROR", "validation_error",
                                   "Each removal must be an object carrying a slice_id.",
                                   SRC_CHANGES, {"remove": item})
            sid = str(item["slice_id"])
            if sid not in order_slice_ids:
                return self._error(409, "SLICE_NOT_IN_ORDER", "validation_error",
                                   "Slice %s is not part of order %s." % (sid, order.id),
                                   SRC_CHANGES, {"slice_id": sid, "order_id": order.id,
                                                 "order_slice_ids": order_slice_ids})
            remove_refs.append(SliceRef(slice_id=sid))

        add_specs = []
        cabin_classes = []
        for item in raw_add:
            if not isinstance(item, dict) or not item.get("origin") or not item.get("destination") \
                    or not item.get("departure_date"):
                return self._error(400, "VALIDATION_ERROR", "validation_error",
                                   "Each addition requires origin, destination and departure_date.",
                                   SRC_CHANGES, {"add": item})
            if self._find_place(item["origin"]) is None:
                return self._error(400, "UNKNOWN_PLACE", "validation_error",
                                   "The IATA code %s is not a known airport or city." % (item["origin"],),
                                   SRC_CHANGES, {"origin": item["origin"]})
            if self._find_place(item["destination"]) is None:
                return self._error(400, "UNKNOWN_PLACE", "validation_error",
                                   "The IATA code %s is not a known airport or city." % (item["destination"],),
                                   SRC_CHANGES, {"destination": item["destination"]})
            try:
                departure = date.fromisoformat(str(item["departure_date"]))
            except Exception:
                return self._error(400, "INVALID_DEPARTURE_DATE", "validation_error",
                                   "departure_date %s is not an ISO-8601 date." % (item["departure_date"],),
                                   SRC_CHANGES, {"departure_date": item["departure_date"]})
            if departure < date.fromisoformat(self._today()):
                return self._error(400, "INVALID_DEPARTURE_DATE", "validation_error",
                                   "departure_date %s is in the past; today is %s."
                                   % (item["departure_date"], self._today()),
                                   SRC_CHANGES, {"departure_date": item["departure_date"],
                                                 "today": self._today()})
            cabin = item.get("cabin_class") or self.config.desk_profile.default_cabin_class
            if cabin not in _CABIN_MULTIPLIER:
                return self._error(400, "INVALID_CABIN_CLASS", "validation_error",
                                   "cabin_class %s is not one of economy, premium_economy, business, first."
                                   % (cabin,),
                                   SRC_CHANGES, {"cabin_class": item.get("cabin_class")})
            cabin_classes.append(cabin)
            add_specs.append(SliceAddSpec(
                origin=str(item["origin"]).upper(),
                destination=str(item["destination"]).upper(),
                departure_date=departure.isoformat(),
                cabin_class=cabin,
            ))
        if len(set(cabin_classes)) > 1:
            return self._error(400, "INCONSISTENT_CABIN_CLASS", "validation_error",
                               "Any new slices added by a change request must use the same cabin class.",
                               SRC_CHANGES, {"cabin_classes": sorted(set(cabin_classes))})

        fares = self._normalise_private_fares(private_fares)

        request_id = self._new_id("ocr")
        now = self._now()
        request = OrderChangeRequest(
            id=request_id,
            order_id=order.id,
            slices=ChangeRequestSlices(remove=remove_refs, add=add_specs),
            order_change_offer_ids=[],
            private_fares=fares,
            created_at=now,
            updated_at=now,
            live_mode=False,
        )
        self.config.order_change_requests[request_id] = request

        currency = order.total_currency
        added_slices = []
        seq_base = self.config.counters.get("ocr", 1)
        passenger_ids = [p.id for p in order.passengers]
        for index, spec in enumerate(add_specs):
            added_slices.append(self._build_slice(
                self._find_place(spec.origin), self._find_place(spec.destination), spec.departure_date,
                spec.cabin_class, order.owner, passenger_ids, 0, seq_base * 7 + index, currency))
        removed_slices = [sl for sl in order.slices if sl.id in [r.slice_id for r in remove_refs]]

        cabin = cabin_classes[0] if cabin_classes else self.config.desk_profile.default_cabin_class
        multiplier = _CABIN_MULTIPLIER.get(cabin, Decimal("1.0"))
        added_value = Decimal("50") * multiplier * Decimal(len(added_slices))
        removed_value = Decimal("40") * Decimal(len(removed_slices))
        change_amount = _dec(added_value - removed_value)
        penalty = _dec("25.00")
        new_total = _dec(Decimal(str(order.total_amount)) + change_amount)

        offer_id = self._new_id("oco")
        change_offer = OrderChangeOffer(
            id=offer_id,
            request_id=request_id,
            order_id=order.id,
            created_at=now,
            updated_at=now,
            expires_at=self._add_hours(now, self._windows().order_change_offer_expiry_hours),
            refund_to=("original_form_of_payment" if change_amount >= 0 else "airline_credits"),
            penalty_total_amount=_money(penalty),
            penalty_total_currency=currency,
            change_total_amount=_money(change_amount),
            change_total_currency=currency,
            new_total_amount=_money(new_total),
            new_total_currency=currency,
            slices=ChangeSlices(remove=removed_slices, add=added_slices),
            conditions=order.conditions.model_copy(deep=True),
            order_change_id=None,
            private_fares=fares,
            live_mode=False,
        )
        self.config.order_change_offers[offer_id] = change_offer
        request.order_change_offer_ids.append(offer_id)

        self._event("order_change_request.created", order_id=order.id, payload_ref=request_id)
        return {"data": self._change_request_public(request)}

    @tool
    def get_order_change_request(self, order_change_request_id: Optional[str] = None,
                                 order_id: Optional[str] = None) -> dict:
        """Return a change request with its priced change offers, penalties and fare differences.

        Args:
            order_change_request_id: ocr_* change request to fetch.
            order_id: ord_* whose most recent change request should be fetched.

        Returns:
            Dictionary with the change request and its order_change_offers.
        """
        if (order_change_request_id is None) == (order_id is None):
            return self._error(400, "INVALID_IDENTIFIER", "validation_error",
                               "Supply exactly one of order_change_request_id or order_id.",
                               SRC_CHANGES, {"order_change_request_id": order_change_request_id,
                                             "order_id": order_id})
        request = None
        if order_change_request_id is not None:
            request = self.config.order_change_requests.get(str(order_change_request_id))
            if request is None:
                return self._error(404, "CHANGE_REQUEST_NOT_FOUND", "change_offer_not_found",
                                   "No order change request found with id %s." % (order_change_request_id,),
                                   SRC_CHANGES, {"order_change_request_id": order_change_request_id})
        else:
            order = self._find_order(order_id)
            if order is None:
                return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                                   "No order found with id %s." % (order_id,),
                                   SRC_CHANGES, {"order_id": order_id})
            candidates = [self.config.order_change_requests[rid]
                          for rid in sorted(self.config.order_change_requests)
                          if self.config.order_change_requests[rid].order_id == order.id]
            if not candidates:
                return self._error(404, "CHANGE_REQUEST_NOT_FOUND", "change_offer_not_found",
                                   "No order change request found for order %s." % (order.id,),
                                   SRC_CHANGES, {"order_id": order.id})
            request = sorted(candidates, key=lambda r: (r.created_at, r.id))[-1]
        return {"data": self._change_request_public(request)}

    @tool
    def create_order_change(self, selected_order_change_offer: Optional[str] = None) -> dict:
        """Reserve a change offer as a pending order change so the price can be reviewed.

        Args:
            selected_order_change_offer: oco_* change offer to reserve.

        Returns:
            Dictionary with the pending order change, confirmed_at null and its own expires_at.
        """
        if not selected_order_change_offer:
            return self._error(404, "CHANGE_OFFER_NOT_FOUND", "change_offer_not_found",
                               "No order change offer supplied.",
                               SRC_CHANGES, {"order_change_offer_id": selected_order_change_offer})
        change_offer = self.config.order_change_offers.get(str(selected_order_change_offer))
        if change_offer is None:
            return self._error(404, "CHANGE_OFFER_NOT_FOUND", "change_offer_not_found",
                               "No order change offer found with id %s." % (selected_order_change_offer,),
                               SRC_CHANGES, {"order_change_offer_id": selected_order_change_offer})

        order = self._find_order(change_offer.order_id)
        if order is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (change_offer.order_id,),
                               SRC_CHANGES, {"order_id": change_offer.order_id})
        if order.cancelled_at is not None:
            return self._error(409, "ORDER_CHANGE_NOT_ALLOWED", "unsupported_action",
                               "Order %s is cancelled and cannot be changed." % (order.id,),
                               SRC_CHANGES, {"order_id": order.id})
        if self._is_past(change_offer.expires_at):
            return self._error(422, "ORDER_CHANGE_OFFER_EXPIRED", "unsupported_action",
                               "Order change offer %s expired at %s." % (change_offer.id, change_offer.expires_at),
                               SRC_CHANGES, {"order_change_offer_id": change_offer.id,
                                             "expires_at": change_offer.expires_at})
        if change_offer.order_change_id is not None:
            return self._error(409, "ORDER_CHANGE_ALREADY_PENDING", "order_cancellation_stale",
                               "Order change offer %s has already been reserved." % (change_offer.id,),
                               SRC_CHANGES, {"order_change_offer_id": change_offer.id,
                                             "order_change_id": change_offer.order_change_id})
        for cid in sorted(self.config.order_changes):
            existing = self.config.order_changes[cid]
            if existing.order_id == order.id and existing.confirmed_at is None \
                    and not self._is_past(existing.expires_at):
                return self._error(409, "ORDER_CHANGE_ALREADY_PENDING", "order_cancellation_stale",
                                   "Order %s already has a pending order change %s." % (order.id, existing.id),
                                   SRC_CHANGES, {"order_id": order.id, "order_change_id": existing.id})

        now = self._now()
        change_id = self._new_id("oce")
        change = OrderChange(
            id=change_id,
            order_id=order.id,
            selected_order_change_offer_id=change_offer.id,
            change_total_amount=change_offer.change_total_amount,
            change_total_currency=change_offer.change_total_currency,
            penalty_total_amount=change_offer.penalty_total_amount,
            penalty_total_currency=change_offer.penalty_total_currency,
            new_total_amount=change_offer.new_total_amount,
            new_total_currency=change_offer.new_total_currency,
            refund_to=change_offer.refund_to,
            expires_at=self._add_hours(now, self._windows().order_change_offer_expiry_hours),
            confirmed_at=None,
            slices=change_offer.slices.model_copy(deep=True),
            created_at=now,
            updated_at=now,
            live_mode=False,
        )
        self.config.order_changes[change_id] = change
        change_offer.order_change_id = change_id
        change_offer.updated_at = now
        return {"data": change.model_dump()}

    @tool
    def confirm_order_change(self, order_change_id: Optional[str] = None, payment: Optional[dict] = None) -> dict:
        """Pay the fare difference plus penalty and have the airline rewrite the ticket.

        Args:
            order_change_id: oce_* pending change to confirm.
            payment: Payment as {type, currency, amount} where amount equals change_total_amount.

        Returns:
            Dictionary with the confirmed order change and the updated order summary.
        """
        change = self.config.order_changes.get(str(order_change_id)) if order_change_id else None
        if change is None:
            return self._error(404, "ORDER_CHANGE_NOT_FOUND", "change_offer_not_found",
                               "No order change found with id %s." % (order_change_id,),
                               SRC_CHANGES, {"order_change_id": order_change_id})

        order = self._find_order(change.order_id)
        if order is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (change.order_id,),
                               SRC_CHANGES, {"order_id": change.order_id})
        if order.cancelled_at is not None:
            return self._error(409, "ORDER_ALREADY_CANCELLED", "unsupported_action",
                               "Order %s is cancelled; a change cannot be confirmed." % (order.id,),
                               SRC_CHANGES, {"order_id": order.id})
        if change.confirmed_at is not None:
            return self._error(409, "ORDER_CHANGE_STALE", "order_cancellation_stale",
                               "Order change %s has already been confirmed." % (change.id,),
                               SRC_CHANGES, {"order_id": order.id, "order_change_id": change.id})

        pendings = [self.config.order_changes[cid]
                    for cid in sorted(self.config.order_changes)
                    if self.config.order_changes[cid].order_id == order.id
                    and self.config.order_changes[cid].confirmed_at is None]
        if pendings:
            latest = sorted(pendings, key=lambda c: (c.created_at, c.id))[-1]
            if latest.id != change.id:
                return self._error(409, "ORDER_CHANGE_STALE", "order_cancellation_stale",
                                   "You can only confirm the most recent pending order change for this order.",
                                   SRC_CHANGES, {"order_id": order.id, "latest_order_change_id": latest.id})
        if self._is_past(change.expires_at):
            return self._error(409, "ORDER_CHANGE_EXPIRED", "order_cancellation_stale",
                               "Order change %s expired at %s; re-quote the change."
                               % (change.id, change.expires_at),
                               SRC_CHANGES, {"order_id": order.id, "order_change_id": change.id,
                                             "expires_at": change.expires_at})

        change_rule = order.conditions.change_before_departure
        if change_rule is not None and not change_rule.allowed:
            return self._error(422, "CHANGE_NOT_ALLOWED", "unsupported_action",
                               "The order conditions do not allow a change before departure.",
                               SRC_CHANGES, {"order_id": order.id})
        for sl in order.slices:
            for seg in sl.segments:
                if str(seg.departing_at)[:10] < self._today():
                    return self._error(422, "CHANGE_NOT_ALLOWED", "unsupported_action",
                                       "Slice %s has already departed (%s); voluntary conditions no longer apply."
                                       % (sl.id, seg.departing_at),
                                       SRC_CHANGES, {"order_id": order.id, "slice_id": sl.id,
                                                     "departing_at": seg.departing_at})

        due = Decimal(str(change.change_total_amount))
        if due > Decimal("0.00"):
            if not isinstance(payment, dict):
                return self._error(400, "VALIDATION_ERROR", "validation_error",
                                   "payment is required to confirm a change with a positive change_total_amount.",
                                   SRC_CHANGES, {"order_change_id": change.id})
            try:
                submitted = Decimal(str(payment.get("amount")))
            except Exception:
                return self._error(400, "VALIDATION_ERROR", "validation_error",
                                   "Payment amount must be a decimal value.",
                                   SRC_CHANGES, {"amount": payment.get("amount")})
            if payment.get("currency") != change.change_total_currency:
                return self._error(422, "PAYMENT_AMOUNT_MISMATCH", "validation_error",
                                   "Payment currency %s does not match %s."
                                   % (payment.get("currency"), change.change_total_currency),
                                   SRC_CHANGES, {"currency": payment.get("currency"),
                                                 "expected_currency": change.change_total_currency})
            if submitted != due:
                return self._error(422, "PAYMENT_AMOUNT_MISMATCH", "validation_error",
                                   "Payment amount %s %s does not match change_total_amount %s %s."
                                   % (_money(submitted), change.change_total_currency,
                                      change.change_total_amount, change.change_total_currency),
                                   SRC_CHANGES, {"submitted_amount": _money(submitted),
                                                 "expected_amount": change.change_total_amount})
            ptype = payment.get("type")
            if ptype not in self.config.desk_profile.allowed_payment_types \
                    and ptype != "airline_credit":
                return self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                                   "Payment type %s is not permitted for this account." % (ptype,),
                                   SRC_CHANGES, {"type": ptype})

        now = self._now()
        remove_ids = [sl.id for sl in change.slices.remove]
        kept = [sl for sl in order.slices if sl.id not in remove_ids]
        order.slices = kept + [sl.model_copy(deep=True) for sl in change.slices.add]
        order.total_amount = change.new_total_amount
        order.total_currency = change.new_total_currency
        order.updated_at = now
        order.synced_at = now
        order.documents = order.documents + self._issue_tickets(order)

        change.confirmed_at = now
        change.updated_at = now

        self._event("order_change.confirmed", order_id=order.id, payload_ref=change.id)
        self._event("order.ticketed", order_id=order.id, payload_ref=order.id)

        data = change.model_dump()
        if due > Decimal("0.00") and isinstance(payment, dict):
            data["payment"] = {
                "type": payment.get("type"),
                "amount": _money(due),
                "currency": payment.get("currency"),
            }
        data["order"] = {
            "id": order.id,
            "booking_reference": order.booking_reference,
            "total_amount": order.total_amount,
            "total_currency": order.total_currency,
            "available_actions": list(order.available_actions),
            "slices": [sl.model_dump() for sl in order.slices],
        }
        return {"data": data}

    @tool
    def list_order_changes(self, order_id: Optional[str] = None, limit: int = 20) -> dict:
        """List the reissues recorded against one order, most recent first.

        Args:
            order_id: ord_* whose changes are listed.
            limit: Maximum number of changes returned.

        Returns:
            Dictionary with the order id and its order changes.
        """
        order = self._find_order(order_id)
        if order is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (order_id,),
                               SRC_CHANGES, {"order_id": order_id})
        size = limit if isinstance(limit, int) and limit > 0 else 20
        changes = [self.config.order_changes[cid]
                   for cid in sorted(self.config.order_changes)
                   if self.config.order_changes[cid].order_id == order.id]
        changes.sort(key=lambda c: (c.created_at, c.id), reverse=True)
        return {
            "order_id": order.id,
            "changes": [
                {
                    "id": c.id,
                    "order_id": c.order_id,
                    "selected_order_change_offer_id": c.selected_order_change_offer_id,
                    "change_total_amount": c.change_total_amount,
                    "change_total_currency": c.change_total_currency,
                    "penalty_total_amount": c.penalty_total_amount,
                    "penalty_total_currency": c.penalty_total_currency,
                    "new_total_amount": c.new_total_amount,
                    "new_total_currency": c.new_total_currency,
                    "refund_to": c.refund_to,
                    "created_at": c.created_at,
                    "expires_at": c.expires_at,
                    "confirmed_at": c.confirmed_at,
                }
                for c in changes[:size]
            ],
        }

    # -- cancellation workflow ---------------------------------------------

    def _cancellation_public(self, cancellation: OrderCancellation) -> dict:
        return cancellation.model_dump()

    @tool
    def create_order_cancellation(self, order_id: Optional[str] = None) -> dict:
        """Obtain a refund quote for an order so the amount and destination can be reviewed.

        Args:
            order_id: ord_* order to quote for cancellation.

        Returns:
            Dictionary with the unconfirmed cancellation quote and any airline credits to be minted.
        """
        order = self._find_order(order_id)
        if order is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (order_id,),
                               SRC_CANCELLATIONS, {"order_id": order_id})
        if order.cancelled_at is not None:
            return self._error(409, "ORDER_ALREADY_CANCELLED", "order_not_cancellable",
                               "Order %s has already been cancelled." % (order.id,),
                               SRC_CANCELLATIONS, {"order_id": order.id})
        if "cancel" not in order.available_actions:
            return self._error(409, "ORDER_NOT_CANCELLABLE", "order_not_cancellable",
                               "This order cannot be cancelled: cancel is not in available_actions.",
                               SRC_CANCELLATIONS, {"order_id": order.id,
                                                   "available_actions": list(order.available_actions)})

        currency = order.total_currency
        awaiting = self._effective_awaiting(order)
        refund_rule = order.conditions.refund_before_departure

        credits: List[AirlineCredit] = []
        if awaiting:
            refund_amount = "0.00"
            refund_to = "awaiting_payment"
        elif refund_rule is None or not refund_rule.allowed:
            refund_amount = "0.00"
            refund_to = "original_form_of_payment"
        else:
            penalty = Decimal(str(refund_rule.penalty_amount or "0.00"))
            gross = Decimal(str(order.total_amount))
            net = gross - penalty
            if net < Decimal("0.00"):
                net = Decimal("0.00")
            refund_amount = _money(net)
            refund_to = "airline_credits" if order.owner.iata_code in CREDIT_CARRIERS \
                else "original_form_of_payment"

        if refund_to == "airline_credits" and Decimal(refund_amount) > Decimal("0.00") and order.passengers:
            count = len(order.passengers)
            share = _dec(Decimal(refund_amount) / count)
            allocated = Decimal("0.00")
            for index, passenger in enumerate(order.passengers):
                if index == count - 1:
                    amount = _dec(Decimal(refund_amount) - allocated)
                else:
                    amount = share
                allocated += amount
                credits.append(AirlineCredit(
                    id=None,
                    passenger_id=passenger.id,
                    credit_name="Duffel Travel Credit",
                    credit_amount=_money(amount),
                    credit_currency=currency,
                    credit_code=None,
                    order_id=order.id,
                    order_cancellation_id=None,
                    expires_at=None,
                    status="pending",
                ))

        cancellation_id = self._new_id("ore")
        now = self._now()
        cancellation = OrderCancellation(
            id=cancellation_id,
            order_id=order.id,
            refund_amount=refund_amount,
            refund_currency=currency,
            refund_to=refund_to,
            expires_at=self._add_hours(now, self._windows().order_cancellation_quote_expiry_hours),
            confirmed_at=None,
            created_at=now,
            live_mode=False,
            airline_credits=credits,
        )
        self.config.order_cancellations[cancellation_id] = cancellation
        self._event("order_cancellation.quoted", order_id=order.id, payload_ref=cancellation_id)
        return {"data": self._cancellation_public(cancellation)}

    @tool
    def confirm_order_cancellation(self, order_cancellation_id: Optional[str] = None) -> dict:
        """Cancel the order with the airline, bind the refund destination and mint any credits.

        Args:
            order_cancellation_id: ore_* quote to confirm.

        Returns:
            Dictionary with the confirmed cancellation, its credits and the updated order summary.
        """
        cancellation = self.config.order_cancellations.get(str(order_cancellation_id)) \
            if order_cancellation_id else None
        if cancellation is None:
            return self._error(404, "ORDER_CANCELLATION_NOT_FOUND", "order_not_found",
                               "No order cancellation found with id %s." % (order_cancellation_id,),
                               SRC_CANCELLATIONS, {"order_cancellation_id": order_cancellation_id})

        order = self._find_order(cancellation.order_id)
        if order is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (cancellation.order_id,),
                               SRC_CANCELLATIONS, {"order_id": cancellation.order_id})
        if order.cancelled_at is not None and cancellation.confirmed_at is None:
            return self._error(409, "ORDER_ALREADY_CANCELLED", "order_not_cancellable",
                               "Order %s has already been cancelled." % (order.id,),
                               SRC_CANCELLATIONS, {"order_id": order.id})

        pendings = [self.config.order_cancellations[cid]
                    for cid in sorted(self.config.order_cancellations)
                    if self.config.order_cancellations[cid].order_id == order.id
                    and self.config.order_cancellations[cid].confirmed_at is None]
        if pendings:
            latest = sorted(pendings, key=lambda c: (c.created_at, c.id))[-1]
            if latest.id != cancellation.id:
                return self._error(409, "ORDER_CANCELLATION_STALE", "order_cancellation_stale",
                                   "You can only confirm the most recent order cancellation you have created "
                                   "for this order.",
                                   SRC_CANCELLATIONS, {"order_id": order.id,
                                                       "latest_order_cancellation_id": latest.id})
        if cancellation.confirmed_at is not None:
            return self._error(409, "ORDER_CANCELLATION_STALE", "order_cancellation_stale",
                               "Order cancellation %s has already been confirmed." % (cancellation.id,),
                               SRC_CANCELLATIONS, {"order_id": order.id,
                                                   "order_cancellation_id": cancellation.id})
        if self._is_past(cancellation.expires_at):
            return self._error(409, "CANCELLATION_QUOTE_EXPIRED", "order_cancellation_stale",
                               "Order cancellation quote %s expired at %s; request a fresh quote."
                               % (cancellation.id, cancellation.expires_at),
                               SRC_CANCELLATIONS, {"order_id": order.id,
                                                   "order_cancellation_id": cancellation.id,
                                                   "expires_at": cancellation.expires_at})

        now = self._now()
        minted = []
        if cancellation.refund_to == "airline_credits" and cancellation.airline_credits:
            for preview in cancellation.airline_credits:
                credit_id = self._new_id("acd")
                code = "%013d" % (1000000000000 + (self.config.counters.get("acd", 1) - 1) * 7 + 3)
                expiry = _add_months(self._today(), self._windows().max_airline_credit_validity_months)
                credit = AirlineCredit(
                    id=credit_id,
                    passenger_id=preview.passenger_id,
                    credit_name=preview.credit_name,
                    credit_amount=preview.credit_amount,
                    credit_currency=preview.credit_currency,
                    credit_code=code,
                    order_id=order.id,
                    order_cancellation_id=cancellation.id,
                    expires_at=expiry,
                    status="issued",
                )
                self.config.airline_credits[credit_id] = credit
                minted.append(credit)
                self._event("airline_credit.issued", order_id=order.id, payload_ref=credit_id)
            cancellation.airline_credits = [c.model_copy(deep=True) for c in minted]

        cancellation.confirmed_at = now
        order.cancelled_at = now
        order.available_actions = []
        order.updated_at = now
        order.synced_at = now
        order.cancellation = cancellation.model_copy(deep=True)

        self._event("order_cancellation.confirmed", order_id=order.id, payload_ref=cancellation.id)

        data = self._cancellation_public(cancellation)
        data["order"] = {
            "id": order.id,
            "booking_reference": order.booking_reference,
            "cancelled_at": order.cancelled_at,
            "available_actions": list(order.available_actions),
        }
        return {"data": data}

    @tool
    def list_order_cancellations(self, order_id: Optional[str] = None, limit: int = 50,
                                 after: Optional[str] = None, before: Optional[str] = None) -> dict:
        """List cancellation quotes and confirmations for one order or for the whole desk.

        Args:
            order_id: ord_* to scope to; omit for account-wide.
            limit: Page size, at most 200.
            after: Cursor holding the last id of the previous page.
            before: Cursor holding the first id of the next page.

        Returns:
            Dictionary with meta pagination and the cancellation rows.
        """
        if order_id is not None and self._find_order(order_id) is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (order_id,),
                               SRC_CANCELLATIONS, {"order_id": order_id})
        size = limit if isinstance(limit, int) and limit > 0 else 50
        size = min(size, 200)
        rows = []
        for cid in sorted(self.config.order_cancellations):
            cancellation = self.config.order_cancellations[cid]
            if order_id is not None and cancellation.order_id != str(order_id):
                continue
            rows.append({
                "id": cancellation.id,
                "order_id": cancellation.order_id,
                "live_mode": cancellation.live_mode,
                "refund_to": cancellation.refund_to,
                "refund_currency": cancellation.refund_currency,
                "refund_amount": cancellation.refund_amount,
                "created_at": cancellation.created_at,
                "expires_at": cancellation.expires_at,
                "confirmed_at": cancellation.confirmed_at,
            })
        rows.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
        if after:
            ids = [row["id"] for row in rows]
            if after in ids:
                rows = rows[ids.index(after) + 1:]
        if before:
            ids = [row["id"] for row in rows]
            if before in ids:
                rows = rows[:ids.index(before)]
        return {"meta": {"limit": size, "after": after, "before": before}, "data": rows[:size]}

    # -- airline initiated changes -----------------------------------------

    @tool
    def create_airline_initiated_change(self, order_id: Optional[str] = None,
                                        resolution: str = "automatic") -> dict:
        """Record an involuntary airline schedule change detected for a live order.

        This is how an aic_* record enters the desk: the carrier moves a flight, the change is
        detected against the order, and it then has to be accepted programmatically or reported
        back with update.

        Args:
            order_id: ord_* ticketed order affected by the schedule change.
            resolution: automatic when the change can be accepted programmatically with available
                actions accept, cancel and change; manual when the carrier only exposes update and
                the action has to be completed in the carrier's own res system.

        Returns:
            Dictionary with the recorded airline initiated change, its added and removed slices,
            the action_taken null until it is resolved, and the affected order summary.
        """
        order = self._find_order(order_id)
        if order is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (order_id,),
                               SRC_AIC, {"order_id": order_id})
        if order.cancelled_at is not None:
            return self._error(409, "ORDER_ALREADY_CANCELLED", "unsupported_action",
                               "Order %s is cancelled; no schedule change can be recorded." % (order.id,),
                               SRC_AIC, {"order_id": order.id})
        mode = str(resolution or "automatic")
        if mode not in ("automatic", "manual"):
            return self._error(400, "VALIDATION_ERROR", "validation_error",
                               "resolution must be automatic or manual.",
                               SRC_AIC, {"resolution": resolution})
        if order.type == "hold" and order.payment_status.awaiting_payment:
            return self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                               "Unpaid hold order %s is not notified of schedule changes until it is paid."
                               % (order.id,),
                               SRC_AIC, {"order_id": order.id})
        if not order.slices:
            return self._error(422, "UNSUPPORTED_ACTION", "unsupported_action",
                               "Order %s carries no slices to reschedule." % (order.id,),
                               SRC_AIC, {"order_id": order.id})

        change_id = self._new_id("aic")
        sequence = self.config.counters.get("aic", 1)
        shift_hours = 24 + (sequence % 3) * 6
        removed = [sl.model_copy(deep=True) for sl in order.slices]
        added = self._reschedule_slices(order.slices, shift_hours)

        if mode == "manual":
            actions = ["update"]
            ticket = {
                "travel_agent": self.config.desk_profile.organization_name,
                "carrier": order.owner.name,
                "instructions": "Complete the reissue in the carrier res system, then report the action "
                                "taken with update.",
            }
        else:
            actions = ["accept", "cancel", "change"]
            ticket = None

        now = self._now()
        change = AirlineInitiatedChange(
            id=change_id,
            order_id=order.id,
            created_at=now,
            updated_at=now,
            added=added,
            removed=removed,
            available_actions=actions,
            action_taken=None,
            action_taken_at=None,
            travel_agent_ticket=ticket,
        )
        self.config.airline_initiated_changes[change_id] = change

        self._event("airline_initiated_change.created", order_id=order.id, payload_ref=change_id,
                    origin="airline", source_system="airline_res_system")

        data = change.model_dump()
        data["order"] = {
            "id": order.id,
            "booking_reference": order.booking_reference,
            "type": order.type,
            "awaiting_payment": self._effective_awaiting(order),
            "slices": [sl.model_dump() for sl in order.slices],
        }
        return {"data": data}

    @tool
    def list_airline_initiated_changes(self, order_id: Optional[str] = None, limit: int = 50,
                                       after: Optional[str] = None, before: Optional[str] = None) -> dict:
        """List the involuntary schedule changes recorded for one order or for the whole desk.

        Args:
            order_id: ord_* to scope to; omit for account-wide.
            limit: Page size.
            after: Cursor holding the last id of the previous page.
            before: Cursor holding the first id of the next page.

        Returns:
            Dictionary with meta pagination and the airline initiated change rows.
        """
        if order_id is not None:
            order = self._find_order(order_id)
            if order is None:
                return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                                   "No order found with id %s." % (order_id,),
                                   SRC_AIC, {"order_id": order_id})
            if order.type == "hold" and order.payment_status.awaiting_payment:
                return {
                    "meta": {"limit": limit, "after": after, "before": before},
                    "data": [],
                    "note": "Held orders are not notified of schedule changes until they have been paid "
                            "(https://duffel.com/docs/guides/holding-flights-and-paying-later).",
                }
        size = limit if isinstance(limit, int) and limit > 0 else 50
        rows = []
        for aid in sorted(self.config.airline_initiated_changes):
            change = self.config.airline_initiated_changes[aid]
            if order_id is not None and change.order_id != str(order_id):
                continue
            rows.append(change.model_dump())
        if after:
            ids = [row["id"] for row in rows]
            if after in ids:
                rows = rows[ids.index(after) + 1:]
        if before:
            ids = [row["id"] for row in rows]
            if before in ids:
                rows = rows[:ids.index(before)]
        return {"meta": {"limit": size, "after": after, "before": before}, "data": rows[:size]}

    @tool
    def accept_airline_initiated_change(self, id: Optional[str] = None) -> dict:
        """Accept an airline schedule change so the order is protected and re-ticketed.

        Args:
            id: aic_* change to accept.

        Returns:
            Dictionary with the accepted change and the updated order summary.
        """
        change = self.config.airline_initiated_changes.get(str(id)) if id else None
        if change is None:
            return self._error(404, "AIRLINE_INITIATED_CHANGE_NOT_FOUND", "action_not_available",
                               "No airline initiated change found with id %s." % (id,),
                               SRC_AIC, {"airline_initiated_change_id": id})
        order = self._find_order(change.order_id)
        if order is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (change.order_id,),
                               SRC_AIC, {"order_id": change.order_id})
        if order.cancelled_at is not None:
            return self._error(409, "ORDER_ALREADY_CANCELLED", "unsupported_action",
                               "Order %s is cancelled; the schedule change cannot be accepted." % (order.id,),
                               SRC_AIC, {"order_id": order.id})
        if change.action_taken is not None:
            return self._error(409, "CHANGE_ALREADY_RESOLVED", "action_not_available",
                               "Airline initiated change %s was already %s." % (change.id, change.action_taken),
                               SRC_AIC, {"airline_initiated_change_id": change.id,
                                         "action_taken": change.action_taken})
        if "accept" not in change.available_actions:
            return self._error(409, "ACTION_NOT_AVAILABLE", "action_not_available",
                               "accept is not in available_actions for %s." % (change.id,),
                               SRC_AIC, {"airline_initiated_change_id": change.id,
                                         "available_actions": list(change.available_actions)})

        now = self._now()
        change.action_taken = "accepted"
        change.action_taken_at = now
        change.updated_at = now
        change.available_actions = [a for a in change.available_actions if a != "accept"]

        order.slices = [sl.model_copy(deep=True) for sl in change.added] or order.slices
        order.updated_at = now
        order.synced_at = now
        if order.type == "instant" or not order.payment_status.awaiting_payment:
            order.documents = order.documents + self._issue_tickets(order)

        self._event("airline_initiated_change.accepted", order_id=order.id, payload_ref=change.id)

        data = change.model_dump()
        data["order"] = {
            "id": order.id,
            "booking_reference": order.booking_reference,
            "documents": [d.model_dump() for d in order.documents],
        }
        return {"data": data}

    @tool
    def update_airline_initiated_change(self, id: Optional[str] = None, action_taken: Optional[str] = None) -> dict:
        """Report the action actually taken with the carrier for a change the desk cannot accept.

        Args:
            id: aic_* change to report against.
            action_taken: accepted, cancelled or changed.

        Returns:
            Dictionary with the updated airline initiated change.
        """
        change = self.config.airline_initiated_changes.get(str(id)) if id else None
        if change is None:
            return self._error(404, "AIRLINE_INITIATED_CHANGE_NOT_FOUND", "action_not_available",
                               "No airline initiated change found with id %s." % (id,),
                               SRC_AIC, {"airline_initiated_change_id": id})
        if action_taken not in ("accepted", "cancelled", "changed"):
            return self._error(400, "INVALID_ACTION_TAKEN", "validation_error",
                               "action_taken must be accepted, cancelled or changed.",
                               SRC_AIC, {"action_taken": action_taken})
        if "update" not in change.available_actions:
            return self._error(409, "ACTION_NOT_AVAILABLE", "action_not_available",
                               "update is not in available_actions for %s; this change is handled programmatically."
                               % (change.id,),
                               SRC_AIC, {"airline_initiated_change_id": change.id,
                                         "available_actions": list(change.available_actions)})

        now = self._now()
        change.action_taken = action_taken
        change.action_taken_at = now
        change.updated_at = now
        self._event("airline_initiated_change.reported", order_id=change.order_id, payload_ref=change.id)
        return {"data": change.model_dump()}

    # -- credits, deadlines, compliance ------------------------------------

    @tool
    def list_airline_credits(self, order_id: Optional[str] = None, passenger_id: Optional[str] = None,
                             status: Optional[str] = None, expires_before: Optional[str] = None,
                             limit: int = 50) -> dict:
        """List airline credits, including the codes owed to passengers and spendable credit ids.

        Args:
            order_id: Filter to credits minted by one order's cancellations.
            passenger_id: Filter to credits tied to one passenger.
            status: pending, issued, redeemed or expired.
            expires_before: ISO-8601 date; only credits expiring on or before it.
            limit: Maximum number of credits returned.

        Returns:
            Dictionary with the matching airline credits.
        """
        if status is not None and status not in ("pending", "issued", "redeemed", "expired"):
            return self._error(400, "INVALID_FILTER", "invalid_filter",
                               "status must be one of pending, issued, redeemed, expired.",
                               SRC_CREDITS, {"status": status})
        if expires_before is not None:
            try:
                date.fromisoformat(str(expires_before))
            except Exception:
                return self._error(400, "INVALID_FILTER", "invalid_filter",
                                   "expires_before must be an ISO-8601 date.",
                                   SRC_CREDITS, {"expires_before": expires_before})
        size = limit if isinstance(limit, int) and limit > 0 else 50
        rows = []
        for cid in sorted(self.config.airline_credits):
            credit = self.config.airline_credits[cid]
            if order_id is not None and credit.order_id != str(order_id):
                continue
            if passenger_id is not None and credit.passenger_id != str(passenger_id):
                continue
            if status is not None and (credit.status or "pending") != status:
                continue
            if expires_before is not None:
                if not credit.expires_at or credit.expires_at > str(expires_before):
                    continue
            rows.append({
                "id": credit.id,
                "passenger_id": credit.passenger_id,
                "credit_name": credit.credit_name,
                "credit_amount": credit.credit_amount,
                "credit_currency": credit.credit_currency,
                "credit_code": credit.credit_code,
                "status": credit.status,
                "expires_at": credit.expires_at,
                "order_id": credit.order_id,
                "order_cancellation_id": credit.order_cancellation_id,
            })
        return {"data": rows[:size]}

    @tool
    def list_deadlines(self, order_id: Optional[str] = None, category: Optional[str] = None,
                       horizon_hours: int = 72, include_overdue: bool = True) -> dict:
        """List the dated obligations of the desk or of one order, computed at read time.

        Args:
            order_id: ord_* to scope to; omit for the whole desk.
            category: Deadline category filter.
            horizon_hours: Only deadlines due within this many hours of the desk clock.
            include_overdue: Whether to include already-overdue deadlines.

        Returns:
            Dictionary with the simulated date and the matching deadlines.
        """
        valid_categories = [
            "offer_expiry", "price_guarantee", "payment_required_by", "order_change_offer_expiry",
            "order_change_confirmation", "order_cancellation_quote_expiry",
            "airline_initiated_change_response", "airline_credit_expiry",
        ]
        if category is not None and category not in valid_categories:
            return self._error(400, "UNKNOWN_CATEGORY", "validation_error",
                               "Unknown deadline category '%s'." % (category,),
                               "https://duffel.com/docs/api/overview/welcome", {"category": category})
        if order_id is not None and self._find_order(order_id) is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (order_id,),
                               SRC_ORDERS, {"order_id": order_id})

        rows = self._deadline_rows([str(order_id)] if order_id is not None else None)
        if category is not None:
            rows = [row for row in rows if row["category"] == category]
        horizon = horizon_hours if isinstance(horizon_hours, int) else 72
        filtered = []
        for row in rows:
            hours = self._hours_until(row["due_at"])
            if hours > horizon:
                continue
            if hours < 0 and not include_overdue:
                continue
            filtered.append(row)
        deadlines = self._ordered_deadlines(filtered)
        return {"as_of": self._today(), "deadlines": [d.model_dump() for d in deadlines]}

    @tool
    def check_order_compliance(self, order_id: Optional[str] = None, horizon_hours: int = 48) -> dict:
        """Reconcile an order or the whole desk against airline state and every derived clock.

        Args:
            order_id: ord_* to audit; omit for the whole desk.
            horizon_hours: How far ahead expiring clocks are reported.

        Returns:
            Dictionary with violations and warnings, each carrying code, message, source and entity.
        """
        if order_id is not None and self._find_order(order_id) is None:
            return self._error(404, "ORDER_NOT_FOUND", "order_not_found",
                               "No order found with id %s." % (order_id,),
                               SRC_ORDERS, {"order_id": order_id})
        horizon = horizon_hours if isinstance(horizon_hours, int) else 48

        scoped_orders = [str(order_id)] if order_id is not None else sorted(self.config.orders)
        violations = []
        warnings = []

        def add(bucket, code, message, source, entity_ref):
            bucket.append({
                "code": code,
                "message": message,
                "regulation_or_source": source,
                "entity_ref": entity_ref,
            })

        for oid in scoped_orders:
            order = self.config.orders.get(oid)
            if order is None:
                continue
            ps = order.payment_status

            if order.type == "hold" and ps.awaiting_payment and ps.payment_required_by \
                    and self._is_past(ps.payment_required_by):
                add(violations, "HOLD_ORDER_UNPAID_PAST_DEADLINE",
                    "Hold order %s passed payment_required_by %s without payment; the airline has released "
                    "the space and awaiting_payment is now false." % (order.id, ps.payment_required_by),
                    SRC_HOLD, order.id)

            if order.cancelled_at is None and not order.payment_status.awaiting_payment:
                if not any(d.type == "electronic_ticket" for d in order.documents):
                    add(violations, "MISSING_TICKET_DOCUMENT",
                        "Paid order %s has no document of type electronic_ticket." % (order.id,),
                        SRC_HOLD, order.id)

            unconfirmed = [self.config.order_cancellations[cid]
                           for cid in sorted(self.config.order_cancellations)
                           if self.config.order_cancellations[cid].order_id == order.id
                           and self.config.order_cancellations[cid].confirmed_at is None]
            confirmed = [self.config.order_cancellations[cid]
                         for cid in sorted(self.config.order_cancellations)
                         if self.config.order_cancellations[cid].order_id == order.id
                         and self.config.order_cancellations[cid].confirmed_at is not None]
            if len(unconfirmed) >= 2 or (unconfirmed and confirmed):
                newest = sorted(unconfirmed, key=lambda c: (c.created_at, c.id))[-1]
                add(warnings, "DUPLICATE_CANCELLATION_QUOTE",
                    "More than one unconfirmed cancellation quote exists for %s; only the most recent can be "
                    "confirmed (order_cancellation_stale)." % (order.id,),
                    SRC_CANCELLATIONS, newest.id)
            for cancellation in unconfirmed:
                if cancellation.expires_at and self._is_past(cancellation.expires_at):
                    add(violations, "CANCELLATION_QUOTE_EXPIRED",
                        "Cancellation quote %s for %s expired at %s; a fresh quote is required."
                        % (cancellation.id, order.id, cancellation.expires_at),
                        SRC_CANCELLATIONS, cancellation.id)

            pendings = [self.config.order_changes[cid]
                        for cid in sorted(self.config.order_changes)
                        if self.config.order_changes[cid].order_id == order.id
                        and self.config.order_changes[cid].confirmed_at is None]
            if pendings:
                newest = sorted(pendings, key=lambda c: (c.created_at, c.id))[-1]
                for change in pendings:
                    if self._is_past(change.expires_at):
                        add(violations, "ORDER_CHANGE_EXPIRED",
                            "Pending order change %s for %s expired at %s; the change must be re-quoted."
                            % (change.id, order.id, change.expires_at),
                            SRC_CHANGES, change.id)
                    elif change.id != newest.id:
                        add(warnings, "ORDER_CHANGE_STALE",
                            "Pending order change %s for %s was superseded by %s; only the most recent can be "
                            "confirmed (ORDER_CHANGE_STALE)." % (change.id, order.id, newest.id),
                            SRC_CHANGES, change.id)

            for aid in sorted(self.config.airline_initiated_changes):
                aic = self.config.airline_initiated_changes[aid]
                if aic.order_id != order.id or aic.action_taken is not None:
                    continue
                if not ("accept" in aic.available_actions or "update" in aic.available_actions):
                    continue
                due = self._add_hours(aic.created_at, self._windows().airline_initiated_change_response_hours)
                if self._is_past(due):
                    add(violations, "AIRLINE_INITIATED_CHANGE_UNRESOLVED",
                        "Airline initiated change %s on %s is still unresolved past %s."
                        % (aic.id, order.id, due),
                        SRC_AIC, aic.id)

            offer = self.config.offers.get(order.offer_id) if order.offer_id else None
            if offer is not None:
                maxima = {svc.id: svc.maximum_quantity for svc in offer.available_services}
                for service in order.services:
                    limit_value = maxima.get(service.id)
                    if limit_value is not None and service.quantity > limit_value:
                        add(violations, "SERVICE_QUANTITY_EXCEEDED",
                            "Booked quantity %d of service %s exceeds the offer maximum_quantity %d."
                            % (service.quantity, service.id, limit_value),
                            SRC_ORDERS, service.id)

            for crid in sorted(self.config.airline_credits):
                credit = self.config.airline_credits[crid]
                if credit.order_id != order.id or credit.status != "issued" or not credit.expires_at:
                    continue
                days = (date.fromisoformat(credit.expires_at) - date.fromisoformat(self._today())).days
                if days * 24 <= horizon:
                    add(warnings, "AIRLINE_CREDIT_EXPIRING",
                        "Airline credit %s (code %s, %s %s) expires %s and has not been redeemed."
                        % (credit.id, credit.credit_code, credit.credit_amount, credit.credit_currency,
                           credit.expires_at),
                        SRC_CREDITS, credit.id)

            if order.cancelled_at is None:
                for sl in order.slices:
                    closed = any(str(seg.departing_at)[:10] < self._today() for seg in sl.segments)
                    allowed = (order.conditions.refund_before_departure is not None
                               and order.conditions.refund_before_departure.allowed)
                    if closed and allowed:
                        first = min(seg.departing_at for seg in sl.segments)
                        add(warnings, "POST_DEPARTURE_SERVICING_WINDOW_CLOSED",
                            "voluntary change/refund conditions no longer apply: a flight in %s has departed (%s)."
                            % (order.id, first),
                            "https://duffel.com/docs/guides/displaying-offer-and-order-conditions", sl.id)

        return {
            "as_of": self._today(),
            "scope": {"order_id": str(order_id) if order_id is not None else None},
            "violations": violations,
            "warnings": warnings,
        }


TOOL_CLASS = AirlineOrderTicketingDesk
