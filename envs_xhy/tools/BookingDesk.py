"""BookingDesk — TravelClub trip leader's purchase-execution desk.

Owns: registered booking authorizations, provider revalidation evidence,
rail/flight/lodging reservation records, payment requests, refund requests,
and rail schedule-change cases.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

CONVERSION_RATE = 0.73
RATE_AS_OF = "2026-07-20"
PASSPORT_REQUIRED_THROUGH = "2026-09-20"
TRIP_DATES = "2026-09-18 to 2026-09-20"
FIXED_ARRIVAL_DEADLINE = "2026-09-18T16:00:00-04:00"

PROVIDER_BY_COMPONENT = {
    "rail": "RailFinder",
    "flight": "AirOffers",
    "lodging": "StayFinder",
}

RESERVATION_STATUSES = [
    "pending_payment",
    "confirmed",
    "change_pending",
    "replaced",
    "cancelled",
]
LIVE_STATUSES = ("pending_payment", "confirmed", "change_pending")
PAYMENT_STATUSES = [
    "requested",
    "authorized",
    "declined",
    "refund_requested",
    "refunded",
]
REVALIDATION_RESULTS = [
    "confirmed",
    "price_changed",
    "unavailable",
    "expired",
    "version_superseded",
    "withdrawn",
]
SCHEDULE_RELATIONSHIPS = [
    "SCHEDULED",
    "MODIFIED",
    "DELETED",
    "NEW",
    "SKIPPED",
    "NO_SERVICE",
]
EFFECTS = [
    "NO_SERVICE",
    "REDUCED_SERVICE",
    "SIGNIFICANT_DELAYS",
    "DETOUR",
    "MODIFIED_SERVICE",
    "ADDITIONAL_SERVICE",
    "STOP_MOVED",
    "OTHER_EFFECT",
]
CORRECTABLE_FIELDS = [
    "travellers[i].email",
    "travellers[i].phone",
    "travellers[i].passport.number",
    "travellers[i].passport.issuing_country",
    "travellers[i].passport.expiry_date",
    "provider_order_reference",
    "notes",
]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _money(value: float) -> float:
    """Round a USD figure to cents with HALF_UP on decimal text; non-finite input is refused."""
    dec = Decimal(str(value))
    if not dec.is_finite():
        raise _Refusal(error("invalid_amount", f"{value!r} is not a finite amount."))
    try:
        return float(dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except Exception:
        raise _Refusal(error("invalid_amount", f"{value!r} is outside the supported amount range."))


def to_usd(provider_amount: float) -> float:
    return _money(float(Decimal(str(provider_amount)) * Decimal(str(CONVERSION_RATE))))


def parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant; naive values are treated as UTC."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected an ISO-8601 date-time string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def parse_date(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("expected a YYYY-MM-DD date string")
    text = value.strip()
    parsed = date.fromisoformat(text)
    if parsed.isoformat() != text:
        raise ValueError("date must be exactly YYYY-MM-DD")
    return parsed


def error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _reject(code: str, message: str, field: Optional[str] = None) -> dict:
    return error(code, message, field)


# --------------------------------------------------------------------------
# Nested models
# --------------------------------------------------------------------------

class DocumentClearance(BaseModel):
    passport_number: str
    issuing_country: str
    expiry_date: str
    checked_at: str
    status: str


class RailOffer(BaseModel):
    provider_offer_id: str
    provider_currency: str = "CAD"
    provider_amount: float
    trip_id: str
    service_date: str
    timetable_version: str
    departure_at: str
    arrival_at: str
    fare_class: str
    travellers: int = 1
    fare_rule_code: str
    refundable: bool = True
    free_cancellation_hours_before_departure: int = 0
    refund_percent_before_window: float = 100.0
    refund_percent_inside_window: float = 0.0
    free_cancellation_deadline: Optional[str] = None
    offer_expires_at: Optional[str] = None


class MoneyBlock(BaseModel):
    currency: str
    total: str


class FlightSegment(BaseModel):
    origin: str
    destination: str
    departure_at: str
    arrival_at: str
    departure_zone: str
    arrival_zone: str


class FlightOffer(BaseModel):
    offer_id: str
    price: MoneyBlock
    fare_rule_code: str
    fare_rule_version: str
    itineraries: List[FlightSegment] = Field(default_factory=list)
    cabin: Optional[str] = None
    last_ticketing_date: Optional[str] = None
    instant_ticketing_required: bool = False
    number_of_bookable_seats: Optional[int] = None
    refundable: bool = True
    refund_penalty_amount: float = 0.0
    free_cancellation_hours_before_departure: int = 0
    penalty_applies_inside_hours: bool = True
    offer_expires_at: Optional[str] = None


class LodgingOffer(BaseModel):
    offer_id: str
    price: MoneyBlock
    rate_plan_code: str
    rate_plan_version: str
    hotel_id: str
    room_type_code: str
    check_in_date: str
    check_out_date: str
    nights: int = 1
    rooms: int = 1
    refundable: bool = True
    cancellation_penalty_amount: float = 0.0
    free_cancellation_hours_before_check_in: int = 0
    penalty_applies_inside_window: bool = True
    free_cancellation_deadline: Optional[str] = None
    offer_expires_at: Optional[str] = None


class AcceptedOffers(BaseModel):
    rail: RailOffer
    flight: FlightOffer
    lodging: LodgingOffer


class BookingAuthorization(BaseModel):
    authorization_reference: str
    trip_case_reference: str
    member_reference: str
    traveller_name: str
    party_size: int
    budget_usd: float
    currency: str = "USD"
    arrival_deadline: str
    document_clearance: DocumentClearance
    payment_method_reference: str
    accepted_offers: AcceptedOffers
    issued_at: str
    registered_at: str
    status: Literal["issued", "consumed", "withdrawn"] = "issued"
    consumed_at: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdrawal_reason: Optional[str] = None


class OfferRevalidation(BaseModel):
    revalidation_reference: str
    authorization_reference: str
    component: Literal["rail", "flight", "lodging"]
    provider: str
    provider_offer_id: str
    checked_at: str
    result: Literal[
        "confirmed",
        "price_changed",
        "unavailable",
        "expired",
        "version_superseded",
        "withdrawn",
    ]
    confirmed_total: Optional[float] = None
    confirmed_currency: Optional[str] = None
    version_checked: Optional[str] = None
    reasons: List[str] = Field(default_factory=list)


class Passport(BaseModel):
    number: str
    issuing_country: str
    expiry_date: str


class Traveller(BaseModel):
    first_name: str
    last_name: str
    date_of_birth: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    passport: Optional[Passport] = None


class RailService(BaseModel):
    trip_id: str
    service_date: str
    timetable_version: str
    departure_at: str
    arrival_at: str
    fare_class: str


class FlightService(BaseModel):
    segments: List[FlightSegment] = Field(default_factory=list)
    cabin: Optional[str] = None


class LodgingService(BaseModel):
    hotel_id: str
    room_type_code: str
    check_in_date: str
    check_out_date: str
    rooms: int = 1


class ServiceDetail(BaseModel):
    trip_id: Optional[str] = None
    service_date: Optional[str] = None
    timetable_version: Optional[str] = None
    departure_at: Optional[str] = None
    arrival_at: Optional[str] = None
    fare_class: Optional[str] = None
    segments: List[FlightSegment] = Field(default_factory=list)
    cabin: Optional[str] = None
    hotel_id: Optional[str] = None
    room_type_code: Optional[str] = None
    check_in_date: Optional[str] = None
    check_out_date: Optional[str] = None
    rooms: Optional[int] = None


class FareTerms(BaseModel):
    fare_rule_code: Optional[str] = None
    fare_rule_version: Optional[str] = None
    rate_plan_code: Optional[str] = None
    rate_plan_version: Optional[str] = None
    refundable: bool = True
    free_cancellation_hours_before_departure: Optional[int] = None
    refund_percent_before_window: Optional[float] = None
    refund_percent_inside_window: Optional[float] = None
    refund_penalty_amount: Optional[float] = None
    penalty_applies_inside_hours: Optional[bool] = None
    cancellation_penalty_amount: Optional[float] = None
    free_cancellation_hours_before_check_in: Optional[int] = None
    penalty_applies_inside_window: Optional[bool] = None
    free_cancellation_deadline: Optional[str] = None


class Conversion(BaseModel):
    rate: float = CONVERSION_RATE
    rate_as_of: str = RATE_AS_OF
    usd_amount: float


class AssociatedRecord(BaseModel):
    reference: str
    originSystemCode: str
    creationDateTime: Optional[str] = None


class ChangedField(BaseModel):
    field: str
    previous: Optional[str] = None
    current: Optional[str] = None


class Correction(BaseModel):
    corrected_at: str
    reason: str
    changed_fields: List[ChangedField] = Field(default_factory=list)


class Cancellation(BaseModel):
    cancelled_at: str
    reason: str
    fare_rule_applied: str
    refund_due_usd: float
    refund_reference: Optional[str] = None


class Reservation(BaseModel):
    reservation_reference: str
    component: Literal["rail", "flight", "lodging"]
    trip_case_reference: str
    authorization_reference: str
    provider: str
    provider_offer_id: str
    provider_order_reference: str
    associated_records: List[AssociatedRecord] = Field(default_factory=list)
    travellers: List[Traveller] = Field(default_factory=list)
    service: ServiceDetail
    provider_amount: float
    provider_currency: str = "CAD"
    conversion: Conversion
    fare_terms: FareTerms
    status: Literal[
        "pending_payment",
        "confirmed",
        "change_pending",
        "replaced",
        "cancelled",
    ] = "pending_payment"
    revision: int = 1
    supersedes: Optional[str] = None
    superseded_by: Optional[str] = None
    payment_reference: Optional[str] = None
    payment_status: Optional[
        Literal["requested", "authorized", "declined", "refund_requested", "refunded"]
    ] = None
    corrections: List[Correction] = Field(default_factory=list)
    cancellation: Optional[Cancellation] = None
    change_reference: Optional[str] = None
    notes: Optional[str] = None
    created_at: str
    updated_at: str


class PaymentRequest(BaseModel):
    request_reference: str
    kind: Literal["charge", "refund"]
    authorization_reference: str
    trip_case_reference: str
    reservation_references: List[str] = Field(default_factory=list)
    method_reference: str
    amount_usd: float
    requested_at: str
    status: Literal[
        "requested",
        "authorized",
        "declined",
        "refund_requested",
        "refunded",
        "refund_failed",
    ]
    payment_reference: Optional[str] = None
    amount_authorized_usd: Optional[float] = None
    decline_reason: Optional[str] = None
    refund_reference: Optional[str] = None
    answered_at: Optional[str] = None


class ScheduleChangeCase(BaseModel):
    change_reference: str
    trip_case_reference: str
    rail_reservation_reference: str
    notice_id: str
    trip_id: str
    service_date: str
    previous_timetable_version: str
    new_timetable_version: str
    schedule_relationship: Literal[
        "SCHEDULED", "MODIFIED", "DELETED", "NEW", "SKIPPED", "NO_SERVICE"
    ]
    effect: Literal[
        "NO_SERVICE",
        "REDUCED_SERVICE",
        "SIGNIFICANT_DELAYS",
        "DETOUR",
        "MODIFIED_SERVICE",
        "ADDITIONAL_SERVICE",
        "STOP_MOVED",
        "OTHER_EFFECT",
    ]
    published_at: str
    decision_deadline: str
    summary: str
    matched_at: str
    status: Literal["open", "authorized", "declined", "completed"] = "open"
    decision: Optional[Literal["authorize", "decline"]] = None
    decided_at: Optional[str] = None
    decided_after_deadline: bool = False
    reason: Optional[str] = None
    replacement_rail_offer: Optional[RailOffer] = None
    replacement_lodging_offer: Optional[LodgingOffer] = None
    rail_replacement_reservation_reference: Optional[str] = None
    lodging_replacement_reservation_reference: Optional[str] = None
    rail_delta_usd: Optional[float] = None
    lodging_delta_usd: Optional[float] = None
    cost_delta_usd: Optional[float] = None


# --------------------------------------------------------------------------
# Main model
# --------------------------------------------------------------------------

class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    authorizations: Dict[str, BookingAuthorization] = Field(default_factory=dict)
    revalidations: Dict[str, OfferRevalidation] = Field(default_factory=dict)
    reservations: Dict[str, Reservation] = Field(default_factory=dict)
    payment_requests: Dict[str, PaymentRequest] = Field(default_factory=dict)
    change_cases: Dict[str, ScheduleChangeCase] = Field(default_factory=dict)
    revalidation_seq: int = 0
    reservation_seq: int = 0
    payment_request_seq: int = 0
    change_seq: int = 0


DATABASE_SCHEMA = [
    DocumentClearance,
    RailOffer,
    MoneyBlock,
    FlightSegment,
    FlightOffer,
    LodgingOffer,
    AcceptedOffers,
    BookingAuthorization,
    OfferRevalidation,
    Passport,
    Traveller,
    RailService,
    FlightService,
    LodgingService,
    ServiceDetail,
    FareTerms,
    Conversion,
    AssociatedRecord,
    ChangedField,
    Correction,
    Cancellation,
    Reservation,
    PaymentRequest,
    ScheduleChangeCase,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": ["/current_time"],
    "advance": [],
    "protected": [
        "/authorizations",
        "/revalidations",
        "/reservations",
        "/payment_requests",
        "/change_cases",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits (host owns paths and counters)."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")
    # Reservation references must stay keyed by their own reference.
    for key, row in (after.get("reservations") or {}).items():
        if row.get("reservation_reference") != key:
            raise ValueError(
                f"reservation {key}: reservation_reference must equal the dictionary key "
                f"'{key}' (got {row.get('reservation_reference')!r})"
            )
    for key, row in (after.get("authorizations") or {}).items():
        if row.get("authorization_reference") != key:
            raise ValueError(
                f"authorization {key}: authorization_reference must equal the dictionary key "
                f"'{key}' (got {row.get('authorization_reference')!r})"
            )
    for key, row in (after.get("payment_requests") or {}).items():
        if row.get("request_reference") != key:
            raise ValueError(
                f"payment request {key}: request_reference must equal the dictionary key '{key}'"
            )
    for key, row in (after.get("change_cases") or {}).items():
        if row.get("change_reference") != key:
            raise ValueError(
                f"change case {key}: change_reference must equal the dictionary key '{key}'"
            )
    # Revision chains must point at records that exist.
    reservations = after.get("reservations") or {}
    for key, row in reservations.items():
        sup = row.get("superseded_by")
        if sup is not None and sup not in reservations:
            raise ValueError(
                f"reservation {key}: superseded_by {sup!r} does not exist; "
                f"accepted values are {sorted(reservations)}"
            )
        if sup is not None and reservations[sup].get("supersedes") != key:
            raise ValueError(
                f"reservation {key}: superseded_by {sup!r} but that row's supersedes is "
                f"{reservations[sup].get('supersedes')!r}, not {key!r}"
            )
    # A reservation's authorization must exist.
    authorizations = after.get("authorizations") or {}
    for key, row in reservations.items():
        auth = row.get("authorization_reference")
        if auth not in authorizations:
            raise ValueError(
                f"reservation {key}: authorization_reference {auth!r} does not exist"
            )
    # Change cases must reference an existing rail reservation.
    for key, row in (after.get("change_cases") or {}).items():
        rail = row.get("rail_reservation_reference")
        if rail not in reservations:
            raise ValueError(
                f"change case {key}: rail_reservation_reference {rail!r} does not exist"
            )


TRIP_LOCAL_OFFSET = timezone(timedelta(hours=-4))


class _Refusal(Exception):
    """Carries a native refusal envelope out of a private helper."""

    def __init__(self, payload: dict):
        super().__init__(payload)
        self.payload = payload


def _fail(code: str, message: str, field: Optional[str] = None):
    raise _Refusal(error(code, message, field))


def _is_str(value) -> bool:
    return isinstance(value, str)


def _is_num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _instant(value, field: str) -> datetime:
    if not _is_str(value):
        _fail("invalid_datetime", f"{field} must be an ISO-8601 date-time string.", field)
    try:
        return parse_instant(value)
    except Exception:
        _fail(
            "invalid_datetime",
            f"{field} is not a valid ISO-8601 date-time: {value!r}.",
            field,
        )


def _datev(value, field: str) -> date:
    if not _is_str(value):
        _fail("invalid_date", f"{field} must be a YYYY-MM-DD date string.", field)
    try:
        return parse_date(value)
    except Exception:
        _fail("invalid_date", f"{field} must be an exact YYYY-MM-DD date: {value!r}.", field)


def _utc_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _component_currency(amount: float) -> float:
    return float(Decimal(str(amount)))


def _finite_decimal(value, field: str, code: str = "invalid_amount") -> Decimal:
    """Exact Decimal for a JSON number, refusing non-numeric, non-finite and out-of-range input."""
    if not _is_num(value):
        _fail(code, f"{field} must be a JSON number.", field)
    try:
        dec = Decimal(str(value))
    except Exception:
        _fail(code, f"{field} must be a finite number.", field)
    if not dec.is_finite():
        _fail(code, f"{field} must be a finite number, not {value!r}.", field)
    try:
        as_float = float(value)
    except (OverflowError, ValueError):
        _fail(code, f"{field} {value!r} is outside the supported range.", field)
    if as_float != as_float or as_float in (float("inf"), float("-inf")):
        _fail(code, f"{field} must be a finite number.", field)
    return dec


def _finite_number(value, field: str, code: str = "invalid_amount") -> float:
    """Finite float for a JSON number, refusing non-finite and out-of-range input."""
    return float(_finite_decimal(value, field, code))


def _usd_decimal(value, field: str, code: str = "invalid_amount") -> Decimal:
    """Exact cent-rounded USD decimal from a JSON number; refuses non-finite input."""
    dec = _finite_decimal(value, field, code)
    try:
        return dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        _fail(code, f"{field} {value!r} is outside the supported amount range.", field)


class _BookingDeskCore:
    """BookingDesk helpers: clock, lookups, gates, refunds and serializers."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # clock and identifiers
    # ------------------------------------------------------------------

    def _now(self) -> datetime:
        return parse_instant(self.config.current_time)

    def _now_str(self) -> str:
        return self.config.current_time

    def _alloc(self, counter: str, prefix: str, width: int, existing: dict) -> str:
        while True:
            setattr(self.config, counter, getattr(self.config, counter) + 1)
            ref = f"{prefix}{getattr(self.config, counter):0{width}d}"
            if ref not in existing:
                return ref

    def _alloc_reservation(self, component: str):
        while True:
            self.config.reservation_seq += 1
            seq = self.config.reservation_seq
            ref = f"BK-{component.upper()}-{seq:04d}"
            if ref not in self.config.reservations:
                return ref, seq

    def _provider_order_reference(self, component: str, seq: int) -> str:
        if component == "rail":
            return f"RAIL-RET-{seq:05d}"
        if component == "flight":
            return f"FLT-ORD-{seq:06d}"
        return f"HTL-BKG-{seq:06d}"

    def _associated_records(self, component: str, seq: int) -> List[AssociatedRecord]:
        if component == "rail":
            return []
        stamp = _utc_z(self._now())
        if component == "flight":
            return [AssociatedRecord(reference=f"NC{seq:05d}", originSystemCode="GDS", creationDateTime=stamp)]
        return [AssociatedRecord(reference=f"PNR-{seq:05d}", originSystemCode="GDS", creationDateTime=stamp)]

    # ------------------------------------------------------------------
    # authorization lookups
    # ------------------------------------------------------------------

    def _auth_for_case(self, case: str) -> List[BookingAuthorization]:
        rows = [a for a in self.config.authorizations.values() if a.trip_case_reference == case]
        rows.sort(key=lambda a: (a.registered_at, a.authorization_reference))
        return rows

    def _newest_auth(self, case: str) -> Optional[BookingAuthorization]:
        """Latest registered authorization for a case, by registration order."""
        newest: Optional[BookingAuthorization] = None
        for row in self.config.authorizations.values():
            if row.trip_case_reference == case:
                newest = row
        return newest

    def _get_auth(self, reference: str) -> Optional[BookingAuthorization]:
        return self.config.authorizations.get(reference)

    def _require_auth(self, reference) -> BookingAuthorization:
        if not _is_str(reference):
            _fail("invalid_argument", "authorization_reference must be a string.", "authorization_reference")
        auth = self._get_auth(reference)
        if auth is None:
            _fail(
                "authorization_not_found",
                f"No booking authorization {reference!r} is registered.",
                "authorization_reference",
            )
        return auth

    def _offer_id(self, auth: BookingAuthorization, component: str) -> str:
        if component == "rail":
            return auth.accepted_offers.rail.provider_offer_id
        if component == "flight":
            return auth.accepted_offers.flight.offer_id
        return auth.accepted_offers.lodging.offer_id

    def _offer_amount(self, auth: BookingAuthorization, component: str) -> float:
        if component == "rail":
            return _component_currency(auth.accepted_offers.rail.provider_amount)
        if component == "flight":
            return _component_currency(Decimal(str(auth.accepted_offers.flight.price.total)))
        return _component_currency(Decimal(str(auth.accepted_offers.lodging.price.total)))

    def _offer_currency(self, auth: BookingAuthorization, component: str) -> str:
        if component == "rail":
            return auth.accepted_offers.rail.provider_currency
        if component == "flight":
            return auth.accepted_offers.flight.price.currency
        return auth.accepted_offers.lodging.price.currency

    def _offer_version(self, auth: BookingAuthorization, component: str) -> str:
        if component == "rail":
            return auth.accepted_offers.rail.timetable_version
        if component == "flight":
            return auth.accepted_offers.flight.fare_rule_version
        return auth.accepted_offers.lodging.rate_plan_version

    def _offer_expiry(self, auth: BookingAuthorization, component: str) -> Optional[str]:
        if component == "rail":
            return auth.accepted_offers.rail.offer_expires_at
        if component == "flight":
            return auth.accepted_offers.flight.offer_expires_at
        return auth.accepted_offers.lodging.offer_expires_at

    def _offer_arrival(self, auth: BookingAuthorization, component: str) -> Optional[str]:
        if component == "rail":
            return auth.accepted_offers.rail.arrival_at
        if component == "flight":
            segs = auth.accepted_offers.flight.itineraries
            return segs[-1].arrival_at if segs else None
        return None

    def _latest_revalidation(
        self, auth_reference: str, component: str, offer_id: str
    ) -> Optional[OfferRevalidation]:
        found = None
        for row in self.config.revalidations.values():
            if (
                row.authorization_reference == auth_reference
                and row.component == component
                and row.provider_offer_id == offer_id
            ):
                found = row
        return found

    def _live_for(
        self, case: str, component: str, auth_reference: Optional[str] = None
    ) -> Optional[Reservation]:
        for row in self.config.reservations.values():
            if row.trip_case_reference != case or row.component != component:
                continue
            if auth_reference is not None and row.authorization_reference != auth_reference:
                continue
            if row.status in LIVE_STATUSES:
                return row
        return None

    def _live_reservations(self, case: str) -> List[Reservation]:
        return [
            r
            for r in self.config.reservations.values()
            if r.trip_case_reference == case and r.status in LIVE_STATUSES
        ]

    def _travel_total(self, case: str) -> float:
        total = Decimal("0")
        for row in self._live_reservations(case):
            total += Decimal(str(row.conversion.usd_amount))
        return _money(float(total))

    def _document_block(self, auth: BookingAuthorization) -> Optional[tuple]:
        clearance = auth.document_clearance
        if clearance.status != "cleared":
            return (
                "document_not_cleared",
                f"Document clearance for member {auth.member_reference} is {clearance.status!r}; "
                "a cleared passport is required.",
            )
        try:
            expiry = parse_date(clearance.expiry_date)
        except Exception:
            return (
                "document_not_cleared",
                f"Passport expiry {clearance.expiry_date!r} is not a valid date.",
            )
        if expiry < parse_date(PASSPORT_REQUIRED_THROUGH):
            return (
                "document_not_cleared",
                f"Passport expires {clearance.expiry_date}, before {PASSPORT_REQUIRED_THROUGH}.",
            )
        return None

    def _purchase_block(self, auth: BookingAuthorization, component: str) -> Optional[tuple]:
        """First gate blocking purchase of the accepted offer, as (code, message)."""
        newest = self._newest_auth(auth.trip_case_reference)
        if newest is not auth:
            return (
                "superseded_authorization",
                f"Authorization {auth.authorization_reference} is not the newest for trip case "
                f"{auth.trip_case_reference}; use {newest.authorization_reference if newest else 'none'}.",
            )
        if auth.status == "withdrawn":
            return (
                "authorization_not_purchasable",
                f"Authorization {auth.authorization_reference} was withdrawn; no purchase is possible.",
            )
        if auth.status == "consumed":
            return (
                "authorization_consumed",
                f"Authorization {auth.authorization_reference} is consumed; every accepted component is already reserved.",
            )
        existing = self._live_for(auth.trip_case_reference, component, auth.authorization_reference)
        if existing is not None:
            return (
                "component_already_reserved",
                f"Component {component} already holds live reservation {existing.reservation_reference}.",
            )
        offer_id = self._offer_id(auth, component)
        verdict = self._latest_revalidation(auth.authorization_reference, component, offer_id)
        if verdict is None:
            return (
                "revalidation_required",
                f"No revalidation is recorded for {component} offer {offer_id}; record the provider verdict first.",
            )
        if verdict.result == "price_changed":
            return (
                "price_changed",
                f"The provider repriced {component} offer {offer_id} at {verdict.confirmed_total} "
                f"{verdict.confirmed_currency or ''}; the coordinator must re-accept the itinerary in TripDesk.",
            )
        if verdict.result != "confirmed":
            return (
                "revalidation_not_confirmed",
                f"The latest verdict for {component} offer {offer_id} is {verdict.result!r}, not confirmed.",
            )
        if verdict.version_checked != self._offer_version(auth, component):
            return (
                "revalidation_version_superseded",
                f"Verdict {verdict.revalidation_reference} checked version {verdict.version_checked!r}; "
                f"offer {offer_id} is now {self._offer_version(auth, component)!r}.",
            )
        registered = self._offer_amount(auth, component)
        if verdict.confirmed_total is None or _money(verdict.confirmed_total) != registered:
            return (
                "price_changed",
                f"Provider confirmed {verdict.confirmed_total} for offer {offer_id} but the accepted amount is "
                f"{registered}; the coordinator must re-accept in TripDesk.",
            )
        expiry = self._offer_expiry(auth, component)
        if expiry is not None and self._now() >= _instant(expiry, "offer_expires_at"):
            return (
                "offer_expired",
                f"Offer {offer_id} expired at {expiry}.",
            )
        return self._document_block(auth)

    # ------------------------------------------------------------------
    # refund computation
    # ------------------------------------------------------------------

    def _refund_for(self, res: Reservation, now: datetime) -> tuple:
        """(refund_due_usd, fare_rule_applied) from the reservation's stored terms."""
        terms = res.fare_terms
        usd = Decimal(str(res.conversion.usd_amount))
        if res.payment_status != "authorized":
            return 0.0, "no payment was captured on this reservation"
        if res.component == "rail":
            code = terms.fare_rule_code or "rail fare rule"
            if not terms.refundable:
                return 0.0, f"{code} non-refundable"
            departure = parse_instant(res.service.departure_at)
            hours = (departure - now).total_seconds() / 3600.0
            window = terms.free_cancellation_hours_before_departure or 0
            if hours >= window:
                pct = Decimal(str(terms.refund_percent_before_window or 0.0))
                text = f"{code} outside free-cancellation window: {pct}% refund"
            else:
                pct = Decimal(str(terms.refund_percent_inside_window or 0.0))
                text = f"{code} inside free-cancellation window: {pct}% refund"
            amount = _money(float(usd * pct / Decimal("100")))
            return max(amount, 0.0), text
        if res.component == "flight":
            code = terms.fare_rule_code or "flight fare rule"
            if not terms.refundable:
                return 0.0, f"{code} non-refundable"
            departures = [parse_instant(s.departure_at) for s in res.service.segments]
            reference = min(departures) if departures else now
            hours = (reference - now).total_seconds() / 3600.0
            window = terms.free_cancellation_hours_before_departure or 0
            if hours >= window:
                return _money(float(usd)), f"{code} full refund outside the penalty window"
            if terms.penalty_applies_inside_hours:
                penalty = Decimal(str(to_usd(terms.refund_penalty_amount or 0.0)))
                amount = _money(float(usd - penalty))
                return max(amount, 0.0), f"{code} inside penalty window: {penalty} USD penalty"
            return _money(float(usd)), f"{code} full refund"
        code = terms.rate_plan_code or "rate plan"
        if not terms.refundable:
            return 0.0, f"{code} non-refundable"
        check_in = datetime.combine(
            parse_date(res.service.check_in_date), datetime.min.time(), tzinfo=TRIP_LOCAL_OFFSET
        )
        hours = (check_in - now).total_seconds() / 3600.0
        window = terms.free_cancellation_hours_before_check_in or 0
        if hours >= window:
            return _money(float(usd)), f"{code} full refund outside the cancellation window"
        if terms.penalty_applies_inside_window:
            penalty = Decimal(str(to_usd(terms.cancellation_penalty_amount or 0.0)))
            amount = _money(float(usd - penalty))
            return max(amount, 0.0), f"{code} inside cancellation window: {penalty} USD penalty"
        return _money(float(usd)), f"{code} full refund"

    # ------------------------------------------------------------------
    # serializers
    # ------------------------------------------------------------------

    def _reservation_brief(self, res: Reservation) -> dict:
        return {
            "reservation_reference": res.reservation_reference,
            "component": res.component,
            "status": res.status,
            "provider": res.provider,
            "provider_offer_id": res.provider_offer_id,
            "usd_amount": res.conversion.usd_amount,
            "revision": res.revision,
            "superseded_by": res.superseded_by,
            "change_reference": res.change_reference,
        }

    def _open_change_for(self, reservation_reference: str) -> Optional[str]:
        for case in self.config.change_cases.values():
            if (
                case.rail_reservation_reference == reservation_reference
                and case.status in ("open", "authorized")
            ):
                return case.change_reference
        return None

    def _reservation_full(self, res: Reservation) -> dict:
        data = res.model_dump()
        data["usd_amount"] = res.conversion.usd_amount
        if res.status == "cancelled" and res.cancellation is not None:
            data["refund_due_usd"] = res.cancellation.refund_due_usd
        elif res.status == "replaced":
            data["refund_due_usd"] = None
        else:
            amount, _text = self._refund_for(res, self._now())
            data["refund_due_usd"] = amount
        data["open_change_reference"] = self._open_change_for(res.reservation_reference)
        return data

    def _request_public(self, req: PaymentRequest) -> dict:
        return req.model_dump()

    def _change_public(self, case: ScheduleChangeCase) -> dict:
        data = case.model_dump()
        data["overdue"] = self._overdue(case)
        return data

    def _overdue(self, case: ScheduleChangeCase) -> bool:
        try:
            deadline = parse_instant(case.decision_deadline)
        except Exception:
            return False
        return self._now() > deadline and case.status in ("open", "authorized")

    def _auth_public(self, auth: BookingAuthorization) -> dict:
        data = auth.model_dump()
        rows = [
            r
            for r in self.config.reservations.values()
            if r.authorization_reference == auth.authorization_reference
        ]
        data["reservations"] = [self._reservation_brief(r) for r in rows]
        data["usable_for_purchase"] = self._usable(auth)
        return data

    def _usable(self, auth: BookingAuthorization) -> bool:
        if auth.status != "issued":
            return False
        now = self._now()
        for component in ("rail", "flight", "lodging"):
            expiry = self._offer_expiry(auth, component)
            if expiry is not None and now >= _instant(expiry, "offer_expires_at"):
                return False
        return True


# --------------------------------------------------------------------------
# Input validation helpers and the refusal guard
# --------------------------------------------------------------------------

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]
Scalarish = Union[str, int, float, bool, Dict[str, str], List[Dict[str, str]]]


def _safe(fn):
    import functools

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except _Refusal as exc:
            return exc.payload
        except Exception as exc:  # defensive: never leak a partial success
            return error("internal_error", f"{type(exc).__name__}: {exc}")

    return wrapper


def _text(value, field: str) -> str:
    if not _is_str(value):
        _fail("invalid_argument", f"{field} must be a string.", field)
    return value


def _mapping(value, field: str) -> dict:
    if not isinstance(value, dict):
        _fail("invalid_argument", f"{field} must be an object.", field)
    return value


def _require_keys(raw: dict, required: List[str], field: str, code: str = "invalid_argument") -> None:
    missing = [k for k in required if k not in raw or raw[k] is None]
    if missing:
        _fail(code, f"{field} is missing required keys: {', '.join(missing)}.", field)


def _number(raw: dict, key: str, field: str, code: str = "invalid_argument") -> float:
    return _finite_number(raw[key], f"{field}.{key}", code)


RAIL_OFFER_KEYS = [
    "provider_offer_id",
    "provider_currency",
    "provider_amount",
    "trip_id",
    "service_date",
    "timetable_version",
    "departure_at",
    "arrival_at",
    "fare_class",
    "fare_rule_code",
]
FLIGHT_OFFER_KEYS = ["offer_id", "price", "fare_rule_code", "fare_rule_version", "itineraries"]
LODGING_OFFER_KEYS = [
    "offer_id",
    "price",
    "rate_plan_code",
    "rate_plan_version",
    "hotel_id",
    "room_type_code",
    "check_in_date",
    "check_out_date",
]
SEGMENT_KEYS = [
    "origin",
    "destination",
    "departure_at",
    "arrival_at",
    "departure_zone",
    "arrival_zone",
]


def _price_block(raw: dict, field: str) -> dict:
    price = raw.get("price")
    if not isinstance(price, dict):
        _fail("invalid_offer", f"{field}.price must be an object with currency and total.", f"{field}.price")
    for key in ("currency", "total"):
        if key not in price or not _is_str(price[key]):
            _fail(
                "invalid_offer",
                f"{field}.price.{key} must be a string.",
                f"{field}.price.{key}",
            )
    try:
        total = Decimal(price["total"].strip())
    except Exception:
        _fail(
            "invalid_offer",
            f"{field}.price.total must be a decimal string such as '412.00'.",
            f"{field}.price.total",
        )
    if not total.is_finite():
        _fail(
            "invalid_offer",
            f"{field}.price.total must be a finite decimal amount.",
            f"{field}.price.total",
        )
    return price


def build_rail_offer(raw, field: str = "accepted_offers.rail") -> RailOffer:
    _mapping(raw, field)
    _require_keys(raw, RAIL_OFFER_KEYS, field, "invalid_offer")
    _number(raw, "provider_amount", field, "invalid_offer")
    _text(raw["provider_currency"], f"{field}.provider_currency")
    _datev(raw["service_date"], f"{field}.service_date")
    _instant(raw["departure_at"], f"{field}.departure_at")
    _instant(raw["arrival_at"], f"{field}.arrival_at")
    if raw.get("offer_expires_at") is not None:
        _instant(raw["offer_expires_at"], f"{field}.offer_expires_at")
    try:
        return RailOffer(**raw)
    except Exception as exc:
        _fail("invalid_offer", f"{field} is invalid: {exc}", field)


def build_flight_offer(raw, field: str = "accepted_offers.flight") -> FlightOffer:
    _mapping(raw, field)
    _require_keys(raw, FLIGHT_OFFER_KEYS, field, "invalid_offer")
    _price_block(raw, field)
    segments = raw.get("itineraries")
    if not isinstance(segments, list) or not segments:
        _fail("invalid_offer", f"{field}.itineraries must be a non-empty list of segments.", f"{field}.itineraries")
    for index, segment in enumerate(segments):
        label = f"{field}.itineraries.{index}"
        _mapping(segment, label)
        _require_keys(segment, SEGMENT_KEYS, label, "invalid_offer")
        _instant(segment["departure_at"], f"{label}.departure_at")
        _instant(segment["arrival_at"], f"{label}.arrival_at")
    if raw.get("offer_expires_at") is not None:
        _instant(raw["offer_expires_at"], f"{field}.offer_expires_at")
    try:
        return FlightOffer(**raw)
    except Exception as exc:
        _fail("invalid_offer", f"{field} is invalid: {exc}", field)


def build_lodging_offer(raw, field: str = "accepted_offers.lodging") -> LodgingOffer:
    _mapping(raw, field)
    _require_keys(raw, LODGING_OFFER_KEYS, field, "invalid_offer")
    _price_block(raw, field)
    _datev(raw["check_in_date"], f"{field}.check_in_date")
    _datev(raw["check_out_date"], f"{field}.check_out_date")
    if raw.get("offer_expires_at") is not None:
        _instant(raw["offer_expires_at"], f"{field}.offer_expires_at")
    return LodgingOffer(**raw)


def build_travellers(raw, field: str = "travellers") -> List[Traveller]:
    if not isinstance(raw, list):
        _fail("invalid_travellers", f"{field} must be a list of traveller objects.", field)
    rows: List[Traveller] = []
    for index, item in enumerate(raw):
        label = f"{field}.{index}"
        _mapping(item, label)
        _require_keys(item, ["first_name", "last_name"], label, "invalid_travellers")
        _text(item["first_name"], f"{label}.first_name")
        _text(item["last_name"], f"{label}.last_name")
        for key in ("date_of_birth", "passport_expiry_date"):
            if item.get(key) is not None:
                _datev(item[key], f"{label}.{key}")
        passport = item.get("passport")
        if passport is not None:
            _mapping(passport, f"{label}.passport")
            _require_keys(
                passport, ["number", "issuing_country", "expiry_date"], f"{label}.passport", "invalid_travellers"
            )
            _datev(passport["expiry_date"], f"{label}.passport.expiry_date")
        try:
            rows.append(Traveller(**item))
        except Exception as exc:
            _fail("invalid_travellers", f"{label} is invalid: {exc}", label)
    return rows


class BookingDeskTools:
    """Public BookingDesk tool surface (mixed into BookingDesk)."""

    @tool
    @_safe
    def register_booking_authorization(
        self,
        trip_case_reference: str,
        authorization_reference: str,
        member_reference: str,
        traveller_name: str,
        party_size: int,
        budget_usd: float,
        arrival_deadline: DateTimeStr,
        document_clearance: Dict[str, str],
        payment_method_reference: str,
        accepted_offers: Dict[str, Dict[str, Scalarish]],
        issued_at: DateTimeStr,
    ) -> dict:
        """Registers TripDesk's accepted-itinerary authorization for a trip case so the three accepted offers may be revalidated and purchased.

        Args:
            trip_case_reference: TripDesk trip case reference; the lookup key for every later read. A case may register a new authorization once every earlier one is consumed or withdrawn; only an issued one blocks a fresh handoff.
            authorization_reference: TripDesk-issued authorization identifier (AUTH-...); the purchase key.
            member_reference: TripDesk member identifier, copied unchanged.
            traveller_name: Lead traveller full name as supplied by TripDesk.
            party_size: Number of travellers the booking must cover; must be at least 1.
            budget_usd: Member budget in USD for rail plus flight plus lodging.
            arrival_deadline: Latest acceptable rail or flight arrival as an ISO date-time with offset, e.g. 2026-09-18T16:00:00-04:00.
            document_clearance: {passport_number, issuing_country, expiry_date (YYYY-MM-DD), checked_at (date-time), status}; status is cleared or not_cleared.
            payment_method_reference: MemberWallet saved-method token; the only chargeable method.
            accepted_offers: Object keyed rail, flight and lodging, each copied verbatim from the provider offer (rail needs provider_offer_id, provider_currency, provider_amount, trip_id, service_date, timetable_version, departure_at, arrival_at, fare_class, fare_rule_code; flight needs offer_id, price{currency,total}, fare_rule_code, fare_rule_version, itineraries; lodging needs offer_id, price{currency,total}, rate_plan_code, rate_plan_version, hotel_id, room_type_code, check_in_date, check_out_date).
            issued_at: Instant TripDesk issued the authorization; must not be later than the current clock.

        Returns:
            The registered authorization with status issued, usable_for_purchase, and an empty reservations summary; refusals return an error object and create nothing.
        """
        for value, field in (
            (trip_case_reference, "trip_case_reference"),
            (authorization_reference, "authorization_reference"),
            (member_reference, "member_reference"),
            (traveller_name, "traveller_name"),
            (payment_method_reference, "payment_method_reference"),
        ):
            _text(value, field)
        if not _is_int(party_size):
            _fail("invalid_party_size", "party_size must be an integer.", "party_size")
        if party_size < 1:
            _fail("invalid_party_size", "party_size must be at least 1.", "party_size")
        budget_usd = _finite_number(budget_usd, "budget_usd", "invalid_budget")
        if budget_usd < 0:
            _fail("invalid_budget", "budget_usd must be a finite, non-negative number.", "budget_usd")
        deadline = _instant(arrival_deadline, "arrival_deadline")
        issued = _instant(issued_at, "issued_at")
        if issued > self._now():
            _fail(
                "invalid_issued_at",
                f"issued_at {issued_at} is later than the current clock {self._now_str()}.",
                "issued_at",
            )
        clearance = _mapping(document_clearance, "document_clearance")
        _require_keys(
            clearance,
            ["passport_number", "issuing_country", "expiry_date", "checked_at", "status"],
            "document_clearance",
            "invalid_document_clearance",
        )
        _datev(clearance["expiry_date"], "document_clearance.expiry_date")
        _instant(clearance["checked_at"], "document_clearance.checked_at")
        if clearance["status"] not in ("cleared", "not_cleared"):
            _fail(
                "invalid_document_clearance",
                "document_clearance.status must be cleared or not_cleared.",
                "document_clearance.status",
            )
        offers = _mapping(accepted_offers, "accepted_offers")
        _require_keys(offers, ["rail", "flight", "lodging"], "accepted_offers", "invalid_offer")
        rail = build_rail_offer(offers["rail"], "accepted_offers.rail")
        flight = build_flight_offer(offers["flight"], "accepted_offers.flight")
        lodging = build_lodging_offer(offers["lodging"], "accepted_offers.lodging")
        if authorization_reference in self.config.authorizations:
            _fail(
                "authorization_exists",
                f"Authorization {authorization_reference} is already registered.",
                "authorization_reference",
            )
        for existing in self._auth_for_case(trip_case_reference):
            if existing.status == "issued":
                _fail(
                    "authorization_exists",
                    f"Trip case {trip_case_reference} already holds an issued authorization "
                    f"{existing.authorization_reference}; it must be consumed or withdrawn before a new "
                    "handoff can be registered.",
                    "trip_case_reference",
                )
        auth = BookingAuthorization(
            authorization_reference=authorization_reference,
            trip_case_reference=trip_case_reference,
            member_reference=member_reference,
            traveller_name=traveller_name,
            party_size=party_size,
            budget_usd=float(budget_usd),
            currency="USD",
            arrival_deadline=arrival_deadline,
            document_clearance=DocumentClearance(**clearance),
            payment_method_reference=payment_method_reference,
            accepted_offers=AcceptedOffers(rail=rail, flight=flight, lodging=lodging),
            issued_at=issued_at,
            registered_at=self._now_str(),
            status="issued",
        )
        self.config.authorizations[auth.authorization_reference] = auth
        return self._auth_public(auth)

    @tool
    @_safe
    def get_booking_authorization(
        self,
        authorization_reference: Optional[str] = None,
        trip_case_reference: Optional[str] = None,
    ) -> dict:
        """Resolves a registered authorization by authorization reference or by trip case reference and reports whether purchase is still possible.

        Args:
            authorization_reference: Exact TripDesk authorization identifier (AUTH-...).
            trip_case_reference: TripDesk case reference; resolves the case's most recent authorization, which is the trip leader's normal lookup.

        Returns:
            The authorization with its accepted offers, gate facts, usable_for_purchase, a per-component block with the live reservation reference and latest revalidation verdict, and history of earlier authorizations for the case.
        """
        if (authorization_reference is None) == (trip_case_reference is None):
            _fail(
                "invalid_lookup",
                "Supply exactly one of authorization_reference or trip_case_reference.",
                "authorization_reference",
            )
        if authorization_reference is not None:
            auth = self._require_auth(authorization_reference)
        else:
            _text(trip_case_reference, "trip_case_reference")
            auth = self._newest_auth(trip_case_reference)
            if auth is None:
                _fail(
                    "authorization_not_found",
                    f"No booking authorization is registered for trip case {trip_case_reference}.",
                    "trip_case_reference",
                )
        data = self._auth_public(auth)
        components = []
        for component in ("rail", "flight", "lodging"):
            offer_id = self._offer_id(auth, component)
            verdict = self._latest_revalidation(auth.authorization_reference, component, offer_id)
            live = self._live_for(auth.trip_case_reference, component, auth.authorization_reference)
            block = self._purchase_block(auth, component)
            components.append(
                {
                    "component": component,
                    "provider": PROVIDER_BY_COMPONENT[component],
                    "provider_offer_id": offer_id,
                    "reservation_reference": live.reservation_reference if live else None,
                    "latest_revalidation": (
                        {
                            "revalidation_reference": verdict.revalidation_reference,
                            "result": verdict.result,
                            "version_checked": verdict.version_checked,
                            "confirmed_total": verdict.confirmed_total,
                            "checked_at": verdict.checked_at,
                        }
                        if verdict is not None
                        else None
                    ),
                    "purchase_blocked_reason": block[1] if block else None,
                }
            )
        history = [
            {
                "authorization_reference": row.authorization_reference,
                "status": row.status,
                "issued_at": row.issued_at,
                "registered_at": row.registered_at,
                "withdrawn_at": row.withdrawn_at,
                "withdrawal_reason": row.withdrawal_reason,
            }
            for row in self._auth_for_case(auth.trip_case_reference)
            if row.authorization_reference != auth.authorization_reference
        ]
        data["components"] = components
        data["history"] = history
        return data

    @tool
    @_safe
    def list_booking_authorizations(
        self,
        trip_case_reference: Optional[str] = None,
        status: Optional[Literal["issued", "consumed", "withdrawn"]] = None,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """Lists registered authorizations newest first, optionally filtered by trip case and status.

        Args:
            trip_case_reference: Restrict to one TripDesk trip case.
            status: Restrict to issued, consumed or withdrawn.
            limit: Maximum rows to return; default 20, maximum 100.
            offset: Rows to skip; default 0.

        Returns:
            A page object with items, total, limit and offset; use an item's authorization_reference with the purchase tools.
        """
        if status is not None and status not in ("issued", "consumed", "withdrawn"):
            _fail(
                "invalid_status_filter",
                "status must be one of issued, consumed, withdrawn.",
                "status",
            )
        page_limit = 20 if limit is None else limit
        page_offset = 0 if offset is None else offset
        if not _is_int(page_limit) or page_limit < 1 or page_limit > 100:
            _fail("invalid_limit", "limit must be an integer between 1 and 100.", "limit")
        if not _is_int(page_offset) or page_offset < 0:
            _fail("invalid_offset", "offset must be a non-negative integer.", "offset")
        if trip_case_reference is not None:
            _text(trip_case_reference, "trip_case_reference")
        rows = list(self.config.authorizations.values())
        if trip_case_reference is not None:
            rows = [r for r in rows if r.trip_case_reference == trip_case_reference]
        if status is not None:
            rows = [r for r in rows if r.status == status]
        order = {ref: index for index, ref in enumerate(self.config.authorizations)}
        rows.sort(key=lambda r: order.get(r.authorization_reference, 0), reverse=True)
        window = rows[page_offset : page_offset + page_limit]
        items = [
            {
                "authorization_reference": r.authorization_reference,
                "trip_case_reference": r.trip_case_reference,
                "member_reference": r.member_reference,
                "status": r.status,
                "budget_usd": r.budget_usd,
                "issued_at": r.issued_at,
                "registered_at": r.registered_at,
                "consumed_at": r.consumed_at,
                "withdrawn_at": r.withdrawn_at,
            }
            for r in window
        ]
        return {"items": items, "total": len(rows), "limit": page_limit, "offset": page_offset}

    @tool
    @_safe
    def record_authorization_withdrawal(
        self,
        authorization_reference: str,
        withdrawn_at: DateTimeStr,
        reason: str,
    ) -> dict:
        """Records BookingDesk's copy of TripDesk voiding an unused authorization, after which no purchase or payment is possible.

        Args:
            authorization_reference: Authorization TripDesk voided (AUTH-...).
            withdrawn_at: Instant TripDesk recorded the void, as an ISO date-time with offset; must not be later than the current clock.
            reason: Reason TripDesk gave for withdrawing the authorization.

        Returns:
            The withdrawn authorization with usable_for_purchase false and its reservation summary; refusals return an error object and change nothing.
        """
        auth = self._require_auth(authorization_reference)
        _text(reason, "reason")
        moment = _instant(withdrawn_at, "withdrawn_at")
        if moment > self._now():
            _fail(
                "invalid_withdrawn_at",
                f"withdrawn_at {withdrawn_at} is later than the current clock {self._now_str()}.",
                "withdrawn_at",
            )
        if moment < parse_instant(auth.registered_at):
            _fail(
                "invalid_withdrawn_at",
                f"withdrawn_at {withdrawn_at} precedes the authorization's registration at "
                f"{auth.registered_at}.",
                "withdrawn_at",
            )
        if auth.status != "issued":
            _fail(
                "authorization_not_withdrawable",
                f"Authorization {auth.authorization_reference} is {auth.status}; only an issued authorization can be withdrawn.",
                "authorization_reference",
            )
        auth.status = "withdrawn"
        auth.withdrawn_at = withdrawn_at
        auth.withdrawal_reason = reason
        self.config.authorizations[auth.authorization_reference] = auth
        return self._auth_public(auth)

    # ------------------------------------------------------------------
    # revalidation and purchase
    # ------------------------------------------------------------------

    def _maybe_consume(self, auth: BookingAuthorization) -> None:
        if auth.status != "issued":
            return
        for component in ("rail", "flight", "lodging"):
            if self._live_for(auth.trip_case_reference, component, auth.authorization_reference) is None:
                return
        auth.status = "consumed"
        auth.consumed_at = self._now_str()
        self.config.authorizations[auth.authorization_reference] = auth

    @tool
    @_safe
    def record_offer_revalidation(
        self,
        authorization_reference: str,
        component: Literal["rail", "flight", "lodging"],
        provider_offer_id: str,
        result: Literal[
            "confirmed",
            "price_changed",
            "unavailable",
            "expired",
            "version_superseded",
            "withdrawn",
        ],
        confirmed_total: Optional[float] = None,
        confirmed_currency: Optional[str] = None,
        version_checked: Optional[str] = None,
        reasons: Optional[List[str]] = None,
    ) -> dict:
        """Stores the trip leader's copy of the owning provider's pre-purchase verdict for one offer; the latest verdict governs purchase.

        Args:
            authorization_reference: Authorization whose booking run or change the verdict belongs to (AUTH-...).
            component: rail, flight or lodging; selects the provider (RailFinder, AirOffers, StayFinder).
            provider_offer_id: Offer the provider answered for: the accepted offer id, or a replacement offer named on a change case.
            result: confirmed, price_changed, unavailable, expired, version_superseded or withdrawn; only confirmed permits purchase.
            confirmed_total: Total the provider confirmed, in confirmed_currency; required for confirmed and price_changed.
            confirmed_currency: Currency of confirmed_total, normally CAD.
            version_checked: Timetable version (rail), fare-rule version (flight) or rate-plan version (lodging) the provider confirmed.
            reasons: Provider reason strings for a non-confirmed verdict; empty when confirmed.

        Returns:
            The stored verdict with provider and match_registered_amount, which is false when the confirmed total differs from the accepted amount and the coordinator must re-accept.
        """
        auth = self._require_auth(authorization_reference)
        if auth.status == "withdrawn":
            _fail(
                "authorization_not_purchasable",
                f"Authorization {auth.authorization_reference} was withdrawn; no verdict can be recorded against it.",
                "authorization_reference",
            )
        if component not in PROVIDER_BY_COMPONENT:
            _fail("invalid_component", "component must be rail, flight or lodging.", "component")
        if result not in REVALIDATION_RESULTS:
            _fail(
                "invalid_result",
                f"result must be one of {', '.join(REVALIDATION_RESULTS)}.",
                "result",
            )
        _text(provider_offer_id, "provider_offer_id")
        accepted_id = self._offer_id(auth, component)
        authorized = provider_offer_id == accepted_id
        if not authorized:
            for case in self.config.change_cases.values():
                if case.trip_case_reference != auth.trip_case_reference:
                    continue
                if case.status not in ("open", "authorized"):
                    continue
                rail_id = case.replacement_rail_offer.provider_offer_id if case.replacement_rail_offer else None
                lodging_id = case.replacement_lodging_offer.offer_id if case.replacement_lodging_offer else None
                if component == "rail" and provider_offer_id == rail_id:
                    authorized = True
                if component == "lodging" and provider_offer_id == lodging_id:
                    authorized = True
        if not authorized:
            _fail(
                "offer_not_authorized",
                f"Offer {provider_offer_id} is not the accepted {component} offer on "
                f"{auth.authorization_reference} and is not a replacement on a live change case.",
                "provider_offer_id",
            )
        if result in ("confirmed", "price_changed"):
            if confirmed_total is None:
                _fail(
                    "invalid_confirmed_total",
                    f"confirmed_total is required when result is {result}.",
                    "confirmed_total",
                )
            confirmed_total = _finite_number(
                confirmed_total, "confirmed_total", "invalid_confirmed_total"
            )
        if confirmed_currency is not None:
            _text(confirmed_currency, "confirmed_currency")
        if version_checked is not None:
            _text(version_checked, "version_checked")
        reason_rows: List[str] = []
        if reasons is not None:
            if not isinstance(reasons, list) or any(not _is_str(r) for r in reasons):
                _fail("invalid_reasons", "reasons must be a list of strings.", "reasons")
            reason_rows = list(reasons)
        reference = self._alloc(
            "revalidation_seq", "RV-", 4, self.config.revalidations
        )
        verdict = OfferRevalidation(
            revalidation_reference=reference,
            authorization_reference=auth.authorization_reference,
            component=component,
            provider=PROVIDER_BY_COMPONENT[component],
            provider_offer_id=provider_offer_id,
            checked_at=self._now_str(),
            result=result,
            confirmed_total=float(confirmed_total) if confirmed_total is not None else None,
            confirmed_currency=confirmed_currency,
            version_checked=version_checked,
            reasons=reason_rows,
        )
        self.config.revalidations[reference] = verdict
        data = verdict.model_dump()
        data["match_registered_amount"] = (
            confirmed_total is not None
            and _money(float(confirmed_total)) == self._offer_amount(auth, component)
            if authorized
            else None
        )
        return data

    @tool
    @_safe
    def create_reservation(
        self,
        authorization_reference: str,
        component: Literal["rail", "flight", "lodging"],
        provider_offer_id: str,
        travellers: List[Dict[str, Scalarish]],
        cabin: Optional[str] = None,
        ticketing_option: Optional[str] = None,
    ) -> dict:
        """Executes one component purchase for an accepted offer and stores the reservation in pending_payment.

        Args:
            authorization_reference: Authorization permitting the purchase (AUTH-...); it fixes the purchasable offers, budget, deadline and passport gate.
            component: rail, flight or lodging; each accepted component may be reserved once per authorization.
            provider_offer_id: Must equal the authorization's accepted offer id for that component.
            travellers: Exactly party_size travellers as [{first_name, last_name, date_of_birth, email, phone, passport:{number, issuing_country, expiry_date}}]; the passport block is mandatory for rail and flight.
            cabin: Flight only: ECONOMY, PREMIUM_ECONOMY or BUSINESS; defaults to the offer's cabin or ECONOMY. Ignored otherwise.
            ticketing_option: Flight only: DELAY_TO_TICKETING_DATE or INSTANT; INSTANT is required when the offer requires instant ticketing. Ignored otherwise.

        Returns:
            The reservation with its provider order reference, associated records, CAD amount, 0.73 USD conversion, stored fare terms and status pending_payment; pay it with request_payment.
        """
        auth = self._require_auth(authorization_reference)
        if component not in PROVIDER_BY_COMPONENT:
            _fail("invalid_component", "component must be rail, flight or lodging.", "component")
        _text(provider_offer_id, "provider_offer_id")
        if provider_offer_id != self._offer_id(auth, component):
            _fail(
                "offer_not_authorized",
                f"Offer {provider_offer_id} is not the accepted {component} offer "
                f"({self._offer_id(auth, component)}) on {auth.authorization_reference}.",
                "provider_offer_id",
            )
        block = self._purchase_block(auth, component)
        if block is not None:
            _fail(block[0], block[1], "provider_offer_id")
        people = build_travellers(travellers)
        if len(people) != auth.party_size:
            _fail(
                "traveller_count_mismatch",
                f"The authorization covers {auth.party_size} traveller(s) but {len(people)} were supplied.",
                "travellers",
            )
        if component in ("rail", "flight"):
            for index, person in enumerate(people):
                if person.passport is None:
                    _fail(
                        "passport_required",
                        f"travellers.{index}.passport is required for {component} on a cross-border trip.",
                        f"travellers.{index}.passport",
                    )
        amount = self._offer_amount(auth, component)
        currency = self._offer_currency(auth, component)
        usd = to_usd(amount)
        projected = _money(self._travel_total(auth.trip_case_reference) + usd)
        if projected > _money(auth.budget_usd):
            shortfall = _money(projected - _money(auth.budget_usd))
            _fail(
                "budget_exceeded",
                f"Live travel totals would be {projected:.2f} USD against a budget of "
                f"{_money(auth.budget_usd):.2f} USD (shortfall {shortfall:.2f} USD).",
                "provider_offer_id",
            )
        if component in ("rail", "flight"):
            arrival = self._offer_arrival(auth, component)
            if arrival is None:
                _fail(
                    "arrival_deadline_missed",
                    f"The accepted {component} offer has no arrival instant to compare with the deadline.",
                    "provider_offer_id",
                )
            deadline = parse_instant(auth.arrival_deadline)
            if parse_instant(arrival) > deadline:
                _fail(
                    "arrival_deadline_missed",
                    f"The accepted {component} offer arrives {arrival}, after the {auth.arrival_deadline} deadline.",
                    "provider_offer_id",
                )
        service: ServiceDetail
        terms: FareTerms
        if component == "rail":
            offer = auth.accepted_offers.rail
            service = ServiceDetail(
                trip_id=offer.trip_id,
                service_date=offer.service_date,
                timetable_version=offer.timetable_version,
                departure_at=offer.departure_at,
                arrival_at=offer.arrival_at,
                fare_class=offer.fare_class,
            )
            terms = FareTerms(
                fare_rule_code=offer.fare_rule_code,
                refundable=offer.refundable,
                free_cancellation_hours_before_departure=offer.free_cancellation_hours_before_departure,
                refund_percent_before_window=offer.refund_percent_before_window,
                refund_percent_inside_window=offer.refund_percent_inside_window,
                free_cancellation_deadline=offer.free_cancellation_deadline,
            )
        elif component == "flight":
            offer = auth.accepted_offers.flight
            chosen_cabin = cabin if cabin is not None else (offer.cabin or "ECONOMY")
            if chosen_cabin not in ("ECONOMY", "PREMIUM_ECONOMY", "BUSINESS"):
                _fail(
                    "invalid_cabin",
                    "cabin must be ECONOMY, PREMIUM_ECONOMY or BUSINESS.",
                    "cabin",
                )
            option = ticketing_option
            if offer.instant_ticketing_required:
                if option is not None and option != "INSTANT":
                    _fail(
                        "invalid_ticketing_option",
                        "This offer requires instant ticketing; ticketing_option must be INSTANT.",
                        "ticketing_option",
                    )
                option = "INSTANT"
            if option is not None and option not in ("DELAY_TO_TICKETING_DATE", "INSTANT"):
                _fail(
                    "invalid_ticketing_option",
                    "ticketing_option must be DELAY_TO_TICKETING_DATE or INSTANT.",
                    "ticketing_option",
                )
            service = ServiceDetail(
                segments=[FlightSegment(**s.model_dump()) for s in offer.itineraries],
                cabin=chosen_cabin,
            )
            terms = FareTerms(
                fare_rule_code=offer.fare_rule_code,
                fare_rule_version=offer.fare_rule_version,
                refundable=offer.refundable,
                refund_penalty_amount=offer.refund_penalty_amount,
                free_cancellation_hours_before_departure=offer.free_cancellation_hours_before_departure,
                penalty_applies_inside_hours=offer.penalty_applies_inside_hours,
            )
        else:
            offer = auth.accepted_offers.lodging
            service = ServiceDetail(
                hotel_id=offer.hotel_id,
                room_type_code=offer.room_type_code,
                check_in_date=offer.check_in_date,
                check_out_date=offer.check_out_date,
                rooms=offer.rooms,
            )
            terms = FareTerms(
                rate_plan_code=offer.rate_plan_code,
                rate_plan_version=offer.rate_plan_version,
                refundable=offer.refundable,
                cancellation_penalty_amount=offer.cancellation_penalty_amount,
                free_cancellation_hours_before_check_in=offer.free_cancellation_hours_before_check_in,
                penalty_applies_inside_window=offer.penalty_applies_inside_window,
                free_cancellation_deadline=offer.free_cancellation_deadline,
            )
        reference, seq = self._alloc_reservation(component)
        reservation = Reservation(
            reservation_reference=reference,
            component=component,
            trip_case_reference=auth.trip_case_reference,
            authorization_reference=auth.authorization_reference,
            provider=PROVIDER_BY_COMPONENT[component],
            provider_offer_id=provider_offer_id,
            provider_order_reference=self._provider_order_reference(component, seq),
            associated_records=self._associated_records(component, seq),
            travellers=people,
            service=service,
            provider_amount=amount,
            provider_currency=currency,
            conversion=Conversion(usd_amount=usd),
            fare_terms=terms,
            status="pending_payment",
            revision=1,
            created_at=self._now_str(),
            updated_at=self._now_str(),
        )
        self.config.reservations[reference] = reservation
        self._maybe_consume(auth)
        return reservation.model_dump()

    # ------------------------------------------------------------------
    # payment
    # ------------------------------------------------------------------

    def _open_requests(self) -> List[PaymentRequest]:
        return [r for r in self.config.payment_requests.values() if r.status == "requested"]

    @tool
    @_safe
    def request_payment(
        self,
        authorization_reference: str,
        reservation_references: List[str],
        method_reference: str,
        amount_usd: float,
    ) -> dict:
        """Asks MemberWallet to authorize the saved method for the USD amount of the listed pending reservations.

        Args:
            authorization_reference: Authorization the payment runs under (AUTH-...); it fixes the only chargeable method.
            reservation_references: Reservations to charge in one request, each in pending_payment and not already in an open request.
            method_reference: Saved method token; must equal the authorization's payment_method_reference.
            amount_usd: USD total to authorize; must equal the sum of the covered reservations' USD amounts to the cent.

        Returns:
            The payment request with status requested and its request_reference, which record_wallet_result answers with the wallet's decision.
        """
        auth = self._require_auth(authorization_reference)
        if auth.status == "withdrawn":
            _fail(
                "authorization_not_purchasable",
                f"Authorization {auth.authorization_reference} was withdrawn; no payment may be requested.",
                "authorization_reference",
            )
        _text(method_reference, "method_reference")
        if method_reference != auth.payment_method_reference:
            _fail(
                "payment_method_not_authorized",
                f"Method {method_reference!r} is not the method authorized on {auth.authorization_reference} "
                f"({auth.payment_method_reference}); a different method needs a new TripDesk authorization.",
                "method_reference",
            )
        if not isinstance(reservation_references, list) or not reservation_references:
            _fail(
                "invalid_reservation_references",
                "reservation_references must be a non-empty list of reservation references.",
                "reservation_references",
            )
        if any(not _is_str(r) for r in reservation_references):
            _fail(
                "invalid_reservation_references",
                "reservation_references must contain strings only.",
                "reservation_references",
            )
        if len(set(reservation_references)) != len(reservation_references):
            _fail(
                "duplicate_reservation_reference",
                "Each reservation may appear only once in a payment request.",
                "reservation_references",
            )
        amount_usd = _finite_number(amount_usd, "amount_usd")
        open_refs = set()
        for req in self._open_requests():
            open_refs.update(req.reservation_references)
        covered: List[Reservation] = []
        total = Decimal("0")
        for reference in reservation_references:
            row = self.config.reservations.get(reference)
            if row is None:
                _fail(
                    "reservation_not_found",
                    f"No reservation {reference!r} exists.",
                    "reservation_references",
                )
            if row.authorization_reference != auth.authorization_reference:
                _fail(
                    "reservation_not_in_authorization",
                    f"Reservation {reference} was purchased under {row.authorization_reference}, not "
                    f"{auth.authorization_reference}.",
                    "reservation_references",
                )
            if row.status != "pending_payment":
                _fail(
                    "reservation_not_payable",
                    f"Reservation {reference} is {row.status}; only pending_payment reservations can be charged.",
                    "reservation_references",
                )
            if reference in open_refs:
                _fail(
                    "reservation_not_payable",
                    f"Reservation {reference} already sits in an open payment request.",
                    "reservation_references",
                )
            covered.append(row)
            total += Decimal(str(row.conversion.usd_amount))
        expected = _money(float(total))
        if _money(float(amount_usd)) != expected:
            _fail(
                "amount_mismatch",
                f"amount_usd {_money(float(amount_usd)):.2f} does not equal the covered reservations' total of "
                f"{expected:.2f} USD.",
                "amount_usd",
            )
        reference = self._alloc(
            "payment_request_seq", "PR-", 4, self.config.payment_requests
        )
        request = PaymentRequest(
            request_reference=reference,
            kind="charge",
            authorization_reference=auth.authorization_reference,
            trip_case_reference=auth.trip_case_reference,
            reservation_references=list(reservation_references),
            method_reference=method_reference,
            amount_usd=expected,
            requested_at=self._now_str(),
            status="requested",
        )
        self.config.payment_requests[reference] = request
        for row in covered:
            row.payment_status = "requested"
            row.updated_at = self._now_str()
            self.config.reservations[row.reservation_reference] = row
        return request.model_dump()

    @tool
    @_safe
    def record_wallet_result(
        self,
        request_reference: str,
        status: Literal["authorized", "declined"],
        payment_reference: Optional[str] = None,
        amount_authorized_usd: Optional[float] = None,
        decline_reason: Optional[str] = None,
    ) -> dict:
        """Records MemberWallet's answer for a charge request and applies it to the covered reservations; only this confirms a reservation.

        Args:
            request_reference: Charge request returned by request_payment (PR-...).
            status: MemberWallet's answer, authorized or declined.
            payment_reference: MemberWallet payment reference; required when authorized.
            amount_authorized_usd: Amount the wallet authorized; required when authorized, must be a finite number and must equal the requested amount.
            decline_reason: Wallet's reason; required when declined, after which the covered reservations must be cancelled.

        Returns:
            The answered request with the resulting per-reservation statuses and the authorization status; a declined answer leaves reservations pending_payment.
        """
        _text(request_reference, "request_reference")
        request = self.config.payment_requests.get(request_reference)
        if request is None:
            _fail(
                "request_not_found",
                f"No payment request {request_reference!r} exists.",
                "request_reference",
            )
        if request.kind != "charge" or request.status != "requested":
            _fail(
                "request_not_open",
                f"Payment request {request_reference} is {request.kind} with status {request.status} and cannot be answered again.",
                "request_reference",
            )
        if status not in ("authorized", "declined"):
            _fail("invalid_status", "status must be authorized or declined.", "status")
        if amount_authorized_usd is not None:
            _finite_decimal(
                amount_authorized_usd, "amount_authorized_usd", "invalid_amount_authorized"
            )
        covered = [self.config.reservations.get(r) for r in request.reservation_references]
        for reference, row in zip(request.reservation_references, covered):
            if row is None:
                _fail(
                    "reservation_not_found",
                    f"Request {request_reference} covers unknown reservation {reference}.",
                    "request_reference",
                )
        if status == "authorized":
            if payment_reference is None or not _is_str(payment_reference):
                _fail(
                    "invalid_payment_reference",
                    "payment_reference is required when status is authorized.",
                    "payment_reference",
                )
            if amount_authorized_usd is None:
                _fail(
                    "invalid_amount_authorized",
                    "amount_authorized_usd is required when status is authorized.",
                    "amount_authorized_usd",
                )
            authorized_cents = _usd_decimal(
                amount_authorized_usd, "amount_authorized_usd", "invalid_amount_authorized"
            )
            requested_cents = _usd_decimal(request.amount_usd, "amount_usd")
            if authorized_cents != requested_cents:
                _fail(
                    "amount_mismatch",
                    f"amount_authorized_usd {authorized_cents} does not equal the "
                    f"requested amount {requested_cents} USD.",
                    "amount_authorized_usd",
                )
        else:
            if decline_reason is None or not _is_str(decline_reason) or not decline_reason.strip():
                _fail(
                    "invalid_decline_reason",
                    "decline_reason is required when status is declined.",
                    "decline_reason",
                )
        request.status = status
        request.answered_at = self._now_str()
        if status == "authorized":
            request.payment_reference = payment_reference
            request.amount_authorized_usd = float(authorized_cents)
        else:
            request.decline_reason = decline_reason
        self.config.payment_requests[request_reference] = request
        for row in covered:
            if status == "authorized":
                row.status = "confirmed"
                row.payment_reference = payment_reference
                row.payment_status = "authorized"
            else:
                row.payment_status = "declined"
            row.updated_at = self._now_str()
            self.config.reservations[row.reservation_reference] = row
        auth = self.config.authorizations.get(request.authorization_reference)
        if status == "authorized" and auth is not None:
            self._maybe_consume(auth)
        data = request.model_dump()
        data["reservations"] = [
            {
                "reservation_reference": row.reservation_reference,
                "status": row.status,
                "payment_status": row.payment_status,
            }
            for row in covered
        ]
        data["authorization_status"] = auth.status if auth is not None else None
        return data

    # ------------------------------------------------------------------
    # readback
    # ------------------------------------------------------------------

    @tool
    @_safe
    def get_reservation(self, reservation_reference: str) -> dict:
        """Returns one reservation in full: provider order, service, amounts, fare terms, revision chain, corrections, payment and refund state.

        Args:
            reservation_reference: BookingDesk reference returned by create_reservation or a rebooking tool (BK-RAIL-0001 and similar).

        Returns:
            The complete stored record plus computed usd_amount, refund_due_usd under the stored fare terms and open_change_reference when a change case is open.
        """
        _text(reservation_reference, "reservation_reference")
        row = self.config.reservations.get(reservation_reference)
        if row is None:
            _fail(
                "reservation_not_found",
                f"No reservation {reservation_reference} exists.",
                "reservation_reference",
            )
        return self._reservation_full(row)

    @tool
    @_safe
    def list_reservations(
        self,
        trip_case_reference: Optional[str] = None,
        component: Optional[Literal["rail", "flight", "lodging"]] = None,
        status: Optional[
            Literal["pending_payment", "confirmed", "change_pending", "replaced", "cancelled"]
        ] = None,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """Lists reservations newest first, optionally filtered by trip case, component and status, including superseded and cancelled revisions.

        Args:
            trip_case_reference: Restrict to one TripDesk case.
            component: Restrict to rail, flight or lodging.
            status: Restrict to pending_payment, confirmed, change_pending, replaced or cancelled.
            limit: Maximum rows to return; default 20, maximum 100.
            offset: Rows to skip; default 0.

        Returns:
            A page object with items (reference, component, status, provider, USD amount, revision chain and change reference), total, limit and offset.
        """
        if component is not None and component not in PROVIDER_BY_COMPONENT:
            _fail("invalid_component", "component must be rail, flight or lodging.", "component")
        if status is not None and status not in RESERVATION_STATUSES:
            _fail(
                "invalid_status_filter",
                f"status must be one of {', '.join(RESERVATION_STATUSES)}.",
                "status",
            )
        if trip_case_reference is not None:
            _text(trip_case_reference, "trip_case_reference")
        page_limit = 20 if limit is None else limit
        page_offset = 0 if offset is None else offset
        if not _is_int(page_limit) or page_limit < 1 or page_limit > 100:
            _fail("invalid_limit", "limit must be an integer between 1 and 100.", "limit")
        if not _is_int(page_offset) or page_offset < 0:
            _fail("invalid_offset", "offset must be a non-negative integer.", "offset")
        rows = list(self.config.reservations.values())
        if trip_case_reference is not None:
            rows = [r for r in rows if r.trip_case_reference == trip_case_reference]
        if component is not None:
            rows = [r for r in rows if r.component == component]
        if status is not None:
            rows = [r for r in rows if r.status == status]
        rows.sort(key=lambda r: (r.created_at, r.reservation_reference), reverse=True)
        window = rows[page_offset : page_offset + page_limit]
        return {
            "items": [self._reservation_brief(r) for r in window],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    @_safe
    def get_booking_summary(
        self,
        trip_case_reference: Optional[str] = None,
        authorization_reference: Optional[str] = None,
    ) -> dict:
        """Summarizes a trip case for TripDesk: per-component reservation references, USD amounts, payment and refund state, totals and overall state.

        Args:
            trip_case_reference: TripDesk case to summarize; the key TripDesk uses when mirroring the booking result.
            authorization_reference: Authorization to summarize when the case reference is not to hand.

        Returns:
            Live components with provider order references and USD amounts, travel_total_usd, remaining_budget_usd, overall_state, history of replaced or cancelled revisions and any change cases.
        """
        if (trip_case_reference is None) == (authorization_reference is None):
            _fail(
                "invalid_lookup",
                "Supply exactly one of trip_case_reference or authorization_reference.",
                "trip_case_reference",
            )
        if authorization_reference is not None:
            auth = self._require_auth(authorization_reference)
            case_ref = auth.trip_case_reference
        else:
            _text(trip_case_reference, "trip_case_reference")
            auth = self._newest_auth(trip_case_reference)
            case_ref = trip_case_reference
            if auth is None and not any(
                r.trip_case_reference == case_ref for r in self.config.reservations.values()
            ):
                _fail(
                    "trip_case_not_found",
                    f"No booking records exist for trip case {case_ref}.",
                    "trip_case_reference",
                )
        live = self._live_reservations(case_ref)
        history = [
            {
                "reservation_reference": r.reservation_reference,
                "component": r.component,
                "status": r.status,
                "revision": r.revision,
                "superseded_by": r.superseded_by,
                "usd_amount": r.conversion.usd_amount,
                "refund_due_usd": r.cancellation.refund_due_usd if r.cancellation else None,
                "cancellation_reason": r.cancellation.reason if r.cancellation else None,
            }
            for r in self.config.reservations.values()
            if r.trip_case_reference == case_ref and r.status in ("replaced", "cancelled")
        ]
        live.sort(key=lambda r: ("rail", "flight", "lodging").index(r.component))
        components = []
        for row in live:
            components.append(
                {
                    "component": row.component,
                    "reservation_reference": row.reservation_reference,
                    "provider": row.provider,
                    "provider_order_reference": row.provider_order_reference,
                    "status": row.status,
                    "provider_amount": row.provider_amount,
                    "provider_currency": row.provider_currency,
                    "usd_amount": row.conversion.usd_amount,
                    "payment_reference": row.payment_reference,
                    "payment_status": row.payment_status,
                    "refund_due_usd": row.cancellation.refund_due_usd if row.cancellation else None,
                    "open_change_reference": self._open_change_for(row.reservation_reference),
                }
            )
        travel_total = _money(sum(Decimal(str(r.conversion.usd_amount)) for r in live)) if live else 0.0
        budget = _money(auth.budget_usd) if auth is not None else None
        statuses = {r.component: r.status for r in live}
        rail_cancelled = any(
            r.trip_case_reference == case_ref
            and r.component == "rail"
            and r.status == "cancelled"
            for r in self.config.reservations.values()
        ) and "rail" not in statuses
        if not live:
            overall = "not_booked"
        elif "pending_payment" in statuses.values():
            overall = "awaiting_payment"
        elif "change_pending" in statuses.values():
            overall = "change_pending"
        elif rail_cancelled:
            overall = "cancelled"
        elif all(statuses.get(c) == "confirmed" for c in ("rail", "flight", "lodging")):
            overall = "confirmed"
        else:
            overall = "awaiting_payment"
        change_rows = [
            self._change_public(c)
            for c in self.config.change_cases.values()
            if c.trip_case_reference == case_ref
        ]
        change_rows.sort(key=lambda c: c["change_reference"], reverse=True)
        return {
            "trip_case_reference": case_ref,
            "authorization_reference": auth.authorization_reference if auth is not None else None,
            "currency": "USD",
            "budget_usd": budget,
            "travel_total_usd": travel_total,
            "remaining_budget_usd": _money(budget - travel_total) if budget is not None else None,
            "overall_state": overall,
            "arrival_deadline": auth.arrival_deadline if auth is not None else None,
            "payment_method_reference": auth.payment_method_reference if auth is not None else None,
            "components": components,
            "history": history,
            "change_cases": change_rows,
        }

    # ------------------------------------------------------------------
    # corrections
    # ------------------------------------------------------------------

    @tool
    @_safe
    def correct_reservation(
        self,
        reservation_reference: str,
        changes: Dict[str, Optional[str]],
        reason: str,
    ) -> dict:
        """Appends a reasoned revision to a reservation's transcription fields without changing its service, price or status.

        Args:
            reservation_reference: Reservation to correct (BK-...).
            changes: Allowed keys are travellers.<index>.email, travellers.<index>.phone, travellers.<index>.passport.number, travellers.<index>.passport.issuing_country, travellers.<index>.passport.expiry_date, provider_order_reference and notes; any other key is refused.
            reason: Why the correction is made; stored on the appended revision and readable later.

        Returns:
            The reservation with its full correction history and updated_at; refusals leave the record untouched.
        """
        _text(reservation_reference, "reservation_reference")
        row = self.config.reservations.get(reservation_reference)
        if row is None:
            _fail(
                "reservation_not_found",
                f"No reservation {reservation_reference} exists.",
                "reservation_reference",
            )
        if row.status in ("cancelled", "replaced"):
            _fail(
                "reservation_not_correctable",
                f"Reservation {reservation_reference} is {row.status} and can no longer be corrected.",
                "reservation_reference",
            )
        if not isinstance(changes, dict) or not changes:
            _fail("invalid_changes", "changes must be a non-empty object.", "changes")
        _text(reason, "reason")
        if not reason.strip():
            _fail("invalid_reason", "reason must not be blank.", "reason")
        prepared: List[tuple] = []
        for key, value in changes.items():
            if not _is_str(key):
                _fail("invalid_changes", "change keys must be strings.", "changes")
            parts = key.split(".")
            if key == "notes":
                if value is not None and not _is_str(value):
                    _fail("invalid_changes", "notes must be a string.", "changes.notes")
                prepared.append((key, row.notes, value))
                continue
            if key == "provider_order_reference":
                if not _is_str(value) or not value.strip():
                    _fail(
                        "invalid_changes",
                        "provider_order_reference must be a non-blank string.",
                        "changes.provider_order_reference",
                    )
                prepared.append((key, row.provider_order_reference, value))
                continue
            if len(parts) >= 3 and parts[0] == "travellers":
                if not parts[1].isdigit():
                    _fail(
                        "invalid_changes",
                        f"{key} must index a traveller, for example travellers.0.email.",
                        f"changes.{key}",
                    )
                index = int(parts[1])
                if index >= len(row.travellers):
                    _fail(
                        "invalid_changes",
                        f"{key} refers to traveller {index} but the reservation holds {len(row.travellers)}.",
                        f"changes.{key}",
                    )
                person = row.travellers[index]
                attribute = ".".join(parts[2:])
                if attribute == "email":
                    if value is not None and not _is_str(value):
                        _fail("invalid_changes", f"{key} must be a string.", f"changes.{key}")
                    prepared.append((key, person.email, value))
                elif attribute == "phone":
                    if value is not None and not _is_str(value):
                        _fail("invalid_changes", f"{key} must be a string.", f"changes.{key}")
                    prepared.append((key, person.phone, value))
                elif attribute in (
                    "passport.number",
                    "passport.issuing_country",
                    "passport.expiry_date",
                ):
                    if person.passport is None:
                        _fail(
                            "invalid_changes",
                            f"{key} cannot be corrected because traveller {index} has no passport on this reservation.",
                            f"changes.{key}",
                        )
                    if attribute == "passport.expiry_date":
                        _datev(value, f"changes.{key}")
                        prepared.append((key, person.passport.expiry_date, value))
                    else:
                        if not _is_str(value) or not value.strip():
                            _fail(
                                "invalid_changes",
                                f"{key} must be a non-blank string.",
                                f"changes.{key}",
                            )
                        current = (
                            person.passport.number
                            if attribute == "passport.number"
                            else person.passport.issuing_country
                        )
                        prepared.append((key, current, value))
                else:
                    _fail(
                        "field_not_correctable",
                        f"{key} cannot be corrected; only traveller contact details, supplied passport fields, "
                        "provider_order_reference and notes are transcription fields.",
                        f"changes.{key}",
                    )
                continue
            _fail(
                "field_not_correctable",
                f"{key} cannot be corrected; a mis-recorded service, amount or status needs the change or "
                "cancellation path.",
                f"changes.{key}",
            )
        updated = row.model_copy(deep=True)
        for key, _previous, value in prepared:
            parts = key.split(".")
            if key == "notes":
                updated.notes = value
            elif key == "provider_order_reference":
                updated.provider_order_reference = value
            else:
                person = updated.travellers[int(parts[1])]
                attribute = ".".join(parts[2:])
                if attribute == "email":
                    person.email = value
                elif attribute == "phone":
                    person.phone = value
                elif attribute == "passport.number":
                    person.passport.number = value
                elif attribute == "passport.issuing_country":
                    person.passport.issuing_country = value
                else:
                    person.passport.expiry_date = value
        stamp = self._now_str()
        updated.corrections = list(updated.corrections) + [
            Correction(
                corrected_at=stamp,
                reason=reason,
                changed_fields=[
                    ChangedField(field=key, previous=None if prev is None else str(prev), current=None if cur is None else str(cur))
                    for key, prev, cur in prepared
                ],
            )
        ]
        updated.updated_at = stamp
        self.config.reservations[reservation_reference] = updated
        return self._reservation_full(updated)

    # ------------------------------------------------------------------
    # cancellation and refunds
    # ------------------------------------------------------------------

    def _raise_refund(self, row: Reservation, amount_usd: float) -> PaymentRequest:
        auth = self.config.authorizations.get(row.authorization_reference)
        method = auth.payment_method_reference if auth is not None else "unknown"
        reference = self._alloc("payment_request_seq", "PR-", 4, self.config.payment_requests)
        request = PaymentRequest(
            request_reference=reference,
            kind="refund",
            authorization_reference=row.authorization_reference,
            trip_case_reference=row.trip_case_reference,
            reservation_references=[row.reservation_reference],
            method_reference=method,
            amount_usd=_money(amount_usd),
            requested_at=self._now_str(),
            status="refund_requested",
        )
        self.config.payment_requests[reference] = request
        return request

    def _cancel_row(self, row: Reservation, reason: str) -> tuple:
        amount, rule = self._refund_for(row, self._now())
        stamp = self._now_str()
        row.status = "cancelled"
        row.cancellation = Cancellation(
            cancelled_at=stamp,
            reason=reason,
            fare_rule_applied=rule,
            refund_due_usd=_money(amount),
            refund_reference=None,
        )
        row.updated_at = stamp
        refund_request = None
        if amount > 0:
            refund_request = self._raise_refund(row, amount)
            row.payment_status = "refund_requested"
        self.config.reservations[row.reservation_reference] = row
        return row, refund_request

    @tool
    @_safe
    def cancel_reservation(self, reservation_reference: str, reason: str) -> dict:
        """Cancels one component with its provider, applies the stored fare or rate rule and raises the refund MemberWallet will pay.

        Args:
            reservation_reference: Reservation to cancel (BK-...), normally a live component of a trip case.
            reason: Why the component is cancelled; stored on the cancellation record.

        Returns:
            The cancelled reservation with its cancellation block (fare rule applied and refund_due_usd) and refund_request_reference; a non-refundable or unpaid reservation yields a zero refund without error.
        """
        _text(reservation_reference, "reservation_reference")
        _text(reason, "reason")
        if not reason.strip():
            _fail("invalid_reason", "reason must not be blank.", "reason")
        row = self.config.reservations.get(reservation_reference)
        if row is None:
            _fail(
                "reservation_not_found",
                f"No reservation {reservation_reference} exists.",
                "reservation_reference",
            )
        if row.status == "cancelled":
            _fail(
                "already_cancelled",
                f"Reservation {reservation_reference} is already cancelled.",
                "reservation_reference",
            )
        if row.status == "replaced":
            _fail(
                "reservation_replaced",
                f"Reservation {reservation_reference} was replaced by {row.superseded_by}; cancel the successor instead.",
                "reservation_reference",
            )
        cancelled, refund_request = self._cancel_row(row, reason)
        data = {
            "reservation_reference": cancelled.reservation_reference,
            "component": cancelled.component,
            "status": cancelled.status,
            "provider_order_reference": cancelled.provider_order_reference,
            "provider_amount": cancelled.provider_amount,
            "provider_currency": cancelled.provider_currency,
            "conversion": cancelled.conversion.model_dump(),
            "payment_reference": cancelled.payment_reference,
            "payment_status": cancelled.payment_status,
            "cancellation": cancelled.cancellation.model_dump(),
            "refund_request_reference": (
                refund_request.request_reference if refund_request is not None else None
            ),
            "superseded_by": cancelled.superseded_by,
            "updated_at": cancelled.updated_at,
        }
        return data

    @tool
    @_safe
    def record_refund_result(
        self,
        request_reference: str,
        status: Literal["refunded", "refund_failed"],
        refund_reference: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> dict:
        """Records MemberWallet's answer for a refund request, closing the money side of a cancelled or replaced reservation.

        Args:
            request_reference: Refund request reference (PR-...) raised by a cancellation or a downward rebooking.
            status: MemberWallet's answer, refunded or refund_failed.
            refund_reference: MemberWallet refund reference; required when refunded.
            reason: Wallet's failure reason; required when refund_failed, after which the reservation stays refund_requested.

        Returns:
            The answered refund request with the affected reservation statuses; a failure leaves the refund visible as outstanding.
        """
        _text(request_reference, "request_reference")
        request = self.config.payment_requests.get(request_reference)
        if request is None:
            _fail(
                "request_not_found",
                f"No payment request {request_reference!r} exists.",
                "request_reference",
            )
        if request.kind != "refund" or request.status != "refund_requested":
            _fail(
                "request_not_open",
                f"Payment request {request_reference} is not awaiting a refund answer.",
                "request_reference",
            )
        if status not in ("refunded", "refund_failed"):
            _fail("invalid_status", "status must be refunded or refund_failed.", "status")
        if status == "refunded":
            if refund_reference is None or not _is_str(refund_reference):
                _fail(
                    "invalid_refund_reference",
                    "refund_reference is required when status is refunded.",
                    "refund_reference",
                )
        else:
            if reason is None or not _is_str(reason) or not reason.strip():
                _fail(
                    "invalid_reason",
                    "reason is required when status is refund_failed.",
                    "reason",
                )
        request.status = status
        request.answered_at = self._now_str()
        if status == "refunded":
            request.refund_reference = refund_reference
        else:
            request.decline_reason = reason
        self.config.payment_requests[request_reference] = request
        affected = []
        for reference in request.reservation_references:
            row = self.config.reservations.get(reference)
            if row is None:
                continue
            if status == "refunded":
                row.payment_status = "refunded"
                if row.cancellation is not None:
                    row.cancellation.refund_reference = refund_reference
            row.updated_at = self._now_str()
            self.config.reservations[reference] = row
            affected.append(
                {
                    "reservation_reference": row.reservation_reference,
                    "status": row.status,
                    "payment_status": row.payment_status,
                }
            )
        data = request.model_dump()
        data["reservations"] = affected
        return data

    # ------------------------------------------------------------------
    # schedule changes
    # ------------------------------------------------------------------

    def _require_change(self, reference) -> ScheduleChangeCase:
        if not _is_str(reference):
            _fail("invalid_argument", "change_reference must be a string.", "change_reference")
        case = self.config.change_cases.get(reference)
        if case is None:
            _fail(
                "change_not_found",
                f"No schedule-change case {reference!r} exists.",
                "change_reference",
            )
        return case

    @tool
    @_safe
    def record_schedule_change(
        self,
        trip_case_reference: str,
        notice_id: str,
        trip_id: str,
        service_date: DateStr,
        previous_timetable_version: str,
        new_timetable_version: str,
        schedule_relationship: Literal[
            "SCHEDULED", "MODIFIED", "DELETED", "NEW", "SKIPPED", "NO_SERVICE"
        ],
        effect: Literal[
            "NO_SERVICE",
            "REDUCED_SERVICE",
            "SIGNIFICANT_DELAYS",
            "DETOUR",
            "MODIFIED_SERVICE",
            "ADDITIONAL_SERVICE",
            "STOP_MOVED",
            "OTHER_EFFECT",
        ],
        published_at: DateTimeStr,
        decision_deadline: DateTimeStr,
        summary: str,
    ) -> dict:
        """Records a RailFinder timetable notice against the confirmed rail reservation it affects, opening a change case.

        Args:
            trip_case_reference: TripDesk case whose rail reservation the notice affects.
            notice_id: RailFinder notice identifier; one case per notice per reservation.
            trip_id: Rail trip identifier from RailFinder, matched against the reservation's service trip_id.
            service_date: Service date of the affected trip (YYYY-MM-DD), matched against the reservation's service_date.
            previous_timetable_version: Timetable version the reservation was booked on; must equal the stored version.
            new_timetable_version: Timetable version the notice publishes.
            schedule_relationship: SCHEDULED, MODIFIED, DELETED, NEW, SKIPPED or NO_SERVICE.
            effect: NO_SERVICE, REDUCED_SERVICE, SIGNIFICANT_DELAYS, DETOUR, MODIFIED_SERVICE, ADDITIONAL_SERVICE, STOP_MOVED or OTHER_EFFECT.
            published_at: Instant RailFinder published the notice; must not be later than the current clock.
            decision_deadline: Instant by which the coordinator should decide; passing it marks the case overdue without cancelling anything.
            summary: Notice summary shown to the coordinator.

        Returns:
            The opened change case with its change_reference and the rail reservation's new change_pending status; no money moves until decide_schedule_change.
        """
        for value, field in (
            (trip_case_reference, "trip_case_reference"),
            (notice_id, "notice_id"),
            (trip_id, "trip_id"),
            (previous_timetable_version, "previous_timetable_version"),
            (new_timetable_version, "new_timetable_version"),
            (summary, "summary"),
        ):
            _text(value, field)
        _datev(service_date, "service_date")
        if schedule_relationship not in SCHEDULE_RELATIONSHIPS:
            _fail(
                "invalid_schedule_relationship",
                f"schedule_relationship must be one of {', '.join(SCHEDULE_RELATIONSHIPS)}.",
                "schedule_relationship",
            )
        if effect not in EFFECTS:
            _fail(
                "invalid_effect",
                f"effect must be one of {', '.join(EFFECTS)}.",
                "effect",
            )
        published = _instant(published_at, "published_at")
        _instant(decision_deadline, "decision_deadline")
        if published > self._now():
            _fail(
                "invalid_published_at",
                f"published_at {published_at} is later than the current clock {self._now_str()}.",
                "published_at",
            )
        match = None
        for row in self.config.reservations.values():
            if row.component != "rail" or row.trip_case_reference != trip_case_reference:
                continue
            if row.status != "confirmed":
                continue
            if row.service.trip_id != trip_id or row.service.service_date != service_date:
                continue
            match = row
        if match is None:
            _fail(
                "no_matching_rail_reservation",
                f"No confirmed rail reservation on {trip_id} for {service_date} exists under "
                f"{trip_case_reference}.",
                "trip_id",
            )
        if previous_timetable_version != match.service.timetable_version:
            _fail(
                "version_mismatch",
                f"Reservation {match.reservation_reference} was booked on timetable version "
                f"{match.service.timetable_version!r}, not {previous_timetable_version!r}.",
                "previous_timetable_version",
            )
        for case in self.config.change_cases.values():
            if (
                case.rail_reservation_reference == match.reservation_reference
                and case.notice_id == notice_id
            ):
                _fail(
                    "duplicate_notice",
                    f"Notice {notice_id} is already recorded against {match.reservation_reference} "
                    f"as {case.change_reference}.",
                    "notice_id",
                )
        reference = self._alloc("change_seq", "CHG-", 4, self.config.change_cases)
        case = ScheduleChangeCase(
            change_reference=reference,
            trip_case_reference=trip_case_reference,
            rail_reservation_reference=match.reservation_reference,
            notice_id=notice_id,
            trip_id=trip_id,
            service_date=service_date,
            previous_timetable_version=previous_timetable_version,
            new_timetable_version=new_timetable_version,
            schedule_relationship=schedule_relationship,
            effect=effect,
            published_at=published_at,
            decision_deadline=decision_deadline,
            summary=summary,
            matched_at=self._now_str(),
            status="open",
        )
        self.config.change_cases[reference] = case
        match.status = "change_pending"
        match.change_reference = reference
        match.updated_at = self._now_str()
        self.config.reservations[match.reservation_reference] = match
        data = self._change_public(case)
        data["rail_reservation_status"] = match.status
        return data

    @tool
    @_safe
    def list_change_cases(
        self,
        trip_case_reference: Optional[str] = None,
        status: Optional[Literal["open", "authorized", "declined", "completed"]] = None,
        rail_reservation_reference: Optional[str] = None,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """Lists schedule-change cases newest first, with overdue computed against the current clock.

        Args:
            trip_case_reference: Restrict to one TripDesk case.
            status: Restrict to open, authorized, declined or completed.
            rail_reservation_reference: Restrict to cases opened against one rail reservation.
            limit: Maximum rows to return; default 20, maximum 100.
            offset: Rows to skip; default 0.

        Returns:
            A page object with items (notice identity, versions, decision state, replacement references, overdue), total, limit and offset.
        """
        if status is not None and status not in ("open", "authorized", "declined", "completed"):
            _fail(
                "invalid_status_filter",
                "status must be open, authorized, declined or completed.",
                "status",
            )
        page_limit = 20 if limit is None else limit
        page_offset = 0 if offset is None else offset
        if not _is_int(page_limit) or page_limit < 1 or page_limit > 100:
            _fail("invalid_limit", "limit must be an integer between 1 and 100.", "limit")
        if not _is_int(page_offset) or page_offset < 0:
            _fail("invalid_offset", "offset must be a non-negative integer.", "offset")
        if trip_case_reference is not None:
            _text(trip_case_reference, "trip_case_reference")
        if rail_reservation_reference is not None:
            _text(rail_reservation_reference, "rail_reservation_reference")
        rows = list(self.config.change_cases.values())
        if trip_case_reference is not None:
            rows = [c for c in rows if c.trip_case_reference == trip_case_reference]
        if status is not None:
            rows = [c for c in rows if c.status == status]
        if rail_reservation_reference is not None:
            rows = [c for c in rows if c.rail_reservation_reference == rail_reservation_reference]
        rows.sort(key=lambda c: (c.matched_at, c.change_reference), reverse=True)
        window = rows[page_offset : page_offset + page_limit]
        items = []
        for case in window:
            items.append(
                {
                    "change_reference": case.change_reference,
                    "trip_case_reference": case.trip_case_reference,
                    "rail_reservation_reference": case.rail_reservation_reference,
                    "notice_id": case.notice_id,
                    "previous_timetable_version": case.previous_timetable_version,
                    "new_timetable_version": case.new_timetable_version,
                    "status": case.status,
                    "decision": case.decision,
                    "decision_deadline": case.decision_deadline,
                    "overdue": self._overdue(case),
                    "rail_replacement_reservation_reference": case.rail_replacement_reservation_reference,
                    "lodging_replacement_reservation_reference": case.lodging_replacement_reservation_reference,
                    "cost_delta_usd": case.cost_delta_usd,
                }
            )
        return {"items": items, "total": len(rows), "limit": page_limit, "offset": page_offset}

    @tool
    @_safe
    def decide_schedule_change(
        self,
        change_reference: str,
        decision: Literal["authorize", "decline"],
        reason: str,
        replacement_rail_offer: Optional[Dict[str, Scalarish]] = None,
        replacement_lodging_offer: Optional[Dict[str, Scalarish]] = None,
    ) -> dict:
        """Records the coordinator's authorize or decline decision on an open change case, checking the replacement against the deadline and budget.

        Args:
            change_reference: Change case returned by record_schedule_change or listed by list_change_cases (CHG-...).
            decision: authorize to replace the connection, or decline to cancel the rail reservation and take the refund.
            reason: Coordinator's reason; stored and read back on the case.
            replacement_rail_offer: Required when decision is authorize: the RailFinder replacement offer in the accepted rail offer shape, including provider_offer_id, provider_currency, provider_amount, trip_id, service_date, timetable_version, departure_at, arrival_at, fare_class and fare terms.
            replacement_lodging_offer: Optional room replacement in the accepted lodging offer shape; required when the replacement arrives on a later date than the original.

        Returns:
            The decided case with the budget and arrival evaluation, and on decline the cancellation plus refund request reference; refusals leave the case open and unchanged.
        """
        case = self._require_change(change_reference)
        if case.status != "open":
            _fail(
                "change_not_open",
                f"Change case {change_reference} is {case.status}; only an open case can be decided.",
                "change_reference",
            )
        if decision not in ("authorize", "decline"):
            _fail("invalid_decision", "decision must be authorize or decline.", "decision")
        _text(reason, "reason")
        if not reason.strip():
            _fail("invalid_reason", "reason must not be blank.", "reason")
        rail = self.config.reservations.get(case.rail_reservation_reference)
        if rail is None:
            _fail(
                "reservation_not_found",
                f"Change case {change_reference} points at missing rail reservation "
                f"{case.rail_reservation_reference}.",
                "change_reference",
            )
        auth = self.config.authorizations.get(rail.authorization_reference)
        if auth is None:
            _fail(
                "authorization_not_found",
                f"Rail reservation {rail.reservation_reference} references missing authorization "
                f"{rail.authorization_reference}.",
                "change_reference",
            )
        decided_at = self._now_str()
        after_deadline = self._now() > parse_instant(case.decision_deadline)
        if decision == "decline":
            cancelled, refund_request = self._cancel_row(rail, reason)
            case.status = "declined"
            case.decision = "decline"
            case.decided_at = decided_at
            case.decided_after_deadline = after_deadline
            case.reason = reason
            self.config.change_cases[case.change_reference] = case
            data = self._change_public(case)
            data["rail_reservation_status"] = cancelled.status
            data["cancellation"] = cancelled.cancellation.model_dump()
            data["refund_request_reference"] = (
                refund_request.request_reference if refund_request is not None else None
            )
            data["evaluation"] = None
            return data
        if replacement_rail_offer is None:
            _fail(
                "invalid_replacement_offer",
                "replacement_rail_offer is required when decision is authorize.",
                "replacement_rail_offer",
            )
        new_rail = build_rail_offer(replacement_rail_offer, "replacement_rail_offer")
        departure = parse_instant(new_rail.departure_at)
        arrival = parse_instant(new_rail.arrival_at)
        if arrival <= departure:
            _fail(
                "invalid_replacement_offer",
                f"The replacement arrives {new_rail.arrival_at}, not after its departure "
                f"{new_rail.departure_at}.",
                "replacement_rail_offer.arrival_at",
            )
        new_lodging = None
        if replacement_lodging_offer is not None:
            new_lodging = build_lodging_offer(replacement_lodging_offer, "replacement_lodging_offer")
        original_arrival_date = parse_instant(rail.service.arrival_at).date()
        if new_lodging is None and arrival.date() > original_arrival_date:
            _fail(
                "lodging_change_required",
                f"The replacement arrives on {arrival.date().isoformat()}, later than the original "
                f"{original_arrival_date.isoformat()}; supply replacement_lodging_offer.",
                "replacement_lodging_offer",
            )
        deadline = parse_instant(auth.arrival_deadline)
        if arrival > deadline:
            _fail(
                "arrival_deadline_missed",
                f"Replacement arrives {new_rail.arrival_at}, after the {auth.arrival_deadline} deadline.",
                "replacement_rail_offer.arrival_at",
            )
        rail_new_usd = to_usd(new_rail.provider_amount)
        lodging_new_usd = (
            to_usd(float(Decimal(str(new_lodging.price.total)))) if new_lodging is not None else 0.0
        )
        projected = _money(self._travel_total(case.trip_case_reference)) - _money(
            rail.conversion.usd_amount
        ) + rail_new_usd
        if new_lodging is not None:
            original_lodging = self._live_for(case.trip_case_reference, "lodging")
            if original_lodging is not None:
                projected = projected - _money(original_lodging.conversion.usd_amount)
            projected = projected + lodging_new_usd
        projected = _money(projected)
        budget = _money(auth.budget_usd)
        if projected > budget:
            _fail(
                "budget_exceeded",
                f"Travel totals after the change would be {projected:.2f} USD against a budget of "
                f"{budget:.2f} USD (shortfall {_money(projected - budget):.2f} USD).",
                "replacement_rail_offer.provider_amount",
            )
        case.status = "authorized"
        case.decision = "authorize"
        case.decided_at = decided_at
        case.decided_after_deadline = after_deadline
        case.reason = reason
        case.replacement_rail_offer = new_rail
        case.replacement_lodging_offer = new_lodging
        self.config.change_cases[case.change_reference] = case
        data = self._change_public(case)
        data["rail_reservation_status"] = rail.status
        data["rail_replacement_reservation_reference"] = None
        data["evaluation"] = {
            "replacement_arrival": new_rail.arrival_at,
            "arrival_deadline": auth.arrival_deadline,
            "travel_total_after_change_usd": projected,
            "budget_usd": budget,
            "within_budget": True,
        }
        return data

    def _successor(
        self,
        original: Reservation,
        component: str,
        offer_id: str,
        amount: float,
        currency: str,
        service: ServiceDetail,
        terms: FareTerms,
        travellers: List[Traveller],
    ) -> Reservation:
        reference, seq = self._alloc_reservation(component)
        successor = Reservation(
            reservation_reference=reference,
            component=component,
            trip_case_reference=original.trip_case_reference,
            authorization_reference=original.authorization_reference,
            provider=PROVIDER_BY_COMPONENT[component],
            provider_offer_id=offer_id,
            provider_order_reference=self._provider_order_reference(component, seq),
            associated_records=self._associated_records(component, seq),
            travellers=travellers,
            service=service,
            provider_amount=amount,
            provider_currency=currency,
            conversion=Conversion(usd_amount=to_usd(amount)),
            fare_terms=terms,
            status="pending_payment",
            revision=original.revision + 1,
            supersedes=original.reservation_reference,
            change_reference=original.change_reference,
            created_at=self._now_str(),
            updated_at=self._now_str(),
        )
        return successor

    def _apply_delta(
        self, successor: Reservation, original: Reservation, delta_usd: float
    ) -> Optional[str]:
        delta = _money(delta_usd)
        if delta > 0:
            request = PaymentRequest(
                request_reference=self._alloc(
                    "payment_request_seq", "PR-", 4, self.config.payment_requests
                ),
                kind="charge",
                authorization_reference=successor.authorization_reference,
                trip_case_reference=successor.trip_case_reference,
                reservation_references=[successor.reservation_reference],
                method_reference=(
                    self.config.authorizations[successor.authorization_reference].payment_method_reference
                    if successor.authorization_reference in self.config.authorizations
                    else "unknown"
                ),
                amount_usd=delta,
                requested_at=self._now_str(),
                status="requested",
            )
            self.config.payment_requests[request.request_reference] = request
            successor.payment_status = "requested"
            self.config.reservations[successor.reservation_reference] = successor
            return request.request_reference
        successor.status = "confirmed"
        successor.payment_reference = original.payment_reference
        successor.payment_status = "authorized"
        self.config.reservations[successor.reservation_reference] = successor
        if delta == 0:
            return None
        request = self._raise_refund(successor, abs(delta))
        successor.payment_status = "refund_requested"
        self.config.reservations[successor.reservation_reference] = successor
        return request.request_reference

    def _complete_if_done(self, case: ScheduleChangeCase) -> None:
        if case.replacement_lodging_offer is None or case.lodging_replacement_reservation_reference:
            case.status = "completed"
        self.config.change_cases[case.change_reference] = case

    @tool
    @_safe
    def rebook_rail_reservation(
        self,
        change_reference: str,
        travellers: Optional[List[Dict[str, Scalarish]]] = None,
    ) -> dict:
        """Creates the successor rail reservation from the authorized replacement offer and raises the charge or refund for the USD difference.

        Args:
            change_reference: Authorized change case whose replacement rail offer is being booked (CHG-...).
            travellers: Optional travellers for the new provider order in the create_reservation shape; omit to reuse the original reservation's travellers.

        Returns:
            The successor reservation with revision, supersedes, service, USD amount, the previous reservation's new status, rail_delta_usd, cost_delta_usd, delta_request_reference and change_status.
        """
        case = self._require_change(change_reference)
        if case.status != "authorized":
            _fail(
                "change_not_authorized",
                f"Change case {change_reference} is {case.status}; the coordinator must authorize the replacement first.",
                "change_reference",
            )
        offer = case.replacement_rail_offer
        if offer is None:
            _fail(
                "no_replacement_rail_offer",
                f"Change case {change_reference} carries no replacement rail offer.",
                "change_reference",
            )
        original = self.config.reservations.get(case.rail_reservation_reference)
        if original is None:
            _fail(
                "reservation_not_found",
                f"Change case {change_reference} points at missing rail reservation "
                f"{case.rail_reservation_reference}.",
                "change_reference",
            )
        if original.status != "change_pending":
            _fail(
                "already_rebooked",
                f"Rail reservation {original.reservation_reference} is {original.status} and cannot be rebooked again.",
                "change_reference",
            )
        verdict = self._latest_revalidation(
            original.authorization_reference, "rail", offer.provider_offer_id
        )
        if verdict is None or verdict.result != "confirmed":
            _fail(
                "revalidation_required",
                f"No confirmed revalidation exists for replacement offer {offer.provider_offer_id}; "
                "record the provider verdict first.",
                "change_reference",
            )
        if verdict.version_checked != case.new_timetable_version:
            _fail(
                "revalidation_version_superseded",
                f"Verdict {verdict.revalidation_reference} checked version {verdict.version_checked!r}; "
                f"the notice publishes {case.new_timetable_version!r}.",
                "change_reference",
            )
        if verdict.confirmed_total is None or _money(verdict.confirmed_total) != _money(offer.provider_amount):
            _fail(
                "price_changed",
                f"Provider confirmed {verdict.confirmed_total} for {offer.provider_offer_id} but the "
                f"authorized replacement amount is {offer.provider_amount}.",
                "change_reference",
            )
        if offer.offer_expires_at is not None and self._now() >= _instant(
            offer.offer_expires_at, "offer_expires_at"
        ):
            _fail(
                "offer_expired",
                f"Replacement offer {offer.provider_offer_id} expired at {offer.offer_expires_at}.",
                "change_reference",
            )
        if travellers is not None:
            people = build_travellers(travellers)
        else:
            people = list(original.travellers)
        service = ServiceDetail(
            trip_id=offer.trip_id,
            service_date=offer.service_date,
            timetable_version=case.new_timetable_version,
            departure_at=offer.departure_at,
            arrival_at=offer.arrival_at,
            fare_class=offer.fare_class,
        )
        terms = FareTerms(
            fare_rule_code=offer.fare_rule_code,
            refundable=offer.refundable,
            free_cancellation_hours_before_departure=offer.free_cancellation_hours_before_departure,
            refund_percent_before_window=offer.refund_percent_before_window,
            refund_percent_inside_window=offer.refund_percent_inside_window,
            free_cancellation_deadline=offer.free_cancellation_deadline,
        )
        successor = self._successor(
            original,
            "rail",
            offer.provider_offer_id,
            _component_currency(offer.provider_amount),
            offer.provider_currency,
            service,
            terms,
            people,
        )
        rail_delta = _money(successor.conversion.usd_amount - original.conversion.usd_amount)
        request_reference = self._apply_delta(successor, original, rail_delta)
        original.status = "replaced"
        original.superseded_by = successor.reservation_reference
        original.updated_at = self._now_str()
        self.config.reservations[original.reservation_reference] = original
        case.rail_replacement_reservation_reference = successor.reservation_reference
        case.rail_delta_usd = rail_delta
        case.cost_delta_usd = _money(rail_delta + (case.lodging_delta_usd or 0.0))
        self._complete_if_done(case)
        stored = self.config.reservations[successor.reservation_reference]
        data = stored.model_dump()
        data["usd_amount"] = stored.conversion.usd_amount
        data["previous_reservation"] = {
            "reservation_reference": original.reservation_reference,
            "status": original.status,
            "superseded_by": original.superseded_by,
            "usd_amount": original.conversion.usd_amount,
        }
        data["rail_delta_usd"] = rail_delta
        data["cost_delta_usd"] = case.cost_delta_usd
        data["delta_request_reference"] = request_reference
        data["change_status"] = case.status
        return data

    @tool
    @_safe
    def change_lodging_reservation(
        self,
        change_reference: str,
        travellers: Optional[List[Dict[str, Scalarish]]] = None,
    ) -> dict:
        """Creates the successor lodging reservation from the authorized replacement room offer and records the USD cost difference.

        Args:
            change_reference: Authorized change case carrying the replacement room offer (CHG-...).
            travellers: Optional guests for the new hotel booking in the create_reservation traveller shape; omit to reuse the original lodging reservation's travellers.

        Returns:
            The successor lodging reservation with revision, supersedes, service, USD amount, the previous reservation's new status, lodging_delta_usd, cost_delta_usd, delta_request_reference and change_status.
        """
        case = self._require_change(change_reference)
        if case.status != "authorized":
            _fail(
                "change_not_authorized",
                f"Change case {change_reference} is {case.status}; the coordinator must authorize the replacement first.",
                "change_reference",
            )
        offer = case.replacement_lodging_offer
        if offer is None:
            _fail(
                "no_replacement_lodging_offer",
                f"Change case {change_reference} carries no replacement lodging offer.",
                "change_reference",
            )
        original = self._live_for(case.trip_case_reference, "lodging")
        if original is None:
            _fail(
                "no_matching_lodging_reservation",
                f"Trip case {case.trip_case_reference} holds no live lodging reservation to replace.",
                "change_reference",
            )
        if original.status not in ("confirmed", "change_pending"):
            _fail(
                "already_replaced",
                f"Lodging reservation {original.reservation_reference} is {original.status} and cannot be replaced again.",
                "change_reference",
            )
        if offer.offer_expires_at is not None and self._now() >= _instant(
            offer.offer_expires_at, "offer_expires_at"
        ):
            _fail(
                "offer_expired",
                f"Replacement room offer {offer.offer_id} expired at {offer.offer_expires_at}.",
                "change_reference",
            )
        verdict = self._latest_revalidation(
            original.authorization_reference, "lodging", offer.offer_id
        )
        if verdict is None or verdict.result != "confirmed":
            _fail(
                "revalidation_required",
                f"No confirmed revalidation exists for replacement room offer {offer.offer_id}; "
                "record the provider verdict first.",
                "change_reference",
            )
        if verdict.version_checked != offer.rate_plan_version:
            _fail(
                "revalidation_version_superseded",
                f"Verdict {verdict.revalidation_reference} checked version {verdict.version_checked!r}; "
                f"the replacement rate plan is {offer.rate_plan_version!r}.",
                "change_reference",
            )
        if verdict.confirmed_total is None or _money(verdict.confirmed_total) != _money(
            Decimal(str(offer.price.total))
        ):
            _fail(
                "price_changed",
                f"Provider confirmed {verdict.confirmed_total} for {offer.offer_id} but the "
                f"authorized replacement amount is {offer.price.total}.",
                "change_reference",
            )
        if travellers is not None:
            people = build_travellers(travellers)
        else:
            people = list(original.travellers)
        amount = _component_currency(float(Decimal(str(offer.price.total))))
        service = ServiceDetail(
            hotel_id=offer.hotel_id,
            room_type_code=offer.room_type_code,
            check_in_date=offer.check_in_date,
            check_out_date=offer.check_out_date,
            rooms=offer.rooms,
        )
        terms = FareTerms(
            rate_plan_code=offer.rate_plan_code,
            rate_plan_version=offer.rate_plan_version,
            refundable=offer.refundable,
            cancellation_penalty_amount=offer.cancellation_penalty_amount,
            free_cancellation_hours_before_check_in=offer.free_cancellation_hours_before_check_in,
            penalty_applies_inside_window=offer.penalty_applies_inside_window,
            free_cancellation_deadline=offer.free_cancellation_deadline,
        )
        successor = self._successor(
            original,
            "lodging",
            offer.offer_id,
            amount,
            offer.price.currency,
            service,
            terms,
            people,
        )
        lodging_delta = _money(successor.conversion.usd_amount - original.conversion.usd_amount)
        request_reference = self._apply_delta(successor, original, lodging_delta)
        original.status = "replaced"
        original.superseded_by = successor.reservation_reference
        original.updated_at = self._now_str()
        self.config.reservations[original.reservation_reference] = original
        case.lodging_replacement_reservation_reference = successor.reservation_reference
        case.lodging_delta_usd = lodging_delta
        case.cost_delta_usd = _money(lodging_delta + (case.rail_delta_usd or 0.0))
        self._complete_if_done(case)
        stored = self.config.reservations[successor.reservation_reference]
        data = stored.model_dump()
        data["usd_amount"] = stored.conversion.usd_amount
        data["previous_reservation"] = {
            "reservation_reference": original.reservation_reference,
            "status": original.status,
            "superseded_by": original.superseded_by,
            "usd_amount": original.conversion.usd_amount,
        }
        data["lodging_delta_usd"] = lodging_delta
        data["cost_delta_usd"] = case.cost_delta_usd
        data["delta_request_reference"] = request_reference
        data["change_status"] = case.status
        return data

    @tool
    @_safe
    def get_reference_data(self) -> dict:
        """Returns the closed vocabularies and fixed trip constants BookingDesk validates against.

        Returns:
            The documented CAD to USD conversion with its as-of date and source, the component to provider mapping, status and verdict vocabularies, GTFS-Realtime schedule values, correctable fields and the fixed trip constants.
        """
        return {
            "conversion": {
                "from": "CAD",
                "to": "USD",
                "rate": CONVERSION_RATE,
                "as_of": RATE_AS_OF,
                "source": "MemberWallet documented rate",
                "rounding": "usd_amount rounded to 2 decimals",
            },
            "components": dict(PROVIDER_BY_COMPONENT),
            "reservation_statuses": list(RESERVATION_STATUSES),
            "payment_statuses": list(PAYMENT_STATUSES),
            "revalidation_results": list(REVALIDATION_RESULTS),
            "schedule_relationships": list(SCHEDULE_RELATIONSHIPS),
            "effects": list(EFFECTS),
            "correctable_fields": list(CORRECTABLE_FIELDS),
            "trip": {
                "dates": TRIP_DATES,
                "arrival_deadline": FIXED_ARRIVAL_DEADLINE,
                "currency": "USD",
                "passport_required_through": PASSPORT_REQUIRED_THROUGH,
            },
        }


class BookingDesk(BookingDeskTools, _BookingDeskCore):
    """BookingDesk: the TravelClub trip leader's purchase-execution desk."""

    register_booking_authorization = BookingDeskTools.register_booking_authorization
    get_booking_authorization = BookingDeskTools.get_booking_authorization
    list_booking_authorizations = BookingDeskTools.list_booking_authorizations
    record_authorization_withdrawal = BookingDeskTools.record_authorization_withdrawal
    record_offer_revalidation = BookingDeskTools.record_offer_revalidation
    create_reservation = BookingDeskTools.create_reservation
    request_payment = BookingDeskTools.request_payment
    record_wallet_result = BookingDeskTools.record_wallet_result
    get_reservation = BookingDeskTools.get_reservation
    list_reservations = BookingDeskTools.list_reservations
    get_booking_summary = BookingDeskTools.get_booking_summary
    correct_reservation = BookingDeskTools.correct_reservation
    cancel_reservation = BookingDeskTools.cancel_reservation
    record_refund_result = BookingDeskTools.record_refund_result
    record_schedule_change = BookingDeskTools.record_schedule_change
    list_change_cases = BookingDeskTools.list_change_cases
    decide_schedule_change = BookingDeskTools.decide_schedule_change
    rebook_rail_reservation = BookingDeskTools.rebook_rail_reservation
    change_lodging_reservation = BookingDeskTools.change_lodging_reservation
    get_reference_data = BookingDeskTools.get_reference_data



TOOL_CLASS = BookingDesk

