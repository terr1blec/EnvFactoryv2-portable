"""StayFinder — Toronto lodging network room-offer and inventory desk."""

from __future__ import annotations

import functools
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

PROPERTY_TZ = "America/Toronto"
OFFER_CURRENCY = "CAD"
OFFER_LIFETIME_HOURS = 24
OFFER_ID_PREFIX = "SF-"
CHECK_ID_PREFIX = "RV-"

BOARD_TYPES = ["ROOM_ONLY", "BREAKFAST", "HALF_BOARD"]
ROOM_CATEGORIES = ["STANDARD_ROOM", "DELUXE_ROOM", "SUITE"]
BED_TYPES = ["KING", "QUEEN", "TWIN"]
OFFER_STATUSES = ["issued", "expired", "withdrawn"]
REVALIDATION_RESULTS = [
    "confirmed",
    "amount_changed",
    "expired",
    "withdrawn",
    "sold_out",
    "rate_plan_superseded",
    "invalid_party",
    "invalid_dates",
]
AVAILABILITY_STATUSES = ["available", "sold_out", "closed"]

OPENING_INSTANT = "2026-07-20T14:00:00+00:00"

AUTHORING_POLICY = {
    "seed": [
        "/hotels",
        "/room_types",
        "/rate_plans",
        "/room_availability",
    ],
    "advance": ["/room_availability"],
    "protected": [
        "/room_offers",
        "/revalidation_checks",
        "/offer_seq",
        "/check_seq",
    ],
    "collections": {
        "/hotels": {"key": "hotel_id"},
        "/room_types": {"key": "room_type_key"},
        "/room_availability": {"key": "availability_id"},
    },
}

# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class Hotel(BaseModel):
    hotel_id: str = Field(description="Amadeus-style 8-character property code.")
    name: str = Field(description="Property display name.")
    chain_code: str = Field(description="Two-character chain code.")
    city_code: str = Field(description="IATA city code; Toronto is YTO.")
    country_code: str = Field(description="ISO country code.")
    timezone: str = Field(default=PROPERTY_TZ, description="Property IANA time zone.")
    latitude: float = Field(description="Property latitude.")
    longitude: float = Field(description="Property longitude.")
    rating: str = Field(description="Property rating as a string.")
    check_in_time: str = Field(description="Local wall-clock check-in time HH:MM.")
    check_out_time: str = Field(description="Local wall-clock check-out time HH:MM.")
    amenities: List[str] = Field(default_factory=list, description="Amenity codes.")
    status: Literal["active", "inactive"] = Field(default="active")


class RoomType(BaseModel):
    room_type_key: str = Field(description="Composite hotel_id + ':' + room_type_code.")
    hotel_id: str
    room_type_code: str
    category: Literal["STANDARD_ROOM", "DELUXE_ROOM", "SUITE"]
    beds: int = Field(ge=0)
    bed_type: Literal["KING", "QUEEN", "TWIN"]
    max_adults: int = Field(ge=0)
    max_occupancy: int = Field(ge=0)
    description: str
    rate_multiplier: str


class RatePlan(BaseModel):
    rate_plan_key: str = Field(description="Composite rate_plan_code + ':' + version.")
    rate_plan_code: str
    version: int = Field(ge=1)
    label: str
    board_type: Literal["ROOM_ONLY", "BREAKFAST", "HALF_BOARD"]
    refundable: bool
    free_cancellation_hours_before_check_in: Optional[int] = None
    nightly_rate: str
    cancellation_penalty_amount: str
    penalty_applies_inside_window: bool
    min_nights: int = Field(ge=1)
    max_nights: int = Field(ge=1)
    status: Literal["current", "superseded"] = "current"
    superseded_by_version: Optional[int] = None
    published_at: str


class RoomAvailability(BaseModel):
    availability_id: str = Field(description="Opaque observation identifier.")
    hotel_id: str
    room_type_code: str
    stay_date: str = Field(description="Single night date YYYY-MM-DD, property local.")
    rooms_remaining: int = Field(ge=0)
    status: Literal["available", "sold_out", "closed"]
    as_of: str
    reason: str
    superseded: bool = False


class PriceChange(BaseModel):
    start_date: str
    end_date: str
    base: str
    total: str


class PriceVariations(BaseModel):
    average: str
    changes: List[PriceChange] = Field(default_factory=list)


class Price(BaseModel):
    currency: str
    base: str
    total: str
    variations: PriceVariations


class RoomOffer(BaseModel):
    offer_id: str
    issued_at: str
    expires_at: str
    status: Literal["issued", "expired", "withdrawn"] = "issued"
    hotel_id: str
    room_type_code: str
    rate_plan_code: str
    rate_plan_version: int
    check_in_date: str
    check_out_date: str
    nights: int = Field(ge=1)
    adults: int = Field(ge=0)
    children: int = Field(ge=0)
    rooms: int = Field(ge=1)
    currency_code: str
    price: Price
    rooms_remaining_at_issuance: int = Field(ge=0)
    availability_status: Literal["available", "sold_out", "closed"]
    free_cancellation_deadline: Optional[str] = None
    cancellation_penalty_amount: str
    board_type: Literal["ROOM_ONLY", "BREAKFAST", "HALF_BOARD"]
    refundable: bool
    penalty_applies_inside_window: bool
    reissued_from: Optional[str] = None
    reissue_reason: Optional[str] = None
    withdrawal_reason: Optional[str] = None
    withdrawn_at: Optional[str] = None


class RevalidationCheck(BaseModel):
    check_id: str
    offer_id: str
    checked_at: str
    rooms: int = Field(ge=1)
    expected_total: str
    expected_currency: str
    confirmed_total: str
    confirmed_currency: str
    current_total: Optional[str] = None
    rate_plan_version_checked: int
    current_rate_plan_version: int
    check_in_date: str
    check_out_date: str
    result: Literal[
        "confirmed",
        "amount_changed",
        "expired",
        "withdrawn",
        "sold_out",
        "rate_plan_superseded",
        "invalid_party",
        "invalid_dates",
    ]
    reasons: List[str] = Field(default_factory=list)


class MainModel(BaseModel):
    current_time: str = OPENING_INSTANT
    hotels: Dict[str, Hotel] = Field(default_factory=dict)
    room_types: Dict[str, RoomType] = Field(default_factory=dict)
    rate_plans: Dict[str, RatePlan] = Field(default_factory=dict)
    room_availability: Dict[str, RoomAvailability] = Field(default_factory=dict)
    room_offers: Dict[str, RoomOffer] = Field(default_factory=dict)
    revalidation_checks: Dict[str, RevalidationCheck] = Field(default_factory=dict)
    offer_seq: int = 0
    check_seq: int = 0


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------

_HOTELS = [
    Hotel(
        hotel_id="TCYTO101",
        name="Harbourfront Grand Hotel",
        chain_code="TC",
        city_code="YTO",
        country_code="CA",
        timezone=PROPERTY_TZ,
        latitude=43.6408,
        longitude=-79.3817,
        rating="4",
        check_in_time="15:00",
        check_out_time="11:00",
        amenities=["WIFI", "GYM", "RESTAURANT"],
        status="active",
    ),
    Hotel(
        hotel_id="TCYTO102",
        name="King Street Loft Suites",
        chain_code="TC",
        city_code="YTO",
        country_code="CA",
        timezone=PROPERTY_TZ,
        latitude=43.6465,
        longitude=-79.3891,
        rating="4",
        check_in_time="16:00",
        check_out_time="11:00",
        amenities=["WIFI", "KITCHEN"],
        status="active",
    ),
    Hotel(
        hotel_id="TCYTO103",
        name="Queens Quay Inn",
        chain_code="QI",
        city_code="YTO",
        country_code="CA",
        timezone=PROPERTY_TZ,
        latitude=43.6387,
        longitude=-79.3830,
        rating="3",
        check_in_time="15:00",
        check_out_time="11:00",
        amenities=["WIFI", "BREAKFAST_ROOM"],
        status="active",
    ),
    Hotel(
        hotel_id="TCYTO104",
        name="Distillery District Lodge",
        chain_code="TC",
        city_code="YTO",
        country_code="CA",
        timezone=PROPERTY_TZ,
        latitude=43.6503,
        longitude=-79.3596,
        rating="3",
        check_in_time="15:00",
        check_out_time="11:00",
        amenities=["WIFI", "PARKING"],
        status="active",
    ),
]

_ROOM_TYPES = [
    RoomType(
        room_type_key="TCYTO101:A1K",
        hotel_id="TCYTO101",
        room_type_code="A1K",
        category="DELUXE_ROOM",
        beds=1,
        bed_type="KING",
        max_adults=2,
        max_occupancy=2,
        description="Deluxe Room, 1 King Bed",
        rate_multiplier="1.00",
    ),
    RoomType(
        room_type_key="TCYTO101:A2Q",
        hotel_id="TCYTO101",
        room_type_code="A2Q",
        category="STANDARD_ROOM",
        beds=2,
        bed_type="QUEEN",
        max_adults=4,
        max_occupancy=4,
        description="Standard Room, 2 Queen Beds",
        rate_multiplier="0.92",
    ),
    RoomType(
        room_type_key="TCYTO101:S1K",
        hotel_id="TCYTO101",
        room_type_code="S1K",
        category="SUITE",
        beds=1,
        bed_type="KING",
        max_adults=3,
        max_occupancy=3,
        description="Corner Suite, 1 King Bed",
        rate_multiplier="1.35",
    ),
    RoomType(
        room_type_key="TCYTO102:A1K",
        hotel_id="TCYTO102",
        room_type_code="A1K",
        category="DELUXE_ROOM",
        beds=1,
        bed_type="KING",
        max_adults=2,
        max_occupancy=2,
        description="Loft Deluxe, 1 King Bed",
        rate_multiplier="1.10",
    ),
    RoomType(
        room_type_key="TCYTO102:A2Q",
        hotel_id="TCYTO102",
        room_type_code="A2Q",
        category="STANDARD_ROOM",
        beds=2,
        bed_type="QUEEN",
        max_adults=4,
        max_occupancy=4,
        description="Loft Standard, 2 Queen Beds",
        rate_multiplier="1.00",
    ),
    RoomType(
        room_type_key="TCYTO102:S1K",
        hotel_id="TCYTO102",
        room_type_code="S1K",
        category="SUITE",
        beds=1,
        bed_type="KING",
        max_adults=3,
        max_occupancy=3,
        description="Loft Suite, 1 King Bed",
        rate_multiplier="1.45",
    ),
    RoomType(
        room_type_key="TCYTO103:A1K",
        hotel_id="TCYTO103",
        room_type_code="A1K",
        category="DELUXE_ROOM",
        beds=1,
        bed_type="KING",
        max_adults=2,
        max_occupancy=2,
        description="Inn Deluxe, 1 King Bed",
        rate_multiplier="0.85",
    ),
    RoomType(
        room_type_key="TCYTO103:A1T",
        hotel_id="TCYTO103",
        room_type_code="A1T",
        category="STANDARD_ROOM",
        beds=2,
        bed_type="TWIN",
        max_adults=2,
        max_occupancy=2,
        description="Inn Standard, 2 Twin Beds",
        rate_multiplier="0.80",
    ),
    RoomType(
        room_type_key="TCYTO104:A2Q",
        hotel_id="TCYTO104",
        room_type_code="A2Q",
        category="STANDARD_ROOM",
        beds=2,
        bed_type="QUEEN",
        max_adults=4,
        max_occupancy=4,
        description="Lodge Standard, 2 Queen Beds",
        rate_multiplier="0.88",
    ),
]

_RATE_PLANS = [
    RatePlan(
        rate_plan_key="FLEX48:1",
        rate_plan_code="FLEX48",
        version=1,
        label="Flexible 48-hour cancellation",
        board_type="ROOM_ONLY",
        refundable=True,
        free_cancellation_hours_before_check_in=48,
        nightly_rate="289.00",
        cancellation_penalty_amount="289.00",
        penalty_applies_inside_window=True,
        min_nights=1,
        max_nights=7,
        status="current",
        superseded_by_version=None,
        published_at=OPENING_INSTANT,
    ),
    RatePlan(
        rate_plan_key="FLEX24:1",
        rate_plan_code="FLEX24",
        version=1,
        label="Flexible 24-hour cancellation",
        board_type="BREAKFAST",
        refundable=True,
        free_cancellation_hours_before_check_in=24,
        nightly_rate="329.00",
        cancellation_penalty_amount="329.00",
        penalty_applies_inside_window=True,
        min_nights=1,
        max_nights=7,
        status="current",
        superseded_by_version=None,
        published_at=OPENING_INSTANT,
    ),
    RatePlan(
        rate_plan_key="SAVER:1",
        rate_plan_code="SAVER",
        version=1,
        label="Advance purchase, non-refundable",
        board_type="HALF_BOARD",
        refundable=False,
        free_cancellation_hours_before_check_in=None,
        nightly_rate="239.00",
        cancellation_penalty_amount="0.00",
        penalty_applies_inside_window=False,
        min_nights=2,
        max_nights=7,
        status="current",
        superseded_by_version=None,
        published_at=OPENING_INSTANT,
    ),
]

# hotel_id, room_type_code, stay_date, rooms_remaining, status, reason
_AVAILABILITY_SEED = [
    ("TCYTO101", "A1K", "2026-09-18", 4, "available", "Opening inventory observation"),
    ("TCYTO101", "A1K", "2026-09-19", 2, "available", "Opening inventory observation"),
    ("TCYTO101", "A2Q", "2026-09-18", 5, "available", "Opening inventory observation"),
    ("TCYTO101", "A2Q", "2026-09-19", 3, "available", "Opening inventory observation"),
    ("TCYTO101", "S1K", "2026-09-18", 2, "available", "Opening inventory observation"),
    ("TCYTO101", "S1K", "2026-09-19", 1, "available", "Opening inventory observation"),
    ("TCYTO102", "A1K", "2026-09-18", 3, "available", "Opening inventory observation"),
    ("TCYTO102", "A1K", "2026-09-19", 3, "available", "Opening inventory observation"),
    ("TCYTO102", "A2Q", "2026-09-18", 2, "available", "Opening inventory observation"),
    ("TCYTO102", "A2Q", "2026-09-19", 0, "sold_out", "Opening inventory observation"),
    ("TCYTO102", "S1K", "2026-09-18", 2, "available", "Opening inventory observation"),
    ("TCYTO102", "S1K", "2026-09-19", 2, "available", "Opening inventory observation"),
    ("TCYTO103", "A1K", "2026-09-18", 6, "available", "Opening inventory observation"),
    ("TCYTO103", "A1K", "2026-09-19", 4, "available", "Opening inventory observation"),
    ("TCYTO103", "A1T", "2026-09-18", 3, "available", "Opening inventory observation"),
    ("TCYTO103", "A1T", "2026-09-19", 3, "available", "Opening inventory observation"),
    ("TCYTO104", "A2Q", "2026-09-18", 4, "available", "Opening inventory observation"),
    ("TCYTO104", "A2Q", "2026-09-19", 4, "available", "Opening inventory observation"),
]


def _opening_state() -> dict:
    hotels = {h.hotel_id: h for h in _HOTELS}
    room_types = {r.room_type_key: r for r in _ROOM_TYPES}
    rate_plans = {p.rate_plan_key: p for p in _RATE_PLANS}
    availability: Dict[str, RoomAvailability] = {}
    for idx, (hotel_id, code, stay_date, remaining, status, reason) in enumerate(
        _AVAILABILITY_SEED, start=1
    ):
        key = f"AV-{idx:04d}"
        availability[key] = RoomAvailability(
            availability_id=key,
            hotel_id=hotel_id,
            room_type_code=code,
            stay_date=stay_date,
            rooms_remaining=remaining,
            status=status,
            as_of=OPENING_INSTANT,
            reason=reason,
            superseded=False,
        )
    return {
        "current_time": OPENING_INSTANT,
        "hotels": hotels,
        "room_types": room_types,
        "rate_plans": rate_plans,
        "room_availability": availability,
        "room_offers": {},
        "revalidation_checks": {},
        "offer_seq": 0,
        "check_seq": 0,
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        err = {"code": self.code, "message": self.message}
        if self.field is not None:
            err["field"] = self.field
        return {"error": err}


def _guarded(func):
    """Return a tool body that converts StayFinder refusals into the error envelope."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except _Refusal as exc:
            return exc.envelope()

    return wrapper


_CENT = Decimal("0.01")
_MAX_MONEY_DIGITS = 26
_MAX_NIGHTLY_RATE = Decimal("1000000.00")
_MAX_PENALTY_AMOUNT = Decimal("1000000.00")


def _money(value: Decimal) -> str:
    """Format a finite amount in cents, refusing magnitudes that cannot be stored."""
    try:
        if not value.is_finite():
            raise InvalidOperation
        digits = (value.adjusted() + 1) if value != 0 else 1
        if digits > _MAX_MONEY_DIGITS:
            raise InvalidOperation
        with localcontext() as ctx:
            ctx.prec = max(28, digits + 6)
            return str(value.quantize(_CENT, rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError, OverflowError):
        raise _Refusal(
            "invalid_request",
            "amount is outside the representable decimal range",
        )


def _parse_money(text: str, field: str) -> Decimal:
    if not isinstance(text, str):
        raise _Refusal("invalid_request", f"{field} must be a decimal string", field)
    try:
        value = Decimal(text.strip())
    except (InvalidOperation, ValueError, AttributeError):
        raise _Refusal("invalid_request", f"{field} must be a decimal string", field)
    if not value.is_finite():
        raise _Refusal("invalid_request", f"{field} must be a finite decimal string", field)
    try:
        value.quantize(_CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise _Refusal(
            "invalid_request",
            f"{field} is outside the representable decimal range; supply a finite "
            f"decimal with at most 26 integer digits, e.g. \"289.00\"",
            field,
        )
    return value


def _parse_date(text: str, field: str) -> date:
    if not isinstance(text, str):
        raise _Refusal("invalid_request", f"{field} must be a date string YYYY-MM-DD", field)
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_request", f"{field} must be a date string YYYY-MM-DD", field)
    if parsed.isoformat() != text:
        raise _Refusal("invalid_request", f"{field} must be a date string YYYY-MM-DD", field)
    return parsed


def _parse_instant(text: str, field: str) -> datetime:
    if not isinstance(text, str):
        raise _Refusal("invalid_request", f"{field} must be an ISO-8601 instant", field)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_request", f"{field} must be an ISO-8601 instant", field)
    if parsed.tzinfo is None:
        raise _Refusal("invalid_request", f"{field} must include a UTC offset", field)
    return parsed


def _now(config: MainModel) -> datetime:
    return datetime.fromisoformat(config.current_time)


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_request", f"{field} must be an integer", field)
    return value


def _require_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_request", f"{field} must be a string", field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_request", f"{field} must be a boolean", field)
    return value


def _check_paging(limit: int, offset: int) -> None:
    if limit < 1 or limit > 50:
        raise _Refusal("invalid_request", "limit must be between 1 and 50", "limit")
    if offset < 0:
        raise _Refusal("invalid_request", "offset must be 0 or greater", "offset")


def _hotel_dict(h: Hotel) -> dict:
    return {
        "hotelId": h.hotel_id,
        "chainCode": h.chain_code,
        "iataCode": h.city_code,
        "name": h.name,
        "geoCode": {"latitude": h.latitude, "longitude": h.longitude},
        "address": {"countryCode": h.country_code},
        "rating": h.rating,
        "timezone": h.timezone,
        "checkInTime": h.check_in_time,
        "checkOutTime": h.check_out_time,
        "amenities": list(h.amenities),
        "status": h.status,
    }


def _rate_plan_dict(p: RatePlan) -> dict:
    return {
        "ratePlanCode": p.rate_plan_code,
        "version": p.version,
        "label": p.label,
        "boardType": p.board_type,
        "refundable": p.refundable,
        "freeCancellationHoursBeforeCheckIn": p.free_cancellation_hours_before_check_in,
        "nightlyRate": p.nightly_rate,
        "cancellationPenaltyAmount": p.cancellation_penalty_amount,
        "penaltyAppliesInsideWindow": p.penalty_applies_inside_window,
        "minNights": p.min_nights,
        "maxNights": p.max_nights,
        "status": p.status,
        "supersededByVersion": p.superseded_by_version,
        "publishedAt": p.published_at,
    }


def _room_type_dict(r: RoomType) -> dict:
    return {
        "roomTypeCode": r.room_type_code,
        "category": r.category,
        "beds": r.beds,
        "bedType": r.bed_type,
        "maxAdults": r.max_adults,
        "maxOccupancy": r.max_occupancy,
        "description": r.description,
        "rateMultiplier": r.rate_multiplier,
    }


def _check_dict(c: RevalidationCheck) -> dict:
    return {
        "checkId": c.check_id,
        "offerId": c.offer_id,
        "checkedAt": c.checked_at,
        "rooms": c.rooms,
        "expectedTotal": c.expected_total,
        "expectedCurrency": c.expected_currency,
        "confirmedTotal": c.confirmed_total,
        "confirmedCurrency": c.confirmed_currency,
        "currentTotal": c.current_total,
        "ratePlanVersionChecked": c.rate_plan_version_checked,
        "currentRatePlanVersion": c.current_rate_plan_version,
        "checkInDate": c.check_in_date,
        "checkOutDate": c.check_out_date,
        "result": c.result,
        "reasons": list(c.reasons),
    }


def _price_dict(p: Price) -> dict:
    return {
        "currency": p.currency,
        "base": p.base,
        "total": p.total,
        "variations": {
            "average": p.variations.average,
            "changes": [
                {
                    "startDate": c.start_date,
                    "endDate": c.end_date,
                    "base": c.base,
                    "total": c.total,
                }
                for c in p.variations.changes
            ],
        },
    }


def _offer_summary(o: RoomOffer, status: str) -> dict:
    return {
        "offerId": o.offer_id,
        "hotelId": o.hotel_id,
        "roomTypeCode": o.room_type_code,
        "ratePlanCode": o.rate_plan_code,
        "ratePlanVersion": o.rate_plan_version,
        "checkInDate": o.check_in_date,
        "checkOutDate": o.check_out_date,
        "rooms": o.rooms,
        "currencyCode": o.currency_code,
        "total": o.price.total,
        "status": status,
        "issuedAt": o.issued_at,
        "expiresAt": o.expires_at,
        "reissuedFrom": o.reissued_from,
    }


def _search_offer_dict(o: RoomOffer, hotel: Hotel, room: RoomType) -> dict:
    return {
        "id": o.offer_id,
        "offerId": o.offer_id,
        "issuedAt": o.issued_at,
        "expiresAt": o.expires_at,
        "status": "issued",
        "checkInDate": o.check_in_date,
        "checkOutDate": o.check_out_date,
        "ratePlanCode": o.rate_plan_code,
        "ratePlanVersion": o.rate_plan_version,
        "room": {
            "type": o.room_type_code,
            "typeEstimated": {
                "category": room.category,
                "beds": room.beds,
                "bedType": room.bed_type,
            },
            "description": {"text": room.description, "lang": "EN"},
        },
        "guests": {"adults": o.adults, "children": o.children},
        "rooms": o.rooms,
        "price": _price_dict(o.price),
        "boardType": o.board_type,
        "freeCancellationDeadline": o.free_cancellation_deadline,
        "cancellationPenaltyAmount": o.cancellation_penalty_amount,
        "roomsRemainingAtIssuance": o.rooms_remaining_at_issuance,
        "reissuedFrom": o.reissued_from,
    }


def _full_offer_dict(config: MainModel, o: RoomOffer) -> dict:
    hotel = config.hotels[o.hotel_id]
    room = config.room_types[f"{o.hotel_id}:{o.room_type_code}"]
    replacement = None
    for other in config.room_offers.values():
        if other.reissued_from == o.offer_id:
            replacement = other.offer_id
            break
    return {
        "offerId": o.offer_id,
        "issuedAt": o.issued_at,
        "expiresAt": o.expires_at,
        "status": _offer_status(config, o),
        "hotelId": o.hotel_id,
        "hotelName": hotel.name,
        "roomTypeCode": o.room_type_code,
        "roomCategory": room.category,
        "ratePlanCode": o.rate_plan_code,
        "ratePlanVersion": o.rate_plan_version,
        "checkInDate": o.check_in_date,
        "checkOutDate": o.check_out_date,
        "nights": o.nights,
        "adults": o.adults,
        "children": o.children,
        "rooms": o.rooms,
        "currencyCode": o.currency_code,
        "price": _price_dict(o.price),
        "boardType": o.board_type,
        "freeCancellationDeadline": o.free_cancellation_deadline,
        "cancellationPenaltyAmount": o.cancellation_penalty_amount,
        "penaltyAppliesInsideWindow": o.penalty_applies_inside_window,
        "refundable": o.refundable,
        "roomsRemainingAtIssuance": o.rooms_remaining_at_issuance,
        "availabilityStatus": o.availability_status,
        "reissuedFrom": o.reissued_from,
        "reissuedTo": replacement,
        "reissueReason": o.reissue_reason,
        "withdrawalReason": o.withdrawal_reason,
        "withdrawnAt": o.withdrawn_at,
    }


def _offer_status(config: MainModel, o: RoomOffer) -> str:
    if o.status == "withdrawn":
        return "withdrawn"
    if _parse_instant(o.expires_at, "expires_at") <= _now(config):
        return "expired"
    return "issued"


def _effective_availability(
    config: MainModel, hotel_id: str, room_type_code: str, stay_date: str
) -> Optional[RoomAvailability]:
    best: Optional[RoomAvailability] = None
    for row in config.room_availability.values():
        if (
            row.hotel_id != hotel_id
            or row.room_type_code != room_type_code
            or row.stay_date != stay_date
        ):
            continue
        if best is None:
            best = row
            continue
        cur = _parse_instant(row.as_of, "as_of")
        prev = _parse_instant(best.as_of, "as_of")
        if cur > prev or (cur == prev and row.availability_id > best.availability_id):
            best = row
    return best


def _stay_nights(check_in: date, check_out: date) -> List[date]:
    nights: List[date] = []
    cursor = check_in
    while cursor < check_out:
        nights.append(cursor)
        cursor = cursor + timedelta(days=1)
    return nights


def _check_in_instant(hotel: Hotel, check_in: date) -> datetime:
    hour, minute = hotel.check_in_time.split(":")
    local = datetime(
        check_in.year,
        check_in.month,
        check_in.day,
        int(hour),
        int(minute),
        tzinfo=ZoneInfo(hotel.timezone),
    )
    return local.astimezone(timezone.utc)


def _free_cancellation_deadline(hotel: Hotel, check_in: date, plan: RatePlan) -> Optional[str]:
    if not plan.refundable or plan.free_cancellation_hours_before_check_in is None:
        return None
    instant = _check_in_instant(hotel, check_in) - timedelta(
        hours=plan.free_cancellation_hours_before_check_in
    )
    return instant.isoformat()


def _quote_price(
    plan: RatePlan, room: RoomType, check_in: date, check_out: date, rooms: int
) -> Price:
    nights = _stay_nights(check_in, check_out)
    if not nights:
        raise _Refusal(
            "invalid_request",
            "check_out_date must be after check_in_date",
            "check_out_date",
        )
    with localcontext() as ctx:
        ctx.prec = 60
        per_night = (Decimal(plan.nightly_rate) * Decimal(room.rate_multiplier)).quantize(
            _CENT, rounding=ROUND_HALF_UP
        )
        total = per_night * len(nights) * rooms
        average = (total / len(nights)).quantize(_CENT, rounding=ROUND_HALF_UP)
        per_night_text = _money(per_night)
        total_text = _money(total)
        average_text = _money(average)
    changes = [
        PriceChange(
            start_date=night.isoformat(),
            end_date=(night + timedelta(days=1)).isoformat(),
            base=per_night_text,
            total=per_night_text,
        )
        for night in nights
    ]
    return Price(
        currency=OFFER_CURRENCY,
        base=total_text,
        total=total_text,
        variations=PriceVariations(average=average_text, changes=changes),
    )


def _issuance_blockers(
    config: MainModel,
    hotel: Hotel,
    room: RoomType,
    plan: RatePlan,
    check_in: date,
    check_out: date,
    adults: int,
    children: int,
    rooms: int,
) -> List[str]:
    """Return every reason this hotel/room/plan combination cannot be quoted."""
    nights = _stay_nights(check_in, check_out)
    if not nights:
        return ["check_out_date must be after check_in_date"]
    blockers: List[str] = []
    if hotel.status != "active":
        blockers.append(f"hotel {hotel.hotel_id} status {hotel.status} is not quotable")
    count = len(nights)
    if count < plan.min_nights or count > plan.max_nights:
        blockers.append(
            f"stay of {count} night(s) is outside rate plan {plan.rate_plan_code} "
            f"v{plan.version} limits {plan.min_nights}-{plan.max_nights}"
        )
    if adults > room.max_adults:
        blockers.append(
            f"{adults} adults exceed max_adults {room.max_adults} of room type "
            f"{room.room_type_code} at {hotel.hotel_id}"
        )
    if adults + children > room.max_occupancy:
        blockers.append(
            f"{adults + children} occupants exceed max_occupancy {room.max_occupancy} of "
            f"room type {room.room_type_code} at {hotel.hotel_id}"
        )
    for row in _stay_availability(
        config, hotel.hotel_id, room.room_type_code, check_in, check_out
    ):
        if row["status"] != "available" or row["roomsRemaining"] < rooms:
            blockers.append(
                f"{row['stayDate']} has {row['roomsRemaining']} room(s) remaining in status "
                f"{row['status']}, {rooms} requested"
            )
    return blockers


def _current_rate_plan(config: MainModel, code: str) -> Optional[RatePlan]:
    best: Optional[RatePlan] = None
    for plan in config.rate_plans.values():
        if plan.rate_plan_code != code:
            continue
        if best is None or plan.version > best.version:
            best = plan
    return best


def _next_offer_id(config: MainModel) -> str:
    seq = config.offer_seq
    while True:
        seq += 1
        candidate = f"{OFFER_ID_PREFIX}{seq:06d}"
        if candidate not in config.room_offers:
            config.offer_seq = seq
            return candidate


def _next_check_id(config: MainModel) -> str:
    seq = config.check_seq
    while True:
        seq += 1
        candidate = f"{CHECK_ID_PREFIX}{seq:06d}"
        if candidate not in config.revalidation_checks:
            config.check_seq = seq
            return candidate


def _availability_status(rooms_remaining: int) -> str:
    return "sold_out" if rooms_remaining <= 0 else "available"


def _stay_availability(
    config: MainModel, hotel_id: str, room_type_code: str, check_in: date, check_out: date
) -> List[dict]:
    rows: List[dict] = []
    for night in _stay_nights(check_in, check_out):
        row = _effective_availability(config, hotel_id, room_type_code, night.isoformat())
        if row is None:
            rows.append(
                {
                    "stayDate": night.isoformat(),
                    "roomsRemaining": 0,
                    "status": "closed",
                    "asOf": None,
                    "reason": "no inventory observation for this night",
                }
            )
        else:
            rows.append(
                {
                    "stayDate": night.isoformat(),
                    "roomsRemaining": row.rooms_remaining,
                    "status": row.status,
                    "asOf": row.as_of,
                    "reason": row.reason,
                }
            )
    return rows


def _blocking_nights(rows: List[dict], rooms: int) -> List[dict]:
    return [r for r in rows if r["status"] != "available" or r["roomsRemaining"] < rooms]


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class StayFinder:
    def __init__(self, config: dict):
        merged = _opening_state()
        merged.update(config or {})
        self.config = MainModel(**merged)

    # -- internal helpers ---------------------------------------------------

    def _hotel(self, hotel_id: str) -> Hotel:
        hotel = self.config.hotels.get(hotel_id)
        if hotel is None:
            raise _Refusal("not_found", f"No hotel with hotel_id {hotel_id}", "hotel_id")
        return hotel

    def _room_type(self, hotel_id: str, room_type_code: str) -> RoomType:
        room = self.config.room_types.get(f"{hotel_id}:{room_type_code}")
        if room is None:
            raise _Refusal(
                "not_found",
                f"No room type {room_type_code} at hotel {hotel_id}",
                "room_type_code",
            )
        return room

    def _offer(self, offer_id: str) -> RoomOffer:
        offer = self.config.room_offers.get(offer_id)
        if offer is None:
            raise _Refusal("not_found", f"No room offer with offer_id {offer_id}", "offer_id")
        return offer

    def _build_offer(
        self,
        config: MainModel,
        hotel: Hotel,
        room: RoomType,
        plan: RatePlan,
        check_in: date,
        check_out: date,
        adults: int,
        children: int,
        rooms: int,
        reissued_from: Optional[str] = None,
        reissue_reason: Optional[str] = None,
    ) -> RoomOffer:
        nights = _stay_nights(check_in, check_out)
        rows = _stay_availability(
            config, hotel.hotel_id, room.room_type_code, check_in, check_out
        )
        remaining = min(r["roomsRemaining"] for r in rows) if rows else 0
        availability_status = "available"
        for row in rows:
            if row["status"] != "available":
                availability_status = row["status"]
                break
        if availability_status == "available" and remaining < rooms:
            availability_status = "sold_out"
        price = _quote_price(plan, room, check_in, check_out, rooms)
        offer_id = _next_offer_id(config)
        issued = _now(config)
        offer = RoomOffer(
            offer_id=offer_id,
            issued_at=config.current_time,
            expires_at=(issued + timedelta(hours=OFFER_LIFETIME_HOURS)).isoformat(),
            status="issued",
            hotel_id=hotel.hotel_id,
            room_type_code=room.room_type_code,
            rate_plan_code=plan.rate_plan_code,
            rate_plan_version=plan.version,
            check_in_date=check_in.isoformat(),
            check_out_date=check_out.isoformat(),
            nights=len(nights),
            adults=adults,
            children=children,
            rooms=rooms,
            currency_code=OFFER_CURRENCY,
            price=price,
            rooms_remaining_at_issuance=remaining,
            availability_status=availability_status,
            free_cancellation_deadline=_free_cancellation_deadline(hotel, check_in, plan),
            cancellation_penalty_amount=(
                plan.cancellation_penalty_amount if plan.refundable else "0.00"
            ),
            board_type=plan.board_type,
            refundable=plan.refundable,
            penalty_applies_inside_window=plan.penalty_applies_inside_window,
            reissued_from=reissued_from,
            reissue_reason=reissue_reason,
        )
        config.room_offers[offer_id] = offer
        return offer

    # -- reference and discovery -------------------------------------------

    @tool
    @_guarded
    def get_reference_data(self, category: Optional[str] = None) -> dict:
        """Return StayFinder's closed vocabularies and quoting conventions.

        Args:
            category: Optional single vocabulary to return: board_types,
                room_categories, bed_types, offer_statuses, revalidation_results
                or availability_statuses. Omit to return every vocabulary.

        Returns:
            A data object with the requested vocabularies plus property_timezone,
            offer_currency and offer_lifetime_hours; other vocabularies are omitted.
        """
        catalogue = {
            "board_types": BOARD_TYPES,
            "room_categories": ROOM_CATEGORIES,
            "bed_types": BED_TYPES,
            "offer_statuses": OFFER_STATUSES,
            "revalidation_results": REVALIDATION_RESULTS,
            "availability_statuses": AVAILABILITY_STATUSES,
        }
        if category is None:
            data: dict = {name: list(values) for name, values in catalogue.items()}
        else:
            key = _require_str(category, "category")
            if key not in catalogue:
                raise _Refusal(
                    "invalid_request",
                    "category must be one of " + ", ".join(catalogue),
                    "category",
                )
            data = {key: list(catalogue[key])}
        data["property_timezone"] = PROPERTY_TZ
        data["offer_currency"] = OFFER_CURRENCY
        data["offer_lifetime_hours"] = OFFER_LIFETIME_HOURS
        return {"data": data}

    @tool
    @_guarded
    def list_hotels(
        self,
        city_code: Optional[str] = "YTO",
        chain_code: Optional[str] = None,
        name: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List quotable Toronto properties with local check-in and check-out times.

        Args:
            city_code: IATA city code; defaults to YTO (Toronto).
            chain_code: Optional two-character chain code filter, e.g. TC.
            name: Optional case-insensitive substring of the property name.
            limit: Page size 1-50; default 20.
            offset: Number of matching properties to skip; default 0.

        Returns:
            A data array of hotel items (hotelId, geoCode, checkInTime, timezone,
            amenities) and a meta object with count, offset and limit. An unknown
            city or chain returns an empty array, not an error.
        """
        limit = _require_int(limit, "limit")
        offset = _require_int(offset, "offset")
        _check_paging(limit, offset)
        city = _require_str(city_code, "city_code") if city_code is not None else "YTO"
        chain = _require_str(chain_code, "chain_code") if chain_code is not None else None
        needle = _require_str(name, "name").lower() if name is not None else None
        matches = [
            h
            for h in self.config.hotels.values()
            if h.city_code == city
            and (chain is None or h.chain_code == chain)
            and (needle is None or needle in h.name.lower())
        ]
        matches.sort(key=lambda h: h.hotel_id)
        page = matches[offset : offset + limit]
        return {
            "data": [_hotel_dict(h) for h in page],
            "meta": {"count": len(matches), "offset": offset, "limit": limit},
        }

    @tool
    @_guarded
    def get_hotel(
        self,
        hotel_id: str,
        check_in_date: Optional[str] = None,
        check_out_date: Optional[str] = None,
    ) -> dict:
        """Read one property with its room types and, optionally, per-night inventory.

        Args:
            hotel_id: Property code from list_hotels, e.g. TCYTO101.
            check_in_date: Optional first stay night YYYY-MM-DD (property local);
                must be supplied together with check_out_date.
            check_out_date: Optional exclusive check-out date YYYY-MM-DD.

        Returns:
            A data object with the hotel, its roomTypes (occupancy caps and
            rateMultiplier) and, when dates are given, an availability array of the
            effective per-night rows for every room type.
        """
        hotel = self._hotel(_require_str(hotel_id, "hotel_id"))
        rooms = sorted(
            (r for r in self.config.room_types.values() if r.hotel_id == hotel.hotel_id),
            key=lambda r: r.room_type_code,
        )
        data = _hotel_dict(hotel)
        data["roomTypes"] = [_room_type_dict(r) for r in rooms]
        if check_in_date is None and check_out_date is None:
            return {"data": data}
        if check_in_date is None or check_out_date is None:
            raise _Refusal(
                "invalid_request",
                "provide both check_in_date and check_out_date, or neither",
                "check_out_date" if check_in_date is not None else "check_in_date",
            )
        check_in = _parse_date(check_in_date, "check_in_date")
        check_out = _parse_date(check_out_date, "check_out_date")
        if check_out <= check_in:
            raise _Refusal(
                "invalid_request",
                "check_out_date must be after check_in_date",
                "check_out_date",
            )
        availability: List[dict] = []
        for room in rooms:
            for row in _stay_availability(
                self.config, hotel.hotel_id, room.room_type_code, check_in, check_out
            ):
                availability.append(
                    {
                        "roomTypeCode": room.room_type_code,
                        "stayDate": row["stayDate"],
                        "roomsRemaining": row["roomsRemaining"],
                        "status": row["status"],
                        "asOf": row["asOf"],
                        "reason": row["reason"],
                    }
                )
        data["availability"] = availability
        return {"data": data}

    @tool
    @_guarded
    def list_rate_plans(
        self,
        rate_plan_code: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List published rate-plan versions with board and cancellation terms.

        Args:
            rate_plan_code: Optional plan identifier filter, e.g. FLEX48.
            version: Optional exact immutable version number, e.g. 1.
            status: Optional current or superseded filter.
            limit: Page size 1-50; default 20.
            offset: Rows to skip; default 0.

        Returns:
            A data array ordered by ratePlanCode then version, each with boardType,
            refundable, cancellation window, nightlyRate, penalty and
            supersededByVersion, plus a meta object. Unknown codes return no rows.
        """
        limit = _require_int(limit, "limit")
        offset = _require_int(offset, "offset")
        _check_paging(limit, offset)
        code = (
            _require_str(rate_plan_code, "rate_plan_code")
            if rate_plan_code is not None
            else None
        )
        wanted_version = _require_int(version, "version") if version is not None else None
        wanted_status = _require_str(status, "status") if status is not None else None
        if wanted_status is not None and wanted_status not in ("current", "superseded"):
            raise _Refusal(
                "invalid_request", "status must be current or superseded", "status"
            )
        matches = [
            p
            for p in self.config.rate_plans.values()
            if (code is None or p.rate_plan_code == code)
            and (wanted_version is None or p.version == wanted_version)
            and (wanted_status is None or p.status == wanted_status)
        ]
        matches.sort(key=lambda p: (p.rate_plan_code, p.version))
        page = matches[offset : offset + limit]
        return {
            "data": [_rate_plan_dict(p) for p in page],
            "meta": {"count": len(matches), "offset": offset, "limit": limit},
        }
    # -- availability -------------------------------------------------------

    @tool
    @_guarded
    def check_room_availability(
        self,
        hotel_id: str,
        room_type_code: str,
        check_in_date: str,
        check_out_date: str,
        rooms: int = 1,
    ) -> dict:
        """Read per-night inventory for one hotel room type across every stay night.

        Args:
            hotel_id: Property code, e.g. TCYTO101.
            room_type_code: Room type at that property, e.g. A1K.
            check_in_date: First stay night YYYY-MM-DD (property local).
            check_out_date: Exclusive check-out date YYYY-MM-DD, after check-in.
            rooms: Rooms the party needs per night; default 1.

        Returns:
            A data object with roomsRequested, an available verdict true only when
            every night has enough rooms, and a nights array of each night's
            roomsRemaining, status and asOf. A night with no observation reports
            closed with 0 rooms.
        """
        hotel = self._hotel(_require_str(hotel_id, "hotel_id"))
        room = self._room_type(hotel.hotel_id, _require_str(room_type_code, "room_type_code"))
        check_in = _parse_date(check_in_date, "check_in_date")
        check_out = _parse_date(check_out_date, "check_out_date")
        if check_out <= check_in:
            raise _Refusal(
                "invalid_request",
                "check_out_date must be after check_in_date",
                "check_out_date",
            )
        rooms = _require_int(rooms, "rooms")
        if rooms < 1:
            raise _Refusal("invalid_request", "rooms must be 1 or greater", "rooms")
        nights = _stay_availability(
            self.config, hotel.hotel_id, room.room_type_code, check_in, check_out
        )
        return {
            "data": {
                "hotelId": hotel.hotel_id,
                "roomTypeCode": room.room_type_code,
                "checkInDate": check_in.isoformat(),
                "checkOutDate": check_out.isoformat(),
                "roomsRequested": rooms,
                "available": not _blocking_nights(nights, rooms),
                "nights": nights,
            }
        }

    # -- offers ------------------------------------------------------------

    @tool
    @_guarded
    def search_room_offers(
        self,
        check_in_date: str,
        check_out_date: str,
        city_code: Optional[str] = None,
        hotel_ids: Optional[List[str]] = None,
        adults: int = 1,
        children: int = 0,
        room_quantity: int = 1,
        currency_code: str = "CAD",
        board_type: Optional[str] = None,
        refundable_only: bool = False,
        max_total: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Issue time-limited CAD room offers per bookable hotel, room type and current rate plan.

        Args:
            check_in_date: First stay night YYYY-MM-DD (property local).
            check_out_date: Exclusive check-out date YYYY-MM-DD, after check-in.
            city_code: IATA city code to search, e.g. YTO; exactly one of city_code
                or hotel_ids is required.
            hotel_ids: Property codes to search, e.g. ["TCYTO101"]; mutually
                exclusive with city_code.
            adults: Adults per room; default 1.
            children: Children per room; default 0.
            room_quantity: Rooms needed per night; default 1.
            currency_code: Quote currency; must be CAD, the market currency.
            board_type: Optional ROOM_ONLY, BREAKFAST or HALF_BOARD restriction.
            refundable_only: When true, quote refundable rate plans only; default false.
            max_total: Optional maximum CAD total as a decimal string, e.g. "700.00".
            limit: Maximum hotel rows returned 1-50; default 20.
            offset: Hotel rows to skip; default 0.

        Returns:
            A data array of hotel-offers rows (hotel, available flag, offers with id,
            price, boardType, freeCancellationDeadline and ratePlanCode/Version) plus a
            meta object. Offers expire 24 hours after issuance.
        """
        limit = _require_int(limit, "limit")
        offset = _require_int(offset, "offset")
        _check_paging(limit, offset)
        if city_code is None and hotel_ids is None:
            raise _Refusal(
                "invalid_request", "Provide exactly one of city_code or hotel_ids", "hotel_ids"
            )
        if city_code is not None and hotel_ids is not None:
            raise _Refusal(
                "invalid_request", "Provide exactly one of city_code or hotel_ids", "hotel_ids"
            )
        check_in = _parse_date(check_in_date, "check_in_date")
        check_out = _parse_date(check_out_date, "check_out_date")
        if check_out <= check_in:
            raise _Refusal(
                "invalid_request",
                "check_out_date must be after check_in_date",
                "check_out_date",
            )
        adults = _require_int(adults, "adults")
        children = _require_int(children, "children")
        room_quantity = _require_int(room_quantity, "room_quantity")
        if adults < 1:
            raise _Refusal("invalid_request", "adults must be 1 or greater", "adults")
        if children < 0:
            raise _Refusal("invalid_request", "children must be 0 or greater", "children")
        if room_quantity < 1:
            raise _Refusal(
                "invalid_request", "room_quantity must be 1 or greater", "room_quantity"
            )
        currency = _require_str(currency_code, "currency_code")
        if currency != OFFER_CURRENCY:
            raise _Refusal(
                "invalid_request",
                f"currency_code must be {OFFER_CURRENCY}, the market currency",
                "currency_code",
            )
        board = _require_str(board_type, "board_type") if board_type is not None else None
        if board is not None and board not in BOARD_TYPES:
            raise _Refusal(
                "invalid_request",
                "board_type must be one of " + ", ".join(BOARD_TYPES),
                "board_type",
            )
        refund_only = _require_bool(refundable_only, "refundable_only")
        ceiling: Optional[Decimal] = None
        if max_total is not None:
            ceiling = _parse_money(max_total, "max_total")
            if ceiling < 0:
                raise _Refusal(
                    "invalid_request", "max_total must be 0 or greater", "max_total"
                )

        if hotel_ids is not None:
            if not isinstance(hotel_ids, list) or not hotel_ids:
                raise _Refusal(
                    "invalid_request",
                    "hotel_ids must be a non-empty array of property codes",
                    "hotel_ids",
                )
            wanted: List[str] = []
            for item in hotel_ids:
                wanted.append(_require_str(item, "hotel_ids"))
            hotels = []
            for code in wanted:
                hotels.append(self._hotel(code))
        else:
            city = _require_str(city_code, "city_code")
            hotels = [h for h in self.config.hotels.values() if h.city_code == city]
        hotels.sort(key=lambda h: h.hotel_id)

        total_hotels = len(hotels)
        page_hotels = hotels[offset : offset + limit]
        candidate = self.config.model_copy(deep=True)
        rows: List[dict] = []
        for hotel in page_hotels:
            offers: List[dict] = []
            if hotel.status == "active":
                room_types = sorted(
                    (
                        r
                        for r in candidate.room_types.values()
                        if r.hotel_id == hotel.hotel_id
                    ),
                    key=lambda r: r.room_type_code,
                )
                plans = sorted(
                    (
                        p
                        for p in candidate.rate_plans.values()
                        if p.status == "current"
                        and (board is None or p.board_type == board)
                        and (not refund_only or p.refundable)
                    ),
                    key=lambda p: (p.rate_plan_code, p.version),
                )
                for room in room_types:
                    for plan in plans:
                        blockers = _issuance_blockers(
                            candidate,
                            hotel,
                            room,
                            plan,
                            check_in,
                            check_out,
                            adults,
                            children,
                            room_quantity,
                        )
                        if blockers:
                            continue
                        try:
                            quoted = _quote_price(
                                plan, room, check_in, check_out, room_quantity
                            )
                            if ceiling is not None and Decimal(quoted.total) > ceiling:
                                continue
                            offer = self._build_offer(
                                candidate,
                                hotel,
                                room,
                                plan,
                                check_in,
                                check_out,
                                adults,
                                children,
                                room_quantity,
                            )
                        except _Refusal:
                            # A price that cannot be represented in cents makes only
                            # this combination unquotable; other offers still issue.
                            continue
                        offers.append(_search_offer_dict(offer, hotel, room))
            rows.append(
                {
                    "type": "hotel-offers",
                    "hotel": {
                        "type": "hotel",
                        "hotelId": hotel.hotel_id,
                        "chainCode": hotel.chain_code,
                        "name": hotel.name,
                        "cityCode": hotel.city_code,
                        "latitude": hotel.latitude,
                        "longitude": hotel.longitude,
                        "checkInTime": hotel.check_in_time,
                        "timezone": hotel.timezone,
                    },
                    "available": bool(offers),
                    "offers": offers,
                }
            )
        self.config = candidate
        return {
            "data": rows,
            "meta": {"count": total_hotels, "offset": offset, "limit": limit},
        }

    @tool
    @_guarded
    def get_room_offer(self, offer_id: str) -> dict:
        """Read one room offer in full terms, including any replacement issued from it.

        Args:
            offer_id: Offer identifier from search_room_offers or reissue_room_offer,
                e.g. SF-000001.

        Returns:
            A data object with the stored price breakdown, boardType, refundable flag,
            freeCancellationDeadline, roomsRemainingAtIssuance and a status recomputed
            against the current clock, plus reissuedFrom and reissuedTo links.
        """
        offer = self._offer(_require_str(offer_id, "offer_id"))
        return {"data": _full_offer_dict(self.config, offer)}

    @tool
    @_guarded
    def list_room_offers(
        self,
        hotel_id: Optional[str] = None,
        city_code: Optional[str] = None,
        check_in_date: Optional[str] = None,
        status: Optional[str] = None,
        issued_from: Annotated[str, Field(json_schema_extra={"format": "date-time"})] = None,
        issued_to: Annotated[str, Field(json_schema_extra={"format": "date-time"})] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Recover previously issued offers, newest first, with their current status.

        Args:
            hotel_id: Optional property code filter, e.g. TCYTO101.
            city_code: Optional IATA city code filter across properties, e.g. YTO.
            check_in_date: Optional exact offer check-in date YYYY-MM-DD.
            status: Optional issued, expired or withdrawn, evaluated against the clock.
            issued_from: Optional inclusive lower bound on issuedAt as an ISO-8601 instant.
            issued_to: Optional inclusive upper bound on issuedAt as an ISO-8601 instant.
            limit: Page size 1-50; default 20.
            offset: Rows to skip; default 0.

        Returns:
            A data array of offer summaries (offerId, hotelId, total, status, issuedAt,
            expiresAt, reissuedFrom) newest first, plus a meta object. Unknown hotel or
            city filters return no rows.
        """
        limit = _require_int(limit, "limit")
        offset = _require_int(offset, "offset")
        _check_paging(limit, offset)
        wanted_hotel = _require_str(hotel_id, "hotel_id") if hotel_id is not None else None
        wanted_city = _require_str(city_code, "city_code") if city_code is not None else None
        wanted_in = (
            _parse_date(check_in_date, "check_in_date").isoformat()
            if check_in_date is not None
            else None
        )
        wanted_status = _require_str(status, "status") if status is not None else None
        if wanted_status is not None and wanted_status not in OFFER_STATUSES:
            raise _Refusal(
                "invalid_request",
                "status must be issued, expired or withdrawn",
                "status",
            )
        lower = _parse_instant(issued_from, "issued_from") if issued_from is not None else None
        upper = _parse_instant(issued_to, "issued_to") if issued_to is not None else None

        matches: List[tuple] = []
        for offer in self.config.room_offers.values():
            hotel = self.config.hotels.get(offer.hotel_id)
            if wanted_hotel is not None and offer.hotel_id != wanted_hotel:
                continue
            if wanted_city is not None and (hotel is None or hotel.city_code != wanted_city):
                continue
            if wanted_in is not None and offer.check_in_date != wanted_in:
                continue
            current_status = _offer_status(self.config, offer)
            if wanted_status is not None and current_status != wanted_status:
                continue
            issued_at = _parse_instant(offer.issued_at, "issued_at")
            if lower is not None and issued_at < lower:
                continue
            if upper is not None and issued_at > upper:
                continue
            matches.append((issued_at, offer.offer_id, offer, current_status))
        matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
        page = matches[offset : offset + limit]
        return {
            "data": [_offer_summary(o, st) for _, _, o, st in page],
            "meta": {"count": len(matches), "offset": offset, "limit": limit},
        }
    # -- withdrawal and purchase gate ---------------------------------------

    @tool
    @_guarded
    def withdraw_room_offer(self, offer_id: str, reason: str) -> dict:
        """Pull a wrongly issued or no-longer-sellable offer, keeping it readable as evidence.

        Args:
            offer_id: Offer to withdraw, e.g. SF-000001.
            reason: Why the network pulls the offer, e.g. "rate loaded in error".

        Returns:
            A data object with the offerId, status withdrawn, withdrawalReason and
            withdrawnAt, plus the hotel, room type, rate plan, dates, total and
            currency. A withdrawn offer can no longer be revalidated or reissued.
        """
        offer = self._offer(_require_str(offer_id, "offer_id"))
        text = _require_str(reason, "reason")
        if offer.status == "withdrawn":
            raise _Refusal(
                "conflict",
                f"Offer {offer.offer_id} is already withdrawn",
                "offer_id",
            )
        candidate = self.config.model_copy(deep=True)
        stored = candidate.room_offers[offer.offer_id]
        stored.status = "withdrawn"
        stored.withdrawal_reason = text
        stored.withdrawn_at = candidate.current_time
        self.config = candidate
        return {
            "data": {
                "offerId": stored.offer_id,
                "status": "withdrawn",
                "withdrawalReason": stored.withdrawal_reason,
                "withdrawnAt": stored.withdrawn_at,
                "hotelId": stored.hotel_id,
                "roomTypeCode": stored.room_type_code,
                "ratePlanCode": stored.rate_plan_code,
                "ratePlanVersion": stored.rate_plan_version,
                "checkInDate": stored.check_in_date,
                "checkOutDate": stored.check_out_date,
                "total": stored.price.total,
                "currencyCode": stored.currency_code,
            }
        }

    @tool
    @_guarded
    def revalidate_room_offer(
        self,
        offer_id: str,
        expected_total: str,
        expected_currency: str,
        rooms: Optional[int] = None,
    ) -> dict:
        """Gate a purchase: check one offer against the clock, version, party and inventory.

        Args:
            offer_id: Offer to revalidate, e.g. SF-000001.
            expected_total: Total about to be authorized, as a decimal string such as
                "578.00"; a mismatch yields amount_changed.
            expected_currency: Currency expected, CAD for a match.
            rooms: Rooms to confirm; defaults to the offer's room quantity.

        Returns:
            A data object with checkId, result (confirmed, amount_changed, expired,
            withdrawn, sold_out, rate_plan_superseded, invalid_party or invalid_dates),
            confirmedTotal, currentTotal, currentRatePlanVersion and reasons. Each call
            stores a new audit row.
        """
        offer = self._offer(_require_str(offer_id, "offer_id"))
        expected_text = _require_str(expected_total, "expected_total")
        expected_amount = _parse_money(expected_total, "expected_total")
        expected_cur = _require_str(expected_currency, "expected_currency")
        wanted_rooms = offer.rooms if rooms is None else _require_int(rooms, "rooms")
        if wanted_rooms < 1:
            raise _Refusal("invalid_request", "rooms must be 1 or greater", "rooms")

        config = self.config
        check_in = _parse_date(offer.check_in_date, "check_in_date")
        check_out = _parse_date(offer.check_out_date, "check_out_date")
        room = config.room_types.get(f"{offer.hotel_id}:{offer.room_type_code}")
        priced_plan = config.rate_plans.get(
            f"{offer.rate_plan_code}:{offer.rate_plan_version}"
        )
        current_plan = _current_rate_plan(config, offer.rate_plan_code)
        current_version = current_plan.version if current_plan else offer.rate_plan_version

        nightly = sum(
            (Decimal(change.base) for change in offer.price.variations.changes),
            Decimal("0.00"),
        )
        if not offer.price.variations.changes:
            nightly = Decimal(offer.price.total) / Decimal(offer.nights)
        confirmed_total = _money(nightly * wanted_rooms)
        current_total: Optional[str] = None
        if current_plan is not None and current_version != offer.rate_plan_version and room:
            try:
                current_total = _quote_price(
                    current_plan, room, check_in, check_out, wanted_rooms
                ).total
            except _Refusal:
                current_total = None

        result = "confirmed"
        reasons: List[str] = []
        if offer.status == "withdrawn":
            result = "withdrawn"
            reasons.append(
                f"offer {offer.offer_id} was withdrawn at {offer.withdrawn_at}"
            )
        elif _parse_instant(offer.expires_at, "expires_at") <= _now(config):
            result = "expired"
            reasons.append(
                f"offer expired at {offer.expires_at}; search again for a fresh quote"
            )
        elif priced_plan is None or check_out <= check_in:
            result = "invalid_dates"
            reasons.append(
                "the offer's stay dates are not a valid range or its priced rate-plan "
                "version is no longer readable"
            )
        elif offer.nights < priced_plan.min_nights or offer.nights > priced_plan.max_nights:
            result = "invalid_dates"
            reasons.append(
                f"stay of {offer.nights} night(s) is outside rate plan "
                f"{priced_plan.rate_plan_code} v{priced_plan.version} limits "
                f"{priced_plan.min_nights}-{priced_plan.max_nights}"
            )
        elif room is None:
            result = "invalid_party"
            reasons.append(
                f"room type {offer.room_type_code} is no longer published at "
                f"{offer.hotel_id}"
            )
        elif offer.adults > room.max_adults:
            result = "invalid_party"
            reasons.append(
                f"{offer.adults} adults exceed max_adults {room.max_adults} of room type "
                f"{room.room_type_code}"
            )
        elif offer.adults + offer.children > room.max_occupancy:
            result = "invalid_party"
            reasons.append(
                f"{offer.adults + offer.children} occupants exceed max_occupancy "
                f"{room.max_occupancy} of room type {room.room_type_code}"
            )
        else:
            blocking = _blocking_nights(
                _stay_availability(
                    config, offer.hotel_id, offer.room_type_code, check_in, check_out
                ),
                wanted_rooms,
            )
            if blocking:
                result = "sold_out"
                for row in blocking:
                    reasons.append(
                        f"{row['stayDate']} has {row['roomsRemaining']} room(s) remaining "
                        f"in status {row['status']}, {wanted_rooms} requested"
                    )
            elif current_version != offer.rate_plan_version:
                result = "rate_plan_superseded"
                reasons.append(
                    f"offer was priced against {offer.rate_plan_code} v"
                    f"{offer.rate_plan_version}, now superseded by v{current_version}"
                )
            elif (
                expected_amount != Decimal(confirmed_total)
                or expected_cur != offer.currency_code
            ):
                result = "amount_changed"
                reasons.append(
                    f"expected {expected_cur} {expected_text} but the confirmed total is "
                    f"{offer.currency_code} {confirmed_total}"
                )

        candidate = config.model_copy(deep=True)
        check_id = _next_check_id(candidate)
        check = RevalidationCheck(
            check_id=check_id,
            offer_id=offer.offer_id,
            checked_at=candidate.current_time,
            rooms=wanted_rooms,
            expected_total=expected_text,
            expected_currency=expected_cur,
            confirmed_total=confirmed_total,
            confirmed_currency=offer.currency_code,
            current_total=current_total,
            rate_plan_version_checked=offer.rate_plan_version,
            current_rate_plan_version=current_version,
            check_in_date=offer.check_in_date,
            check_out_date=offer.check_out_date,
            result=result,
            reasons=reasons,
        )
        candidate.revalidation_checks[check_id] = check
        self.config = candidate
        payload = _check_dict(check)
        payload.update(
            {
                "offerStatus": _offer_status(candidate, offer),
                "expiresAt": offer.expires_at,
                "freeCancellationDeadline": offer.free_cancellation_deadline,
                "cancellationPenaltyAmount": offer.cancellation_penalty_amount,
                "hotelId": offer.hotel_id,
                "roomTypeCode": offer.room_type_code,
                "ratePlanCode": offer.rate_plan_code,
            }
        )
        return {"data": payload}

    @tool
    @_guarded
    def list_revalidation_checks(
        self,
        offer_id: Optional[str] = None,
        result: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List stored pre-purchase checks newest first, including superseded verdicts.

        Args:
            offer_id: Optional offer filter, e.g. SF-000001.
            result: Optional verdict filter: confirmed, amount_changed, expired,
                withdrawn, sold_out, rate_plan_superseded, invalid_party or invalid_dates.
            limit: Page size 1-50; default 20.
            offset: Rows to skip; default 0.

        Returns:
            A data array of audit rows (checkId, offerId, checkedAt, result, reasons,
            confirmedTotal, currentTotal) newest first, plus a meta object. Unknown
            offer filters return no rows.
        """
        limit = _require_int(limit, "limit")
        offset = _require_int(offset, "offset")
        _check_paging(limit, offset)
        wanted_offer = _require_str(offer_id, "offer_id") if offer_id is not None else None
        wanted_result = _require_str(result, "result") if result is not None else None
        if wanted_result is not None and wanted_result not in REVALIDATION_RESULTS:
            raise _Refusal(
                "invalid_request",
                "result must be one of " + ", ".join(REVALIDATION_RESULTS),
                "result",
            )
        matches: List[tuple] = []
        for check in self.config.revalidation_checks.values():
            if wanted_offer is not None and check.offer_id != wanted_offer:
                continue
            if wanted_result is not None and check.result != wanted_result:
                continue
            matches.append(
                (_parse_instant(check.checked_at, "checked_at"), check.check_id, check)
            )
        matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
        page = matches[offset : offset + limit]
        return {
            "data": [_check_dict(c) for _, _, c in page],
            "meta": {"count": len(matches), "offset": offset, "limit": limit},
        }

    @tool
    @_guarded
    def reissue_room_offer(
        self,
        offer_id: str,
        reason: str,
        new_check_in_date: Optional[str] = None,
        new_check_out_date: Optional[str] = None,
        room_type_code: Optional[str] = None,
    ) -> dict:
        """Issue a fresh replacement quote from an existing offer after a rail change.

        Args:
            offer_id: Original offer to replace, e.g. SF-000001; it may already be
                expired, but a withdrawn original cannot be replaced.
            reason: Why it is replaced, e.g. "rail schedule change requires 19 Sep
                check-in" or "wrong room type quoted".
            new_check_in_date: Replacement first stay night YYYY-MM-DD; omit to reuse
                the original check-in.
            new_check_out_date: Replacement exclusive check-out YYYY-MM-DD; omit to
                reuse the original check-out.
            room_type_code: Replacement room type at the same hotel, e.g. A2Q; omit to
                reuse the original room type.

        Returns:
            A data object for the new offer (offerId, expiresAt, price, boardType,
            freeCancellationDeadline, reissuedFrom) priced against the current rate-plan
            version; the original offer is left untouched.
        """
        offer = self._offer(_require_str(offer_id, "offer_id"))
        text = _require_str(reason, "reason")
        if offer.status == "withdrawn":
            raise _Refusal(
                "conflict",
                f"Offer {offer.offer_id} was withdrawn and cannot be reissued",
                "offer_id",
            )
        check_in = (
            _parse_date(new_check_in_date, "new_check_in_date")
            if new_check_in_date is not None
            else _parse_date(offer.check_in_date, "check_in_date")
        )
        check_out = (
            _parse_date(new_check_out_date, "new_check_out_date")
            if new_check_out_date is not None
            else _parse_date(offer.check_out_date, "check_out_date")
        )
        if check_out <= check_in:
            raise _Refusal(
                "invalid_request",
                "new_check_out_date must be after new_check_in_date",
                "new_check_out_date",
            )
        hotel = self._hotel(offer.hotel_id)
        code = (
            _require_str(room_type_code, "room_type_code")
            if room_type_code is not None
            else offer.room_type_code
        )
        room = self._room_type(hotel.hotel_id, code)
        plan = _current_rate_plan(self.config, offer.rate_plan_code)
        if plan is None:
            raise _Refusal(
                "invalid_request",
                f"Rate plan {offer.rate_plan_code} has no published version to price a "
                f"replacement; publish or revise the plan first",
                "offer_id",
            )
        blockers = _issuance_blockers(
            self.config,
            hotel,
            room,
            plan,
            check_in,
            check_out,
            offer.adults,
            offer.children,
            offer.rooms,
        )
        if blockers:
            raise _Refusal(
                "invalid_request",
                "replacement offer refused: " + "; ".join(blockers),
                "new_check_in_date",
            )
        candidate = self.config.model_copy(deep=True)
        replacement = self._build_offer(
            candidate,
            hotel,
            room,
            plan,
            check_in,
            check_out,
            offer.adults,
            offer.children,
            offer.rooms,
            reissued_from=offer.offer_id,
            reissue_reason=text,
        )
        self.config = candidate
        return {"data": _full_offer_dict(self.config, replacement)}
    # -- inventory and rates ------------------------------------------------

    @tool
    @_guarded
    def update_room_availability(
        self,
        hotel_id: str,
        room_type_code: str,
        stay_date: str,
        rooms_remaining: int,
        reason: str,
    ) -> dict:
        """Append a per-night inventory observation, superseding the earlier row for that night.

        Args:
            hotel_id: Property code, e.g. TCYTO101.
            room_type_code: Room type at that property, e.g. A1K.
            stay_date: Single night date YYYY-MM-DD in the property local calendar.
            rooms_remaining: Rooms sellable for that night; 0 means sold out.
            reason: Why the observation changed, e.g. "correct mistaken sold-out entry".

        Returns:
            A data object with the new roomsRemaining, derived status, asOf and reason,
            plus a supersedes object describing the prior effective row (or null when the
            night had none). Already-issued offers keep their recorded evidence.
        """
        hotel = self._hotel(_require_str(hotel_id, "hotel_id"))
        room = self._room_type(hotel.hotel_id, _require_str(room_type_code, "room_type_code"))
        night = _parse_date(stay_date, "stay_date")
        remaining = _require_int(rooms_remaining, "rooms_remaining")
        if remaining < 0:
            raise _Refusal(
                "invalid_request", "rooms_remaining must be 0 or greater", "rooms_remaining"
            )
        text = _require_str(reason, "reason")

        prior = _effective_availability(
            self.config, hotel.hotel_id, room.room_type_code, night.isoformat()
        )
        candidate = self.config.model_copy(deep=True)
        seq = len(candidate.room_availability)
        new_id = f"AV-{seq + 1:04d}"
        while new_id in candidate.room_availability:
            seq += 1
            new_id = f"AV-{seq + 1:04d}"
        if prior is not None:
            candidate.room_availability[prior.availability_id].superseded = True
        row = RoomAvailability(
            availability_id=new_id,
            hotel_id=hotel.hotel_id,
            room_type_code=room.room_type_code,
            stay_date=night.isoformat(),
            rooms_remaining=remaining,
            status=_availability_status(remaining),
            as_of=candidate.current_time,
            reason=text,
            superseded=False,
        )
        candidate.room_availability[new_id] = row
        self.config = candidate
        return {
            "data": {
                "hotelId": row.hotel_id,
                "roomTypeCode": row.room_type_code,
                "stayDate": row.stay_date,
                "roomsRemaining": row.rooms_remaining,
                "status": row.status,
                "asOf": row.as_of,
                "reason": row.reason,
                "supersedes": (
                    None
                    if prior is None
                    else {
                        "roomsRemaining": prior.rooms_remaining,
                        "status": prior.status,
                        "asOf": prior.as_of,
                        "reason": prior.reason,
                    }
                ),
            }
        }

    def _validated_plan_terms(
        self,
        board_type: str,
        refundable: bool,
        nightly_rate: str,
        cancellation_penalty_amount: Optional[str],
        free_cancellation_hours_before_check_in: Optional[int],
        min_nights: int,
        max_nights: int,
    ) -> dict:
        board = _require_str(board_type, "board_type")
        if board not in BOARD_TYPES:
            raise _Refusal(
                "invalid_request",
                "board_type must be one of " + ", ".join(BOARD_TYPES),
                "board_type",
            )
        is_refundable = _require_bool(refundable, "refundable")
        rate = _parse_money(nightly_rate, "nightly_rate")
        if rate < 0:
            raise _Refusal(
                "invalid_request", "nightly_rate must be 0 or greater", "nightly_rate"
            )
        if rate > _MAX_NIGHTLY_RATE:
            raise _Refusal(
                "invalid_request",
                f"nightly_rate must not exceed {_money(_MAX_NIGHTLY_RATE)} CAD",
                "nightly_rate",
            )
        hours: Optional[int] = None
        if is_refundable:
            if free_cancellation_hours_before_check_in is None:
                raise _Refusal(
                    "invalid_request",
                    "a refundable plan requires free_cancellation_hours_before_check_in",
                    "free_cancellation_hours_before_check_in",
                )
            hours = _require_int(
                free_cancellation_hours_before_check_in,
                "free_cancellation_hours_before_check_in",
            )
            if hours <= 0:
                raise _Refusal(
                    "invalid_request",
                    "free_cancellation_hours_before_check_in must be positive for a "
                    "refundable plan",
                    "free_cancellation_hours_before_check_in",
                )
        elif free_cancellation_hours_before_check_in is not None:
            raise _Refusal(
                "invalid_request",
                "a non-refundable plan cannot carry a free-cancellation window",
                "free_cancellation_hours_before_check_in",
            )
        penalty = Decimal("0.00")
        if cancellation_penalty_amount is not None:
            penalty = _parse_money(cancellation_penalty_amount, "cancellation_penalty_amount")
            if penalty < 0:
                raise _Refusal(
                    "invalid_request",
                    "cancellation_penalty_amount must be 0 or greater",
                    "cancellation_penalty_amount",
                )
            if penalty > _MAX_PENALTY_AMOUNT:
                raise _Refusal(
                    "invalid_request",
                    f"cancellation_penalty_amount must not exceed "
                    f"{_money(_MAX_PENALTY_AMOUNT)} CAD",
                    "cancellation_penalty_amount",
                )
        minimum = _require_int(min_nights, "min_nights")
        maximum = _require_int(max_nights, "max_nights")
        if minimum < 1:
            raise _Refusal("invalid_request", "min_nights must be 1 or greater", "min_nights")
        if maximum < 1:
            raise _Refusal("invalid_request", "max_nights must be 1 or greater", "max_nights")
        if minimum > maximum:
            raise _Refusal(
                "invalid_request",
                "min_nights must not exceed max_nights",
                "min_nights",
            )
        worst_multiplier = max(
            (Decimal(r.rate_multiplier) for r in self.config.room_types.values()),
            default=Decimal("1.00"),
        )
        try:
            with localcontext() as ctx:
                ctx.prec = 60
                _money(rate * worst_multiplier * Decimal(maximum))
        except _Refusal:
            raise _Refusal(
                "invalid_request",
                f"nightly_rate {_money(rate)} cannot be priced for a {maximum}-night "
                f"stay; use a smaller nightly_rate or max_nights",
                "nightly_rate",
            )
        return {
            "board_type": board,
            "refundable": is_refundable,
            "nightly_rate": _money(rate),
            "cancellation_penalty_amount": _money(penalty) if is_refundable else "0.00",
            "free_cancellation_hours_before_check_in": hours,
            "penalty_applies_inside_window": is_refundable,
            "min_nights": minimum,
            "max_nights": maximum,
        }

    @tool
    @_guarded
    def publish_rate_plan(
        self,
        rate_plan_code: str,
        label: str,
        board_type: str,
        refundable: bool,
        nightly_rate: str,
        free_cancellation_hours_before_check_in: Optional[int] = None,
        cancellation_penalty_amount: Optional[str] = None,
        min_nights: int = 1,
        max_nights: int = 7,
    ) -> dict:
        """Publish a brand-new rate plan at version 1 so later searches can quote it.

        Args:
            rate_plan_code: New plan identifier not already published, e.g. FLEX72.
            label: Display label, e.g. "Flexible 72-hour cancellation".
            board_type: ROOM_ONLY, BREAKFAST or HALF_BOARD.
            refundable: Whether free cancellation applies up to the deadline.
            nightly_rate: Base nightly rate in CAD as a decimal string, e.g. "289.00".
            free_cancellation_hours_before_check_in: Positive hours before local
                check-in; required for refundable plans, omit or null otherwise.
            cancellation_penalty_amount: Per-room CAD penalty inside the window as a
                decimal string; defaults to "0.00".
            min_nights: Minimum stay length; default 1.
            max_nights: Maximum stay length; default 7.

        Returns:
            A data object for the new version 1 (ratePlanCode, version, boardType,
            refundable, nightlyRate, cancellationPenaltyAmount, status, publishedAt).
        """
        code = _require_str(rate_plan_code, "rate_plan_code")
        for plan in self.config.rate_plans.values():
            if plan.rate_plan_code == code:
                raise _Refusal(
                    "conflict",
                    f"Rate plan {code} already exists; use revise_rate_plan for a new version",
                    "rate_plan_code",
                )
        text = _require_str(label, "label")
        terms = self._validated_plan_terms(
            board_type,
            refundable,
            nightly_rate,
            cancellation_penalty_amount,
            free_cancellation_hours_before_check_in,
            min_nights,
            max_nights,
        )
        candidate = self.config.model_copy(deep=True)
        plan = RatePlan(
            rate_plan_key=f"{code}:1",
            rate_plan_code=code,
            version=1,
            label=text,
            status="current",
            superseded_by_version=None,
            published_at=candidate.current_time,
            **terms,
        )
        candidate.rate_plans[plan.rate_plan_key] = plan
        self.config = candidate
        return {"data": _rate_plan_dict(plan)}

    @tool
    @_guarded
    def revise_rate_plan(
        self,
        rate_plan_code: str,
        label: str,
        board_type: str,
        refundable: bool,
        nightly_rate: str,
        free_cancellation_hours_before_check_in: Optional[int] = None,
        cancellation_penalty_amount: Optional[str] = None,
        min_nights: int = 1,
        max_nights: int = 7,
    ) -> dict:
        """Create an immutable successor version of an existing rate plan.

        Args:
            rate_plan_code: Existing plan code to revise, e.g. FLEX48.
            label: Display label for the new version.
            board_type: ROOM_ONLY, BREAKFAST or HALF_BOARD.
            refundable: Whether the new version permits free cancellation.
            nightly_rate: New base nightly rate in CAD as a decimal string, e.g. "309.00".
            free_cancellation_hours_before_check_in: Positive hours before local
                check-in; required for refundable versions, omit or null otherwise.
            cancellation_penalty_amount: Per-room CAD penalty inside the window as a
                decimal string; defaults to "0.00".
            min_nights: Minimum stay length; default 1.
            max_nights: Maximum stay length; default 7.

        Returns:
            A data object for the new version (ratePlanCode, version, terms, status,
            publishedAt) with a supersedes object naming the version it replaced. Only
            new searches and reissues quote the new version.
        """
        code = _require_str(rate_plan_code, "rate_plan_code")
        previous = _current_rate_plan(self.config, code)
        if previous is None:
            raise _Refusal(
                "not_found", f"No rate plan with rate_plan_code {code}", "rate_plan_code"
            )
        text = _require_str(label, "label")
        terms = self._validated_plan_terms(
            board_type,
            refundable,
            nightly_rate,
            cancellation_penalty_amount,
            free_cancellation_hours_before_check_in,
            min_nights,
            max_nights,
        )
        unchanged = (
            previous.label == text
            and previous.board_type == terms["board_type"]
            and previous.refundable == terms["refundable"]
            and previous.nightly_rate == terms["nightly_rate"]
            and previous.cancellation_penalty_amount == terms["cancellation_penalty_amount"]
            and previous.free_cancellation_hours_before_check_in
            == terms["free_cancellation_hours_before_check_in"]
            and previous.min_nights == terms["min_nights"]
            and previous.max_nights == terms["max_nights"]
        )
        if unchanged:
            raise _Refusal(
                "conflict",
                f"Rate plan {code} v{previous.version} already carries these terms; "
                f"supply changed terms to create a new version",
                "rate_plan_code",
            )
        candidate = self.config.model_copy(deep=True)
        version = previous.version + 1
        plan = RatePlan(
            rate_plan_key=f"{code}:{version}",
            rate_plan_code=code,
            version=version,
            label=text,
            status="current",
            superseded_by_version=None,
            published_at=candidate.current_time,
            **terms,
        )
        candidate.rate_plans[plan.rate_plan_key] = plan
        prior = candidate.rate_plans[previous.rate_plan_key]
        prior.status = "superseded"
        prior.superseded_by_version = version
        self.config = candidate
        payload = _rate_plan_dict(plan)
        payload["supersedes"] = {
            "version": prior.version,
            "status": prior.status,
            "supersededByVersion": prior.superseded_by_version,
        }
        return {"data": payload}


DATABASE_SCHEMA = [
    Hotel,
    RoomType,
    RatePlan,
    RoomAvailability,
    PriceChange,
    PriceVariations,
    Price,
    RoomOffer,
    RevalidationCheck,
    MainModel,
]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits."""
    hotels = after.get("hotels", {}) or {}
    room_types = after.get("room_types", {}) or {}
    availability = after.get("room_availability", {}) or {}

    for key, room in room_types.items():
        if room.get("hotel_id") not in hotels:
            raise ValueError(
                f"room_types[{key}].hotel_id {room.get('hotel_id')} is not a known hotel; "
                f"add the hotel first or use one of {sorted(hotels)}"
            )

    for key, row in availability.items():
        hotel_id = row.get("hotel_id")
        code = row.get("room_type_code")
        if hotel_id not in hotels:
            raise ValueError(
                f"room_availability[{key}].hotel_id {hotel_id} is not a known hotel; "
                f"use one of {sorted(hotels)}"
            )
        if f"{hotel_id}:{code}" not in room_types:
            raise ValueError(
                f"room_availability[{key}].room_type_code {code} does not belong to hotel "
                f"{hotel_id}; use a room type declared for that hotel"
            )
        remaining = row.get("rooms_remaining")
        expected = "sold_out" if remaining == 0 else "available"
        if row.get("status") not in ("available", "sold_out", "closed"):
            raise ValueError(
                f"room_availability[{key}].status must be available, sold_out or closed"
            )
        if row.get("status") == "available" and expected == "sold_out":
            raise ValueError(
                f"room_availability[{key}].status available contradicts rooms_remaining 0; "
                f"use sold_out or set rooms_remaining above 0"
            )

    before_offers = before.get("room_offers", {}) or {}
    for offer_id, offer in (after.get("room_offers", {}) or {}).items():
        prior = before_offers.get(offer_id)
        if prior is not None and prior != offer:
            if (
                prior.get("price") != offer.get("price")
                or prior.get("check_in_date") != offer.get("check_in_date")
                or prior.get("check_out_date") != offer.get("check_out_date")
            ):
                raise ValueError(
                    f"room_offers[{offer_id}] is an immutable quote; its price or dates cannot "
                    f"be edited. Withdraw it and reissue a replacement offer instead."
                )


TOOL_CLASS = StayFinder
