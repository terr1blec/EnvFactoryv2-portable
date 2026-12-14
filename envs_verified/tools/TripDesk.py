"""TripDesk: travel club coordinator's case desk for cross-border member trips."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

JsonValue = Union[str, int, float, bool, None]

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference constants (fixed by the shared facts / guidelines)
# ---------------------------------------------------------------------------

COMPARISON_CURRENCY = "USD"
CAD_TO_USD_RATE = "0.73"
RATE_REFERENCE = "FX-2026-07-20"
IDENTITY_REFERENCE = "IDENTITY-USD"
RATE_EFFECTIVE_DATE = "2026-07-20"
DEADLINE_AT = "2026-09-18T16:00:00-04:00"
DEADLINE_UTC = "2026-09-18T20:00:00+00:00"
TRIP_START = "2026-09-18"
TRIP_END = "2026-09-20"
OFFICE_TIMEZONE = "America/New_York"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"
AUTHORIZATION_HOURS = 24

PROVIDER_BY_KIND = {
    "rail": "RailFinder",
    "flight": "AirOffers",
    "lodging": "StayFinder",
}

CHANGE_EFFECTS = [
    "NO_SERVICE",
    "REDUCED_SERVICE",
    "SIGNIFICANT_DELAYS",
    "DETOUR",
    "ADDITIONAL_SERVICE",
    "MODIFIED_SERVICE",
    "STOP_MOVED",
    "OTHER_EFFECT",
    "NO_EFFECT",
    "UNKNOWN_EFFECT",
]

TRIP_SCHEDULE_RELATIONSHIPS = [
    "SCHEDULED",
    "ADDED",
    "UNSCHEDULED",
    "CANCELED",
    "DUPLICATED",
    "DELETED",
]

PAYMENT_INTENT_STATUSES = [
    "requires_payment_method",
    "requires_confirmation",
    "requires_action",
    "processing",
    "requires_capture",
    "canceled",
    "succeeded",
]

REFUND_STATUSES = [
    "pending",
    "requires_action",
    "succeeded",
    "failed",
    "canceled",
]

RESERVATION_STATUSES = ["confirmed", "change_pending", "revised", "canceled"]

CASE_STATUSES = ["open", "accepted", "authorized", "booked", "change_pending", "canceled"]

ADMISSION_STATUSES = ["requested", "confirmed", "amended", "canceled"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant, refusing naive or malformed input."""
    if not isinstance(value, str):
        raise ValueError("expected an ISO-8601 date-time string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{value!r} is not an ISO-8601 date-time") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{value!r} must include a UTC offset")
    return parsed


def _instant_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _parse_day(value: str) -> date:
    """Parse a strict YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        raise ValueError("expected a YYYY-MM-DD date string")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{value!r} is not a YYYY-MM-DD date") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{value!r} must be written as YYYY-MM-DD")
    return parsed


def _decimal(value: float | int | str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("expected a number")
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("amount must be a finite number")
        return Decimal(str(value))
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        try:
            parsed = Decimal(value)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"{value!r} is not a decimal amount") from exc
        if not parsed.is_finite():
            raise ValueError("amount must be a finite number")
        return parsed
    raise ValueError("amount must be a number")


def _money_text(amount: Decimal) -> str:
    return str(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _usd_from(currency: str, amount: Decimal) -> str:
    if currency == "USD":
        return _money_text(amount)
    converted = amount * Decimal(CAD_TO_USD_RATE)
    return _money_text(converted)


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class ClubMember(BaseModel):
    member_id: str
    full_name: str
    citizenship: str = "United States"
    saved_payment_method_reference: str
    email: str


class TravelerClearance(BaseModel):
    clearance_id: str
    case_id: str
    traveler_name: str
    citizenship: str
    passport_number_masked: str
    passport_issuing_country: str
    passport_expiry_date: str
    clearance_result: Literal["cleared", "refused"]
    evidence_checked: str
    checked_at: str
    superseded: bool = False


class OfferReference(BaseModel):
    offer_reference: str
    case_id: str
    provider: str
    offer_kind: Literal["rail", "flight", "lodging"]
    provider_offer_id: str
    provider_currency: Literal["CAD", "USD"]
    provider_amount: str
    usd_amount: str
    rate_reference: str
    departure_at: str
    arrival_at: str
    timetable_version: Optional[str] = None
    feed_start_date: Optional[str] = None
    feed_end_date: Optional[str] = None
    cancellation_rule: str
    free_cancellation_deadline: Optional[str] = None
    offer_expires_at: Optional[str] = None
    available: bool = True
    superseded: bool = False
    superseded_by: Optional[str] = None
    registered_at: str


class ItineraryAcceptance(BaseModel):
    acceptance_reference: str
    case_id: str
    rail_offer_reference: str
    flight_offer_reference: str
    lodging_offer_reference: str
    total_usd: str
    arrival_at: str
    budget_check: Literal["passed", "failed"]
    deadline_check: Literal["passed", "failed"]
    accepted_by: str
    accepted_at: str
    status: Literal["accepted", "superseded", "withdrawn", "invalidated"]


class BookingAuthorization(BaseModel):
    authorization_reference: str
    case_id: str
    acceptance_reference: str
    offer_references: List[str]
    payment_method_reference: str
    authorized_ceiling_usd: str
    issued_at: str
    expires_at: str
    status: Literal["issued", "used", "void", "superseded", "expired"]
    consumer: str = "BookingDesk"


class ReservationMirror(BaseModel):
    reservation_reference: str
    case_id: str
    kind: Literal["rail", "flight", "lodging"]
    offer_reference: str
    authorization_reference: str
    status: Literal["confirmed", "change_pending", "revised", "canceled"]
    amount_usd: str
    payment_reference: Optional[str] = None
    payment_status: Optional[str] = None
    timetable_version: Optional[str] = None
    confirmed_at: str
    reported_at: str
    superseded: bool = False
    replaces_reservation_reference: Optional[str] = None


class AdmissionOrderRecord(BaseModel):
    order_reference: str
    case_id: str
    venue: str
    visit_date: str
    party_size: int
    amount_usd: str
    payment_reference: Optional[str] = None
    payment_status: Optional[str] = None
    order_status: Literal["requested", "confirmed", "amended", "canceled"]
    reported_at: str
    replacement_order_reference: Optional[str] = None
    refund_reference: Optional[str] = None


class ScheduleChangeNotice(BaseModel):
    notice_reference: str
    case_id: str
    rail_service_reference: str
    rail_reservation_reference: str
    previous_timetable_version: str
    new_timetable_version: str
    effect: Literal[
        "NO_SERVICE",
        "REDUCED_SERVICE",
        "SIGNIFICANT_DELAYS",
        "DETOUR",
        "ADDITIONAL_SERVICE",
        "MODIFIED_SERVICE",
        "STOP_MOVED",
        "OTHER_EFFECT",
        "NO_EFFECT",
        "UNKNOWN_EFFECT",
    ]
    schedule_relationship: Optional[
        Literal[
            "SCHEDULED",
            "ADDED",
            "UNSCHEDULED",
            "CANCELED",
            "DUPLICATED",
            "DELETED",
        ]
    ] = None
    summary: str
    published_at: str
    decision_deadline: str
    status: Literal["open", "accepted", "declined", "superseded"]


class ChangeRevision(BaseModel):
    revision_reference: str
    case_id: str
    notice_reference: str
    replacement_offer_references: List[str]
    revised_total_usd: str
    delta_usd: str
    budget_check: Literal["passed", "failed"]
    deadline_check: Literal["passed", "failed"]
    decision: Literal["accepted", "declined"]
    decided_at: str
    replacement_authorization_reference: Optional[str] = None
    additional_charge_reference: Optional[str] = None
    refund_reference: Optional[str] = None


class PaymentMirror(BaseModel):
    payment_reference: str
    case_id: str
    kind: Literal["charge", "refund"]
    amount_minor: int
    currency: Literal["usd", "cad"]
    status: str
    payment_method_reference: str
    settles_reference: str
    payment_intent_reference: Optional[str] = None
    reported_at: str


class TripCase(BaseModel):
    case_id: str
    member_id: str
    party_size: int
    origin: str = "Buffalo, New York, USA"
    destination: str = "Toronto, Ontario, Canada"
    trip_start_date: str = TRIP_START
    trip_end_date: str = TRIP_END
    budget_usd: Optional[str] = None
    comparison_currency: Literal["USD"] = COMPARISON_CURRENCY
    arrival_deadline: str = DEADLINE_AT
    arrival_deadline_utc: str = DEADLINE_UTC
    office_timezone: str = OFFICE_TIMEZONE
    payment_method_reference: Optional[str] = None
    status: Literal[
        "open", "accepted", "authorized", "booked", "change_pending", "canceled"
    ] = "open"
    created_at: str
    updated_at: str


def _opening_members() -> Dict[str, ClubMember]:
    return {
        "MEM-0001": ClubMember(
            member_id="MEM-0001",
            full_name="Nora Whitfield",
            citizenship="United States",
            saved_payment_method_reference="pm_saved_1",
            email="nora.whitfield@example.com",
        ),
        "MEM-0002": ClubMember(
            member_id="MEM-0002",
            full_name="Desmond Aluko",
            citizenship="United States",
            saved_payment_method_reference="pm_saved_2",
            email="desmond.aluko@example.com",
        ),
    }


def _opening_cases() -> Dict[str, TripCase]:
    return {
        "TC-0001": TripCase(
            case_id="TC-0001",
            member_id="MEM-0001",
            party_size=2,
            budget_usd="1200.00",
            payment_method_reference="pm_saved_1",
            status="open",
            created_at=INITIAL_TIME,
            updated_at=INITIAL_TIME,
        )
    }


def _opening_clearances() -> Dict[str, TravelerClearance]:
    return {
        "CLR-0001": TravelerClearance(
            clearance_id="CLR-0001",
            case_id="TC-0001",
            traveler_name="Nora Whitfield",
            citizenship="United States",
            passport_number_masked="********41",
            passport_issuing_country="United States",
            passport_expiry_date="2029-05-14",
            clearance_result="cleared",
            evidence_checked="US passport book, WHTI land/air entry",
            checked_at="2026-07-20T13:30:00+00:00",
        ),
        "CLR-0002": TravelerClearance(
            clearance_id="CLR-0002",
            case_id="TC-0001",
            traveler_name="Elliot Ramos",
            citizenship="United States",
            passport_number_masked="********77",
            passport_issuing_country="United States",
            passport_expiry_date="2028-11-02",
            clearance_result="cleared",
            evidence_checked="US passport card and book, WHTI land/air entry",
            checked_at="2026-07-20T13:35:00+00:00",
        ),
    }


class MainModel(BaseModel):
    current_time: str = INITIAL_TIME
    members: Dict[str, ClubMember] = Field(default_factory=_opening_members)
    trip_cases: Dict[str, TripCase] = Field(default_factory=_opening_cases)
    clearances: Dict[str, TravelerClearance] = Field(
        default_factory=_opening_clearances
    )
    offer_references: Dict[str, OfferReference] = Field(default_factory=dict)
    acceptances: Dict[str, ItineraryAcceptance] = Field(default_factory=dict)
    authorizations: Dict[str, BookingAuthorization] = Field(default_factory=dict)
    reservations: Dict[str, ReservationMirror] = Field(default_factory=dict)
    admission_orders: Dict[str, AdmissionOrderRecord] = Field(default_factory=dict)
    change_notices: Dict[str, ScheduleChangeNotice] = Field(default_factory=dict)
    change_revisions: Dict[str, ChangeRevision] = Field(default_factory=dict)
    payments: Dict[str, PaymentMirror] = Field(default_factory=dict)
    case_seq: int = 1
    clearance_seq: int = 2
    offer_seq: int = 0
    acceptance_seq: int = 0
    authorization_seq: int = 0
    notice_seq: int = 0
    revision_seq: int = 0


DATABASE_SCHEMA = [
    ClubMember,
    TravelerClearance,
    OfferReference,
    ItineraryAcceptance,
    BookingAuthorization,
    ReservationMirror,
    AdmissionOrderRecord,
    ScheduleChangeNotice,
    ChangeRevision,
    PaymentMirror,
    TripCase,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/members",
        "/trip_cases",
        "/clearances",
        "/offer_references",
    ],
    "advance": [
        "/reservations",
        "/admission_orders",
        "/payments",
        "/change_notices",
    ],
    "protected": [
        "/current_time",
        "/case_seq",
        "/clearance_seq",
        "/offer_seq",
        "/acceptance_seq",
        "/authorization_seq",
        "/notice_seq",
        "/revision_seq",
    ],
    "collections": {
        "/members": {"key": "member_id"},
        "/trip_cases": {
            "key": "case_id",
            "counter": "/case_seq",
            "counter_prefix": "TC-",
        },
        "/clearances": {
            "key": "clearance_id",
            "counter": "/clearance_seq",
            "counter_prefix": "CLR-",
        },
        "/offer_references": {
            "key": "offer_reference",
            "counter": "/offer_seq",
            "counter_prefix": "OFR-",
        },
        "/reservations": {"key": "reservation_reference"},
        "/admission_orders": {"key": "order_reference"},
        "/change_notices": {"key": "notice_reference"},
        "/payments": {"key": "payment_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for Seed/Advance authoring edits."""
    before_model = MainModel(**before)
    after_model = MainModel(**after)

    for member_id, member in after_model.members.items():
        if member_id != member.member_id:
            raise ValueError(
                f"member {member_id!r}: member_id field must equal its key "
                f"{member.member_id!r}"
            )

    for case_id, case in after_model.trip_cases.items():
        if case_id != case.case_id:
            raise ValueError(
                f"trip case {case_id!r}: case_id field must equal its key "
                f"{case.case_id!r}"
            )
        if case.member_id not in after_model.members:
            raise ValueError(
                f"trip case {case_id!r}: member_id {case.member_id!r} is not a known "
                f"member; use one of {sorted(after_model.members)}"
            )
        if case.payment_method_reference is not None:
            member = after_model.members[case.member_id]
            if case.payment_method_reference != member.saved_payment_method_reference:
                raise ValueError(
                    f"trip case {case_id!r}: payment_method_reference must match "
                    f"member {case.member_id!r}'s saved method "
                    f"{member.saved_payment_method_reference!r}"
                )
        if case.trip_end_date < case.trip_start_date:
            raise ValueError(
                f"trip case {case_id!r}: trip_end_date {case.trip_end_date!r} must not "
                f"precede trip_start_date {case.trip_start_date!r}"
            )

    for clearance_id, clearance in after_model.clearances.items():
        if clearance_id != clearance.clearance_id:
            raise ValueError(
                f"clearance {clearance_id!r}: clearance_id field must equal its key"
            )
        if clearance.case_id not in after_model.trip_cases:
            raise ValueError(
                f"clearance {clearance_id!r}: case_id {clearance.case_id!r} is not a "
                f"known trip case; use one of {sorted(after_model.trip_cases)}"
            )

    for reference, offer in after_model.offer_references.items():
        if reference != offer.offer_reference:
            raise ValueError(
                f"offer {reference!r}: offer_reference field must equal its key"
            )
        if offer.case_id not in after_model.trip_cases:
            raise ValueError(
                f"offer {reference!r}: case_id {offer.case_id!r} is not a known trip case"
            )
        if offer.provider != PROVIDER_BY_KIND[offer.offer_kind]:
            raise ValueError(
                f"offer {reference!r}: provider for kind {offer.offer_kind!r} must be "
                f"{PROVIDER_BY_KIND[offer.offer_kind]!r}"
            )
        expected = _usd_from(offer.provider_currency, Decimal(offer.provider_amount))
        if offer.usd_amount != expected:
            raise ValueError(
                f"offer {reference!r}: usd_amount {offer.usd_amount!r} does not match "
                f"{offer.provider_currency} {offer.provider_amount} converted to "
                f"{expected!r}"
            )

    for reference, reservation in after_model.reservations.items():
        if reference != reservation.reservation_reference:
            raise ValueError(
                f"reservation {reference!r}: reservation_reference must equal its key"
            )
        if reservation.case_id not in after_model.trip_cases:
            raise ValueError(
                f"reservation {reference!r}: case_id {reservation.case_id!r} is not a "
                f"known trip case"
            )
        if reservation.offer_reference not in after_model.offer_references:
            raise ValueError(
                f"reservation {reference!r}: offer_reference "
                f"{reservation.offer_reference!r} is not a registered offer"
            )

    for order_reference, order in after_model.admission_orders.items():
        if order_reference != order.order_reference:
            raise ValueError(
                f"admission order {order_reference!r}: order_reference must equal its key"
            )
        if order.case_id not in after_model.trip_cases:
            raise ValueError(
                f"admission order {order_reference!r}: case_id {order.case_id!r} is not "
                f"a known trip case"
            )

    for notice_reference, notice in after_model.change_notices.items():
        if notice_reference != notice.notice_reference:
            raise ValueError(
                f"notice {notice_reference!r}: notice_reference must equal its key"
            )
        if notice.case_id not in after_model.trip_cases:
            raise ValueError(
                f"notice {notice_reference!r}: case_id {notice.case_id!r} is not a known "
                f"trip case"
            )

    for payment_reference, payment in after_model.payments.items():
        if payment_reference != payment.payment_reference:
            raise ValueError(
                f"payment {payment_reference!r}: payment_reference must equal its key"
            )
        if payment.case_id not in after_model.trip_cases:
            raise ValueError(
                f"payment {payment_reference!r}: case_id {payment.case_id!r} is not a "
                f"known trip case"
            )
        if payment.kind == "refund":
            if payment.amount_minor < 0:
                raise ValueError(
                    f"payment {payment_reference!r}: a refund amount must be non-negative"
                )
            if payment.payment_intent_reference is None:
                raise ValueError(
                    f"payment {payment_reference!r}: a refund must name the charge it "
                    f"settles in payment_intent_reference"
                )
            charge = after_model.payments.get(payment.payment_intent_reference)
            if charge is None or charge.kind != "charge":
                raise ValueError(
                    f"payment {payment_reference!r}: payment_intent_reference "
                    f"{payment.payment_intent_reference!r} must name an existing charge"
                )
            if payment.amount_minor > charge.amount_minor:
                raise ValueError(
                    f"payment {payment_reference!r}: refund {payment.amount_minor} "
                    f"exceeds charge {charge.payment_reference!r} amount "
                    f"{charge.amount_minor}"
                )


class TripDesk:
    """The coordinator's case desk for cross-border member trips."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # internal helpers (never agent-facing)
    # ------------------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _error(self, code: str, message: str) -> dict:
        return {"success": False, "error": {"code": code, "message": message}}

    def _alloc(self, collection: str, prefix: str, seq_field: str) -> str:
        rows = getattr(self.config, collection)
        seq = getattr(self.config, seq_field)
        while True:
            seq += 1
            candidate = f"{prefix}-{seq:04d}"
            if candidate not in rows:
                break
        setattr(self.config, seq_field, seq)
        return candidate

    def _case(self, case_id: str) -> Optional[TripCase]:
        return self.config.trip_cases.get(case_id)

    def _offer(self, reference: str) -> Optional[OfferReference]:
        return self.config.offer_references.get(reference)

    def _mask(self, passport_number: str) -> str:
        text = str(passport_number).strip()
        if len(text) <= 2:
            return "*" * len(text)
        return "*" * (len(text) - 2) + text[-2:]

    def _active_clearances(self, case_id: str) -> List[TravelerClearance]:
        rows = [
            clearance
            for clearance in self.config.clearances.values()
            if clearance.case_id == case_id and not clearance.superseded
        ]
        return sorted(rows, key=lambda row: row.clearance_id)

    def _party_cleared(self, case: TripCase) -> tuple:
        active = self._active_clearances(case.case_id)
        cleared = [
            clearance
            for clearance in active
            if clearance.clearance_result == "cleared"
            and clearance.passport_expiry_date >= case.trip_end_date
        ]
        names = sorted({clearance.traveler_name for clearance in cleared})
        if len(names) < case.party_size:
            return (
                False,
                f"trip case {case.case_id!r} has {len(names)} traveler(s) with a "
                f"cleared passport valid through {case.trip_end_date} but party_size "
                f"is {case.party_size}; record document clearance for every traveler",
            )
        return (True, "")

    def _live_acceptance(self, case_id: str) -> Optional[ItineraryAcceptance]:
        rows = [
            acceptance
            for acceptance in self.config.acceptances.values()
            if acceptance.case_id == case_id and acceptance.status == "accepted"
        ]
        rows.sort(key=lambda row: row.accepted_at)
        return rows[-1] if rows else None

    def _live_authorization(self, case_id: str) -> Optional[BookingAuthorization]:
        rows = [
            authorization
            for authorization in self.config.authorizations.values()
            if authorization.case_id == case_id and authorization.status == "issued"
        ]
        rows.sort(key=lambda row: row.issued_at)
        return rows[-1] if rows else None

    def _authorization_usable(self, authorization: BookingAuthorization) -> bool:
        if authorization.status != "issued":
            return False
        return self._now() <= _parse_instant(authorization.expires_at)

    def _live_change_revision(self, case_id: str) -> Optional[ChangeRevision]:
        rows = [
            revision
            for revision in self.config.change_revisions.values()
            if revision.case_id == case_id and revision.decision == "accepted"
        ]
        rows.sort(key=lambda row: row.revision_reference)
        return rows[-1] if rows else None

    def _reservation_status_counts(self, case_id: str) -> Dict[str, int]:
        counts = {"confirmed": 0, "change_pending": 0, "revised": 0, "canceled": 0}
        for reservation in self._reservations_for(case_id):
            counts[reservation.status] = counts.get(reservation.status, 0) + 1
        return counts

    def _reservations_for(self, case_id: str) -> List[ReservationMirror]:
        rows = [
            reservation
            for reservation in self.config.reservations.values()
            if reservation.case_id == case_id
        ]
        rows.sort(key=lambda row: row.reservation_reference)
        return rows

    def _current_reservations(self, case_id: str) -> List[ReservationMirror]:
        return [
            reservation
            for reservation in self._reservations_for(case_id)
            if not reservation.superseded and reservation.status != "canceled"
        ]

    def _charged_minor(self, case_id: str) -> int:
        total = 0
        for payment in self.config.payments.values():
            if payment.case_id != case_id:
                continue
            if payment.kind == "charge" and payment.status == "succeeded":
                total += payment.amount_minor
        return total

    def _refunded_minor(self, case_id: str) -> int:
        total = 0
        for payment in self.config.payments.values():
            if payment.case_id != case_id:
                continue
            if payment.kind == "refund" and payment.status == "succeeded":
                total += payment.amount_minor
        return total

    def _payments_for(self, case_id: str) -> List[PaymentMirror]:
        rows = [
            payment
            for payment in self.config.payments.values()
            if payment.case_id == case_id
        ]
        rows.sort(key=lambda row: row.payment_reference)
        return rows

    def _admissions_for(self, case_id: str) -> List[AdmissionOrderRecord]:
        rows = [
            order
            for order in self.config.admission_orders.values()
            if order.case_id == case_id
        ]
        rows.sort(key=lambda row: row.order_reference)
        return rows

    def _notices_for(self, case_id: str) -> List[ScheduleChangeNotice]:
        rows = [
            notice
            for notice in self.config.change_notices.values()
            if notice.case_id == case_id
        ]
        rows.sort(key=lambda row: row.notice_reference)
        return rows

    def _revisions_for(self, case_id: str) -> List[ChangeRevision]:
        rows = [
            revision
            for revision in self.config.change_revisions.values()
            if revision.case_id == case_id
        ]
        rows.sort(key=lambda row: row.revision_reference)
        return rows

    def _authorizations_for(self, case_id: str) -> List[BookingAuthorization]:
        rows = [
            authorization
            for authorization in self.config.authorizations.values()
            if authorization.case_id == case_id
        ]
        rows.sort(key=lambda row: row.authorization_reference)
        return rows

    def _itinerary_arrival(
        self, rail: Optional[OfferReference], flight: Optional[OfferReference]
    ) -> datetime:
        arrivals = [
            _parse_instant(offer.arrival_at)
            for offer in (rail, flight)
            if offer is not None
        ]
        return max(arrivals)

    def _version_key(self, version: str) -> tuple:
        tokens = []
        current = ""
        for char in str(version):
            if char.isdigit():
                current += char
            else:
                if current:
                    tokens.append((0, int(current), ""))
                    current = ""
                if char.strip():
                    tokens.append((1, 0, char))
        if current:
            tokens.append((0, int(current), ""))
        return tuple(tokens)

    def _invalidate_acceptance(self, case_id: str) -> None:
        case = self._case(case_id)
        if case is None or case.status not in ("open", "accepted", "authorized"):
            return
        acceptance = self._live_acceptance(case_id)
        if acceptance is None:
            return
        acceptance.status = "invalidated"
        authorization = self._live_authorization(case_id)
        if authorization is not None and (
            authorization.acceptance_reference == acceptance.acceptance_reference
        ):
            authorization.status = "void"
        case = self._case(case_id)
        if case is not None and case.status in ("accepted", "authorized"):
            case.status = "open"
            case.updated_at = self.config.current_time

    # ------------------------------------------------------------------
    # discovery and constraint confirmation
    # ------------------------------------------------------------------
    @tool
    def list_club_members(self) -> dict:
        """List the club members whose trips the coordinator can work on.

        Returns:
            dict: `members`, ordered by member_id, each with member_id, full_name,
            citizenship, email and the saved_payment_method_reference supplied by
            MemberWallet, plus `count`.
        """
        members = [
            self.config.members[key].model_dump()
            for key in sorted(self.config.members)
        ]
        return {"success": True, "members": members, "count": len(members)}

    @tool
    def list_trip_cases(
        self,
        member_id: Optional[str] = None,
        status: Optional[
            Literal[
                "open", "accepted", "authorized", "booked", "change_pending", "canceled"
            ]
        ] = None,
        trip_start_date: Optional[str] = None,
    ) -> dict:
        """List trip cases, optionally filtered by member, status or trip start date.

        Args:
            member_id: Restrict to one member reference from list_club_members.
            status: Restrict to one case lifecycle status.
            trip_start_date: Restrict to cases starting on this YYYY-MM-DD date.

        Returns:
            dict: `cases`, ordered by case_id, each with case_id, member_id,
            member_name, party_size, budget_usd, status, trip dates, arrival_deadline
            and payment_method_reference, plus `count`.
        """
        if status is not None and status not in CASE_STATUSES:
            return self._error(
                "invalid_status",
                f"status {status!r} is not one of {sorted(CASE_STATUSES)}",
            )
        if trip_start_date is not None:
            try:
                _parse_day(trip_start_date)
            except ValueError as exc:
                return self._error("invalid_date", str(exc))
        cases = []
        for case_id in sorted(self.config.trip_cases):
            case = self.config.trip_cases[case_id]
            if member_id is not None and case.member_id != member_id:
                continue
            if status is not None and case.status != status:
                continue
            if trip_start_date is not None and case.trip_start_date != trip_start_date:
                continue
            member = self.config.members.get(case.member_id)
            acceptance = self._live_acceptance(case.case_id)
            cases.append(
                {
                    "case_id": case.case_id,
                    "member_id": case.member_id,
                    "member_name": member.full_name if member else None,
                    "party_size": case.party_size,
                    "budget_usd": case.budget_usd,
                    "status": case.status,
                    "trip_start_date": case.trip_start_date,
                    "trip_end_date": case.trip_end_date,
                    "arrival_deadline": case.arrival_deadline,
                    "payment_method_reference": case.payment_method_reference,
                    "live_acceptance_reference": (
                        acceptance.acceptance_reference if acceptance else None
                    ),
                }
            )
        return {"success": True, "cases": cases, "count": len(cases)}

    @tool
    def get_trip_case(self, case_id: str) -> dict:
        """Read one trip case with its constraints, clearance, bookings and payments.

        Args:
            case_id: Trip-case reference, e.g. from list_trip_cases.

        Returns:
            dict: `case` constraints, `document_clearance`, the live `acceptance`,
            `authorizations`, `reservations`, `admission_orders`, `change_notices`,
            `change_revisions`, `payments`, `reservation_status_counts` (how many
            reservations are confirmed, change_pending, revised or canceled),
            `outstanding_reservation_references` (legs still live when the case is
            canceled) and `totals` (charged_minor, refunded_minor, charged_usd,
            refunded_usd, net_usd).
        """
        case = self._case(case_id)
        if case is None:
            return self._error(
                "unknown_case",
                f"trip case {case_id!r} does not exist; known cases: "
                f"{sorted(self.config.trip_cases)}",
            )
        member = self.config.members.get(case.member_id)
        cleared, clearance_message = self._party_cleared(case)
        acceptance = self._live_acceptance(case.case_id)
        charged = self._charged_minor(case.case_id)
        refunded = self._refunded_minor(case.case_id)
        return {
            "success": True,
            "case": {
                **case.model_dump(),
                "member_name": member.full_name if member else None,
                "member_citizenship": member.citizenship if member else None,
            },
            "document_clearance": {
                "party_size": case.party_size,
                "party_cleared": cleared,
                "detail": clearance_message or None,
                "travelers": [
                    clearance.model_dump()
                    for clearance in self._active_clearances(case.case_id)
                ],
            },
            "acceptance": acceptance.model_dump() if acceptance else None,
            "authorizations": [
                authorization.model_dump()
                for authorization in self._authorizations_for(case.case_id)
            ],
            "reservations": [
                reservation.model_dump()
                for reservation in self._reservations_for(case.case_id)
            ],
            "reservation_status_counts": self._reservation_status_counts(
                case.case_id
            ),
            "outstanding_reservation_references": (
                [
                    reservation.reservation_reference
                    for reservation in self._current_reservations(case.case_id)
                ]
                if case.status == "canceled"
                else []
            ),
            "admission_orders": [
                order.model_dump() for order in self._admissions_for(case.case_id)
            ],
            "change_notices": [
                notice.model_dump() for notice in self._notices_for(case.case_id)
            ],
            "change_revisions": [
                revision.model_dump() for revision in self._revisions_for(case.case_id)
            ],
            "payments": [
                payment.model_dump() for payment in self._payments_for(case.case_id)
            ],
            "totals": {
                "charged_minor": charged,
                "refunded_minor": refunded,
                "charged_usd": _money_text(Decimal(charged) / Decimal(100)),
                "refunded_usd": _money_text(Decimal(refunded) / Decimal(100)),
                "net_usd": _money_text(Decimal(charged - refunded) / Decimal(100)),
            },
        }

    @tool
    def create_trip_case(
        self,
        member_id: str,
        party_size: int,
        budget_usd: float,
        arrival_deadline: str,
        trip_start_date: Optional[str] = None,
        trip_end_date: Optional[str] = None,
        payment_method_reference: Optional[str] = None,
    ) -> dict:
        """Open a new trip case for a member with its budget and arrival deadline.

        Args:
            member_id: Member reference from list_club_members.
            party_size: Number of travelers, at least 1.
            budget_usd: Itinerary budget in USD (rail + flight + lodging).
            arrival_deadline: ISO-8601 instant with offset the party must arrive by.
            trip_start_date: YYYY-MM-DD trip start; defaults to 2026-09-18.
            trip_end_date: YYYY-MM-DD trip end; defaults to 2026-09-20.
            payment_method_reference: MemberWallet saved-method token; defaults to the
            member's saved method. A token MemberWallet does not attribute to this
            member is refused.

        Returns:
            dict: the new `case` including case_id, budget_usd, arrival_deadline,
            status and payment_method_reference.
        """
        member = self.config.members.get(member_id)
        if member is None:
            return self._error(
                "unknown_member",
                f"member {member_id!r} is not a club member; known members: "
                f"{sorted(self.config.members)}",
            )
        if isinstance(party_size, bool) or not isinstance(party_size, int):
            return self._error("invalid_party_size", "party_size must be an integer")
        if party_size < 1:
            return self._error("invalid_party_size", "party_size must be at least 1")
        try:
            budget = _decimal(budget_usd)
        except ValueError as exc:
            return self._error("invalid_budget", str(exc))
        if budget <= 0:
            return self._error("invalid_budget", "budget_usd must be greater than 0")
        try:
            deadline = _parse_instant(arrival_deadline)
            start = _parse_day(trip_start_date) if trip_start_date else _parse_day(TRIP_START)
            end = _parse_day(trip_end_date) if trip_end_date else _parse_day(TRIP_END)
        except ValueError as exc:
            return self._error("invalid_date", str(exc))
        if end < start:
            return self._error(
                "invalid_date",
                f"trip_end_date {end.isoformat()} precedes trip_start_date "
                f"{start.isoformat()}",
            )
        if not (start <= deadline.date() <= end):
            return self._error(
                "invalid_deadline",
                f"arrival_deadline {arrival_deadline!r} must fall between "
                f"{start.isoformat()} and {end.isoformat()}",
            )
        method = payment_method_reference or member.saved_payment_method_reference
        if method != member.saved_payment_method_reference:
            return self._error(
                "payment_method_not_attributed",
                f"payment method {method!r} is not attributed to member "
                f"{member_id!r} by MemberWallet; use "
                f"{member.saved_payment_method_reference!r}",
            )
        case_id = self._alloc("trip_cases", "TC", "case_seq")
        case = TripCase.model_validate(
            {
                "case_id": case_id,
                "member_id": member_id,
                "party_size": party_size,
                "trip_start_date": start.isoformat(),
                "trip_end_date": end.isoformat(),
                "budget_usd": _money_text(budget),
                "arrival_deadline": arrival_deadline,
                "arrival_deadline_utc": _instant_text(deadline),
                "payment_method_reference": method,
                "status": "open",
                "created_at": self.config.current_time,
                "updated_at": self.config.current_time,
            }
        )
        self.config.trip_cases[case_id] = case
        return {"success": True, "case": case.model_dump()}

    @tool
    def confirm_trip_constraints(
        self,
        case_id: str,
        budget_usd: Optional[float] = None,
        arrival_deadline: Optional[str] = None,
        payment_method_reference: Optional[str] = None,
        comparison_currency: Optional[Literal["USD"]] = None,
    ) -> dict:
        """Confirm or correct a case's budget, deadline and saved payment method.

        Args:
            case_id: Trip-case reference.
            budget_usd: Itinerary budget in USD; omit to leave it unchanged.
            arrival_deadline: ISO-8601 instant with offset; omit to leave it unchanged.
            payment_method_reference: MemberWallet saved-method token; refused unless
            MemberWallet attributes it to the case's member.
            comparison_currency: The member comparison currency, USD.

        Returns:
            dict: `case` with budget_usd, comparison_currency, arrival_deadline,
            payment_method_reference, status and `changed` listing the fields updated;
            changing the budget or deadline invalidates a live acceptance.
        """
        case = self._case(case_id)
        if case is None:
            return self._error(
                "unknown_case",
                f"trip case {case_id!r} does not exist; known cases: "
                f"{sorted(self.config.trip_cases)}",
            )
        if case.status in ("booked", "change_pending", "canceled"):
            return self._error(
                "case_not_confirmable",
                f"trip case {case_id!r} has status {case.status!r}; constraints can be "
                f"confirmed only while the case is open, accepted or authorized",
            )
        if comparison_currency is not None and comparison_currency != COMPARISON_CURRENCY:
            return self._error(
                "unsupported_currency",
                f"comparison_currency must be {COMPARISON_CURRENCY!r}; the member budget "
                f"and comparison currency are USD",
            )
        member = self.config.members.get(case.member_id)
        updates: Dict[str, str] = {}
        if budget_usd is not None:
            try:
                budget = _decimal(budget_usd)
            except ValueError as exc:
                return self._error("invalid_budget", str(exc))
            if budget <= 0:
                return self._error("invalid_budget", "budget_usd must be greater than 0")
            updates["budget_usd"] = _money_text(budget)
        if arrival_deadline is not None:
            try:
                deadline = _parse_instant(arrival_deadline)
            except ValueError as exc:
                return self._error("invalid_deadline", str(exc))
            start = _parse_day(case.trip_start_date)
            end = _parse_day(case.trip_end_date)
            if not (start <= deadline.date() <= end):
                return self._error(
                    "invalid_deadline",
                    f"arrival_deadline {arrival_deadline!r} must fall between "
                    f"{start.isoformat()} and {end.isoformat()}",
                )
            updates["arrival_deadline"] = arrival_deadline
            updates["arrival_deadline_utc"] = _instant_text(deadline)
        if payment_method_reference is not None:
            if (
                member is None
                or payment_method_reference != member.saved_payment_method_reference
            ):
                return self._error(
                    "payment_method_not_attributed",
                    f"payment method {payment_method_reference!r} is not attributed to "
                    f"member {case.member_id!r} by MemberWallet; use "
                    f"{member.saved_payment_method_reference if member else None!r}",
                )
            updates["payment_method_reference"] = payment_method_reference
        changed = [
            field
            for field, value in updates.items()
            if getattr(case, field) != value
        ]
        if not changed:
            return {"success": True, "case": case.model_dump(), "changed": []}
        for field, value in updates.items():
            setattr(case, field, value)
        case.updated_at = self.config.current_time
        if any(field in changed for field in ("budget_usd", "arrival_deadline")):
            self._invalidate_acceptance(case.case_id)
        return {"success": True, "case": case.model_dump(), "changed": changed}

    @tool
    def get_conversion_rate(self) -> dict:
        """Read MemberWallet's documented CAD-to-USD comparison rate.

        Returns:
            dict: `conversion_rate` with from_currency CAD, to_currency USD, the decimal
            `rate`, the `rate_reference` stamped on converted offers, the
            `effective_date` and the publishing system.
        """
        return {
            "success": True,
            "conversion_rate": {
                "from_currency": "CAD",
                "to_currency": COMPARISON_CURRENCY,
                "rate": CAD_TO_USD_RATE,
                "rate_reference": RATE_REFERENCE,
                "effective_date": RATE_EFFECTIVE_DATE,
                "published_by": "MemberWallet",
            },
        }

    @tool
    def record_document_clearance(
        self,
        case_id: str,
        traveler_name: str,
        citizenship: str,
        passport_number: str,
        passport_issuing_country: str,
        passport_expiry_date: str,
        checked_at: str,
        evidence_checked: str = "Passport validity through the trip end",
        evidence_checked_at: Optional[str] = None,
    ) -> dict:
        """Record a traveler's passport clearance, superseding any earlier record.

        Args:
            case_id: Trip-case reference.
            traveler_name: Legal name of the traveler being cleared.
            citizenship: Traveler citizenship, e.g. United States.
            passport_number: Passport number; stored masked.
            passport_issuing_country: Issuing country of the passport.
            passport_expiry_date: Passport expiry as YYYY-MM-DD.
            checked_at: ISO-8601 instant the check was performed; not in the future.
            evidence_checked: Description of the evidence reviewed.
            evidence_checked_at: ISO-8601 instant of the evidence; not after checked_at.

        Returns:
            dict: `clearance` with clearance_id, traveler_name, masked passport, expiry,
            clearance_result and superseded predecessor references; a passport expiring
            before the trip end is recorded as refused and blocks acceptance.
        """
        case = self._case(case_id)
        if case is None:
            return self._error(
                "unknown_case",
                f"trip case {case_id!r} does not exist; known cases: "
                f"{sorted(self.config.trip_cases)}",
            )
        if not isinstance(traveler_name, str) or not traveler_name.strip():
            return self._error("invalid_traveler", "traveler_name must be a non-blank name")
        try:
            checked = _parse_instant(checked_at)
            expiry = _parse_day(passport_expiry_date)
            evidence_at = (
                _parse_instant(evidence_checked_at) if evidence_checked_at else checked
            )
        except ValueError as exc:
            return self._error("invalid_date", str(exc))
        if checked > self._now():
            return self._error(
                "future_check",
                f"checked_at {checked_at!r} is later than the current clock "
                f"{self.config.current_time!r}",
            )
        if evidence_at > checked:
            return self._error(
                "evidence_after_check",
                f"evidence_checked_at {evidence_checked_at!r} is later than checked_at "
                f"{checked_at!r}",
            )
        active = self._active_clearances(case.case_id)
        other_names = sorted(
            {
                clearance.traveler_name
                for clearance in active
                if clearance.traveler_name != traveler_name
            }
        )
        if traveler_name not in {c.traveler_name for c in active} and len(
            other_names
        ) >= case.party_size:
            return self._error(
                "party_size_exceeded",
                f"trip case {case.case_id!r} has party_size {case.party_size} and already "
                f"holds clearance for {other_names}; add a traveler only within the "
                f"case party size",
            )
        result = (
            "cleared" if expiry.isoformat() >= case.trip_end_date else "refused"
        )
        superseded = []
        for clearance in active:
            if clearance.traveler_name == traveler_name:
                clearance.superseded = True
                superseded.append(clearance.clearance_id)
        clearance_id = self._alloc("clearances", "CLR", "clearance_seq")
        record = TravelerClearance(
            clearance_id=clearance_id,
            case_id=case.case_id,
            traveler_name=traveler_name,
            citizenship=citizenship,
            passport_number_masked=self._mask(passport_number),
            passport_issuing_country=passport_issuing_country,
            passport_expiry_date=expiry.isoformat(),
            clearance_result=result,
            evidence_checked=evidence_checked,
            checked_at=checked_at,
            superseded=False,
        )
        self.config.clearances[clearance_id] = record
        self._invalidate_acceptance(case.case_id)
        return {
            "success": True,
            "clearance": record.model_dump(),
            "superseded_clearances": superseded,
        }

    # ------------------------------------------------------------------
    # offer comparison
    # ------------------------------------------------------------------
    def _offer_payload(self, offer: OfferReference) -> dict:
        return offer.model_dump()

    @tool
    def register_offer_reference(
        self,
        case_id: str,
        offer_kind: Literal["rail", "flight", "lodging"],
        provider_offer_id: str,
        provider_currency: Literal["CAD", "USD"],
        provider_amount: float,
        departure_at: str,
        arrival_at: str,
        cancellation_rule: str,
        timetable_version: Optional[str] = None,
        feed_start_date: Optional[str] = None,
        feed_end_date: Optional[str] = None,
        free_cancellation_deadline: Optional[str] = None,
        offer_expires_at: Optional[str] = None,
        available: bool = True,
    ) -> dict:
        """Register a provider offer snapshot and fix its USD comparison amount.

        Args:
            case_id: Trip-case reference the offer is compared for.
            offer_kind: rail (RailFinder), flight (AirOffers) or lodging (StayFinder).
            provider_offer_id: The provider's own offer identifier.
            provider_currency: CAD or USD, as the provider quoted it.
            provider_amount: Amount in provider currency, converted once at the
            documented CAD rate and rounded half-up to cents.
            departure_at: ISO-8601 instant with offset the service departs.
            arrival_at: ISO-8601 instant with offset the service arrives.
            cancellation_rule: Provider cancellation terms in words.
            timetable_version: Rail timetable feed version; required for rail.
            feed_start_date: Rail timetable start date as YYYYMMDD.
            feed_end_date: Rail timetable end date as YYYYMMDD.
            free_cancellation_deadline: ISO-8601 instant free cancellation ends.
            offer_expires_at: ISO-8601 instant the provider offer lapses.
            available: Whether the provider still shows the offer as available.

        Returns:
            dict: `offer` with offer_reference, provider, usd_amount, rate_reference,
            provider_amount, service window, timetable_version and availability; pass
            the offer_reference to accept_itinerary.
        """
        case = self._case(case_id)
        if case is None:
            return self._error(
                "unknown_case",
                f"trip case {case_id!r} does not exist; known cases: "
                f"{sorted(self.config.trip_cases)}",
            )
        expected_provider = PROVIDER_BY_KIND.get(offer_kind)
        if expected_provider is None:
            return self._error(
                "invalid_offer_kind",
                f"offer_kind must be one of {sorted(PROVIDER_BY_KIND)}",
            )
        if provider_currency not in ("CAD", "USD"):
            return self._error(
                "unsupported_currency",
                f"provider_currency must be CAD or USD, not {provider_currency!r}",
            )
        if offer_kind == "rail" and (
            timetable_version is None or not str(timetable_version).strip()
        ):
            return self._error(
                "missing_timetable_version",
                "a rail offer must carry the RailFinder timetable version it was "
                "quoted under",
            )
        try:
            amount = _decimal(provider_amount)
        except ValueError as exc:
            return self._error("invalid_amount", str(exc))
        if amount <= 0:
            return self._error(
                "invalid_amount", "provider_amount must be greater than 0"
            )
        try:
            departure = _parse_instant(departure_at)
            arrival = _parse_instant(arrival_at)
            if free_cancellation_deadline is not None:
                _parse_instant(free_cancellation_deadline)
            if offer_expires_at is not None:
                _parse_instant(offer_expires_at)
        except ValueError as exc:
            return self._error("invalid_date", str(exc))
        if arrival <= departure:
            return self._error(
                "invalid_service_window",
                f"arrival_at {arrival_at!r} must be later than departure_at "
                f"{departure_at!r}",
            )
        for label, value in (
            ("feed_start_date", feed_start_date),
            ("feed_end_date", feed_end_date),
        ):
            if value is not None:
                try:
                    _parse_day(
                        f"{value[0:4]}-{value[4:6]}-{value[6:8]}"
                        if len(str(value)) == 8 and str(value).isdigit()
                        else str(value)
                    )
                except ValueError as exc:
                    return self._error(
                        "invalid_date",
                        f"{label} must be a YYYYMMDD date, not {value!r}",
                    )
        reference = self._alloc("offer_references", "OFR", "offer_seq")
        offer = OfferReference(
            offer_reference=reference,
            case_id=case.case_id,
            provider=expected_provider,
            offer_kind=offer_kind,
            provider_offer_id=provider_offer_id,
            provider_currency=provider_currency,
            provider_amount=_money_text(amount),
            usd_amount=_usd_from(provider_currency, amount),
            rate_reference=(
                RATE_REFERENCE if provider_currency == "CAD" else IDENTITY_REFERENCE
            ),
            departure_at=departure_at,
            arrival_at=arrival_at,
            timetable_version=timetable_version,
            feed_start_date=feed_start_date,
            feed_end_date=feed_end_date,
            cancellation_rule=cancellation_rule,
            free_cancellation_deadline=free_cancellation_deadline,
            offer_expires_at=offer_expires_at,
            available=bool(available),
            registered_at=self.config.current_time,
        )
        self.config.offer_references[reference] = offer
        return {"success": True, "offer": self._offer_payload(offer)}

    @tool
    def supersede_offer_reference(
        self, offer_reference: str, reason: str = "provider correction"
    ) -> dict:
        """Retire a wrongly registered offer reference without deleting it.

        Args:
            offer_reference: Offer reference to retire.
            reason: Why the snapshot is being corrected.

        Returns:
            dict: the retired `offer` with superseded true, and `invalidated_acceptance`
            plus `voided_authorization` references when the offer backed a live
            acceptance.
        """
        offer = self._offer(offer_reference)
        if offer is None:
            return self._error(
                "unknown_offer",
                f"offer reference {offer_reference!r} is not registered",
            )
        if offer.superseded:
            return self._error(
                "already_superseded",
                f"offer reference {offer_reference!r} was already superseded",
            )
        backing = [
            reservation
            for reservation in self._reservations_for(offer.case_id)
            if reservation.offer_reference == offer_reference
        ]
        if backing:
            return self._error(
                "offer_backs_reservation",
                f"offer reference {offer_reference!r} backs reservation(s) "
                f"{[row.reservation_reference for row in backing]}; change it only "
                f"through a schedule-change decision",
            )
        acceptance = self._live_acceptance(offer.case_id)
        invalidated = None
        voided = None
        if acceptance is not None and offer_reference in (
            acceptance.rail_offer_reference,
            acceptance.flight_offer_reference,
            acceptance.lodging_offer_reference,
        ):
            invalidated = acceptance.acceptance_reference
            authorization = self._live_authorization(offer.case_id)
            self._invalidate_acceptance(offer.case_id)
            if authorization is not None:
                voided = authorization.authorization_reference
        offer.superseded = True
        offer.superseded_by = reason
        return {
            "success": True,
            "offer": offer.model_dump(),
            "invalidated_acceptance": invalidated,
            "voided_authorization": voided,
        }

    def _evaluate(
        self,
        case: TripCase,
        rail: OfferReference,
        flight: OfferReference,
        lodging: OfferReference,
    ) -> dict:
        total = (
            Decimal(rail.usd_amount)
            + Decimal(flight.usd_amount)
            + Decimal(lodging.usd_amount)
        )
        arrival = self._itinerary_arrival(rail, flight)
        deadline = _parse_instant(case.arrival_deadline)
        budget = Decimal(case.budget_usd or "0")
        headroom = budget - total
        return {
            "total_usd": _money_text(total),
            "arrival_at": _instant_text(arrival),
            "arrival_local": arrival.astimezone(
                timezone(timedelta(hours=-4))
            ).isoformat(),
            "arrival_within_deadline": arrival <= deadline,
            "budget_headroom_usd": _money_text(headroom),
            "within_budget": total <= budget,
        }

    @tool
    def compare_itinerary_options(self, offer_references: List[str]) -> dict:
        """Compare registered offers and price rail+flight+lodging combinations.

        Args:
            offer_references: Offer references from register_offer_reference, all from
            one trip case; superseded references are ignored.

        Returns:
            dict: `offers` with per-offer provider and stored usd_amount, `options`
            ordered by total_usd with each combination's arrival, budget headroom and
            deadline/budget flags, plus `budget_usd` and `arrival_deadline`.
        """
        if not isinstance(offer_references, list) or not offer_references:
            return self._error(
                "invalid_offers", "offer_references must be a non-empty list of references"
            )
        offers: List[OfferReference] = []
        for reference in offer_references:
            if not isinstance(reference, str):
                return self._error(
                    "invalid_offers", f"offer reference {reference!r} is not a string"
                )
            offer = self._offer(reference)
            if offer is None:
                return self._error(
                    "unknown_offer", f"offer reference {reference!r} is not registered"
                )
            if offer.superseded:
                continue
            offers.append(offer)
        if not offers:
            return self._error(
                "no_live_offers",
                "every referenced offer has been superseded; register a current offer",
            )
        case_ids = sorted({offer.case_id for offer in offers})
        if len(case_ids) > 1:
            return self._error(
                "mixed_cases",
                f"offers belong to different trip cases {case_ids}; compare one case "
                f"at a time",
            )
        case = self.config.trip_cases[case_ids[0]]
        by_kind: Dict[str, List[OfferReference]] = {
            "rail": [],
            "flight": [],
            "lodging": [],
        }
        for offer in offers:
            by_kind[offer.offer_kind].append(offer)
        for kind in by_kind:
            by_kind[kind].sort(key=lambda row: row.offer_reference)
        options = []
        for rail in by_kind["rail"]:
            for flight in by_kind["flight"]:
                for lodging in by_kind["lodging"]:
                    evaluated = self._evaluate(case, rail, flight, lodging)
                    options.append(
                        {
                            "rail_offer_reference": rail.offer_reference,
                            "flight_offer_reference": flight.offer_reference,
                            "lodging_offer_reference": lodging.offer_reference,
                            **evaluated,
                        }
                    )
        options.sort(key=lambda row: (Decimal(row["total_usd"]), row["rail_offer_reference"], row["flight_offer_reference"], row["lodging_offer_reference"]))
        return {
            "success": True,
            "case_id": case.case_id,
            "budget_usd": case.budget_usd,
            "comparison_currency": case.comparison_currency,
            "arrival_deadline": case.arrival_deadline,
            "offers": [self._offer_payload(offer) for offer in offers],
            "options": options,
            "option_count": len(options),
        }

    # ------------------------------------------------------------------
    # acceptance and purchase authorization
    # ------------------------------------------------------------------
    @tool
    def accept_itinerary(
        self,
        case_id: str,
        rail_offer_reference: str,
        flight_offer_reference: str,
        lodging_offer_reference: str,
        accepted_by: str = "Club coordinator",
    ) -> dict:
        """Accept one rail, one flight and one lodging offer as the itinerary.

        Args:
            case_id: Trip-case reference.
            rail_offer_reference: Registered rail offer reference.
            flight_offer_reference: Registered flight offer reference.
            lodging_offer_reference: Registered lodging offer reference.
            accepted_by: Coordinator recorded on the acceptance.

        Returns:
            dict: the live `acceptance` with acceptance_reference, total_usd, arrival_at,
            budget_check and deadline_check; pass it to issue_booking_authorization.
        """
        case = self._case(case_id)
        if case is None:
            return self._error(
                "unknown_case",
                f"trip case {case_id!r} does not exist; known cases: "
                f"{sorted(self.config.trip_cases)}",
            )
        if case.status not in ("open", "accepted", "authorized"):
            return self._error(
                "case_not_acceptable",
                f"trip case {case_id!r} has status {case.status!r}; an itinerary can be "
                f"accepted only while the case is open, accepted or authorized",
            )
        selection = {
            "rail": rail_offer_reference,
            "flight": flight_offer_reference,
            "lodging": lodging_offer_reference,
        }
        chosen: Dict[str, OfferReference] = {}
        for kind, reference in selection.items():
            if not isinstance(reference, str):
                return self._error(
                    "invalid_offer", f"{kind} offer reference must be a string"
                )
            offer = self._offer(reference)
            if offer is None:
                return self._error(
                    "unknown_offer", f"offer reference {reference!r} is not registered"
                )
            if offer.case_id != case.case_id:
                return self._error(
                    "offer_wrong_case",
                    f"offer reference {reference!r} belongs to trip case "
                    f"{offer.case_id!r}, not {case.case_id!r}",
                )
            if offer.offer_kind != kind:
                return self._error(
                    "offer_kind_mismatch",
                    f"offer reference {reference!r} is a {offer.offer_kind!r} offer, not "
                    f"{kind!r}",
                )
            if offer.superseded:
                return self._error(
                    "offer_superseded",
                    f"offer reference {reference!r} was superseded; register and select "
                    f"a current offer",
                )
            if not offer.available:
                return self._error(
                    "offer_unavailable",
                    f"provider {offer.provider} reports offer {offer.provider_offer_id!r} "
                    f"as unavailable",
                )
            if offer.offer_expires_at is not None and _parse_instant(
                offer.offer_expires_at
            ) <= self._now():
                return self._error(
                    "offer_expired",
                    f"offer reference {reference!r} expired at "
                    f"{offer.offer_expires_at!r}",
                )
            if kind == "rail":
                if not offer.timetable_version:
                    return self._error(
                        "missing_timetable_version",
                        f"rail offer {reference!r} carries no timetable version",
                    )
                notices = [
                    notice
                    for notice in self._notices_for(case.case_id)
                    if notice.rail_reservation_reference == ""
                    and notice.previous_timetable_version == offer.timetable_version
                ]
                if notices:
                    return self._error(
                        "stale_timetable_version",
                        f"rail offer {reference!r} uses timetable version "
                        f"{offer.timetable_version!r} that RailFinder has replaced with "
                        f"{[n.new_timetable_version for n in notices]}",
                    )
            chosen[kind] = offer
        cleared, clearance_message = self._party_cleared(case)
        if not cleared:
            return self._error("clearance_incomplete", clearance_message)
        evaluated = self._evaluate(
            case, chosen["rail"], chosen["flight"], chosen["lodging"]
        )
        if not evaluated["within_budget"]:
            return self._error(
                "over_budget",
                f"itinerary total USD {evaluated['total_usd']} exceeds budget "
                f"{case.budget_usd}",
            )
        if not evaluated["arrival_within_deadline"]:
            return self._error(
                "deadline_missed",
                f"arrival {evaluated['arrival_at']} is after the arrival deadline "
                f"{case.arrival_deadline}",
            )
        previous = self._live_acceptance(case.case_id)
        previous_authorization = self._live_authorization(case.case_id)
        if previous is not None:
            previous.status = "superseded"
        if previous_authorization is not None:
            previous_authorization.status = "superseded"
        reference = self._alloc("acceptances", "ACC", "acceptance_seq")
        acceptance = ItineraryAcceptance(
            acceptance_reference=reference,
            case_id=case.case_id,
            rail_offer_reference=rail_offer_reference,
            flight_offer_reference=flight_offer_reference,
            lodging_offer_reference=lodging_offer_reference,
            total_usd=evaluated["total_usd"],
            arrival_at=evaluated["arrival_at"],
            budget_check="passed",
            deadline_check="passed",
            accepted_by=accepted_by,
            accepted_at=self.config.current_time,
            status="accepted",
        )
        self.config.acceptances[reference] = acceptance
        case.status = "accepted"
        case.updated_at = self.config.current_time
        return {
            "success": True,
            "acceptance": acceptance.model_dump(),
            "superseded_acceptance": (
                previous.acceptance_reference if previous else None
            ),
            "superseded_authorization": (
                previous_authorization.authorization_reference
                if previous_authorization
                else None
            ),
        }

    @tool
    def issue_booking_authorization(self, case_id: str) -> dict:
        """Issue the single-use BookingDesk purchase authorization for a live acceptance.

        For a case whose accepted timetable change still awaits its revised
        reservations, an unused but expired authorization is replaced by a fresh one
        covering the same change revision, so time passage never strands the change.

        Args:
            case_id: Trip-case reference with a live acceptance, or one in change_pending
            whose accepted change awaits revised reservations.

        Returns:
            dict: `authorization` with authorization_reference, accepted offer
            references, payment_method_reference, authorized_ceiling_usd, issued_at,
            expires_at (24 hours after issue) and status issued; hand the reference to
            the booking desk. An issued authorization that has already expired is
            marked expired and replaced, and on a change_pending case the fresh
            authorization covers the accepted change revision.
        """
        case = self._case(case_id)
        if case is None:
            return self._error(
                "unknown_case",
                f"trip case {case_id!r} does not exist; known cases: "
                f"{sorted(self.config.trip_cases)}",
            )
        change_revision = (
            self._live_change_revision(case.case_id)
            if case.status == "change_pending"
            else None
        )
        acceptance = self._live_acceptance(case.case_id)
        if acceptance is None and change_revision is None:
            return self._error(
                "no_live_acceptance",
                f"trip case {case_id!r} has no live acceptance; accept an itinerary first",
            )
        if case.status not in ("accepted", "authorized", "change_pending"):
            return self._error(
                "case_not_authorizable",
                f"trip case {case_id!r} has status {case.status!r}",
            )
        if case.status == "change_pending" and change_revision is None:
            return self._error(
                "change_decision_pending",
                f"trip case {case_id!r} awaits a decision on an open schedule-change "
                f"notice; decide_change first, then issue the replacement "
                f"authorization",
            )
        cleared, clearance_message = self._party_cleared(case)
        if not cleared:
            return self._error("clearance_incomplete", clearance_message)
        member = self.config.members.get(case.member_id)
        if case.payment_method_reference is None or member is None:
            return self._error(
                "payment_method_missing",
                f"trip case {case_id!r} has no confirmed saved payment method; call "
                f"confirm_trip_constraints first",
            )
        if case.payment_method_reference != member.saved_payment_method_reference:
            return self._error(
                "payment_method_not_attributed",
                f"trip case {case_id!r} names method "
                f"{case.payment_method_reference!r}, which MemberWallet does not "
                f"attribute to member {case.member_id!r}",
            )
        if change_revision is not None:
            target_offers = list(change_revision.replacement_offer_references)
            ceiling = change_revision.revised_total_usd
        else:
            target_offers = [
                acceptance.rail_offer_reference,
                acceptance.flight_offer_reference,
                acceptance.lodging_offer_reference,
            ]
            ceiling = acceptance.total_usd
        for reference in target_offers:
            offer = self._offer(reference)
            if offer is None or offer.superseded or not offer.available:
                return self._error(
                    "acceptance_stale",
                    f"authorized offer {reference!r} is no longer live; accept the "
                    f"itinerary again",
                )
        existing = self._live_authorization(case.case_id)
        expired_existing = None
        if existing is not None:
            if self._authorization_usable(existing):
                return self._error(
                    "authorization_exists",
                    f"trip case {case_id!r} already has issued authorization "
                    f"{existing.authorization_reference!r}; void it before issuing "
                    f"another",
                )
            expired_existing = existing
        if change_revision is not None:
            previous_authorization = self.config.authorizations.get(
                change_revision.replacement_authorization_reference or ""
            )
            acceptance_reference = (
                previous_authorization.acceptance_reference
                if previous_authorization is not None
                else (
                    acceptance.acceptance_reference
                    if acceptance is not None
                    else "CHANGE-" + change_revision.revision_reference
                )
            )
        else:
            acceptance_reference = acceptance.acceptance_reference
        now = self._now()
        reference = self._alloc("authorizations", "AUTH", "authorization_seq")
        authorization = BookingAuthorization(
            authorization_reference=reference,
            case_id=case.case_id,
            acceptance_reference=acceptance_reference,
            offer_references=target_offers,
            payment_method_reference=case.payment_method_reference,
            authorized_ceiling_usd=ceiling,
            issued_at=self.config.current_time,
            expires_at=_instant_text(now + timedelta(hours=AUTHORIZATION_HOURS)),
            status="issued",
            consumer="BookingDesk",
        )
        if expired_existing is not None:
            expired_existing.status = "expired"
        self.config.authorizations[reference] = authorization
        if change_revision is not None:
            change_revision.replacement_authorization_reference = reference
        else:
            case.status = "authorized"
        case.updated_at = self.config.current_time
        return {"success": True, "authorization": authorization.model_dump()}

    @tool
    def void_booking_authorization(
        self, authorization_reference: str, reason: str = "issued in error"
    ) -> dict:
        """Void an authorization BookingDesk has not yet used.

        Args:
            authorization_reference: Authorization reference from
            issue_booking_authorization.
            reason: Why the authorization is voided.

        Returns:
            dict: the voided `authorization` with status void and `voided_at`; a used,
            superseded or already void authorization is refused.
        """
        authorization = self.config.authorizations.get(authorization_reference)
        if authorization is None:
            return self._error(
                "unknown_authorization",
                f"authorization {authorization_reference!r} does not exist",
            )
        if authorization.status != "issued":
            return self._error(
                "authorization_not_voidable",
                f"authorization {authorization_reference!r} has status "
                f"{authorization.status!r} and cannot be voided",
            )
        authorization.status = "void"
        case = self._case(authorization.case_id)
        if case is not None and case.status == "authorized":
            case.status = "accepted"
            case.updated_at = self.config.current_time
        return {
            "success": True,
            "authorization": authorization.model_dump(),
            "reason": reason,
            "voided_at": self.config.current_time,
        }

    # ------------------------------------------------------------------
    # post-purchase recording and read-back
    # ------------------------------------------------------------------
    def _payment_from_payload(
        self,
        case: TripCase,
        payload: object,
        allowed_method: Optional[str],
        staged: Dict[str, PaymentMirror],
    ):
        if not isinstance(payload, dict):
            return None, self._error(
                "invalid_payment", "each reported payment must be a JSON object"
            )
        lookup: Dict[str, PaymentMirror] = dict(self.config.payments)
        lookup.update(staged)
        reference = payload.get("payment_reference")
        if not isinstance(reference, str) or not reference.strip():
            return None, self._error(
                "invalid_payment", "payment_reference must be a non-blank string"
            )
        if reference in lookup:
            return None, self._error(
                "duplicate_payment",
                f"payment {reference!r} is already recorded; report each MemberWallet "
                f"record once",
            )
        kind = payload.get("kind")
        if kind not in ("charge", "refund"):
            return None, self._error(
                "invalid_payment",
                f"payment {reference!r}: kind must be 'charge' or 'refund', not {kind!r}",
            )
        amount = payload.get("amount_minor")
        if isinstance(amount, bool) or not isinstance(amount, int):
            return None, self._error(
                "invalid_amount",
                f"payment {reference!r}: amount_minor must be an integer number of "
                f"minor units as MemberWallet reports it",
            )
        if amount < 0 or (kind == "charge" and amount == 0):
            return None, self._error(
                "invalid_amount",
                f"payment {reference!r}: a {kind} amount_minor must be "
                f"{'positive' if kind == 'charge' else 'non-negative'}",
            )
        currency = payload.get("currency")
        if not isinstance(currency, str) or currency.lower() not in ("usd", "cad"):
            return None, self._error(
                "invalid_currency",
                f"payment {reference!r}: currency must be 'usd' or 'cad' in lowercase",
            )
        status = payload.get("status")
        allowed_statuses = (
            PAYMENT_INTENT_STATUSES if kind == "charge" else REFUND_STATUSES
        )
        if status not in allowed_statuses:
            return None, self._error(
                "invalid_payment_status",
                f"payment {reference!r}: a {kind} status must be one of "
                f"{allowed_statuses}, not {status!r}",
            )
        method = payload.get("payment_method_reference")
        intent = payload.get("payment_intent_reference")
        settles = payload.get("settles_reference")
        if kind == "charge":
            if not isinstance(method, str) or not method.strip():
                return None, self._error(
                    "invalid_payment",
                    f"payment {reference!r}: payment_method_reference is required for a "
                    f"charge",
                )
            if allowed_method is not None and method != allowed_method:
                return None, self._error(
                    "different_payment_method",
                    f"payment {reference!r} charges method {method!r} but the "
                    f"authorization names {allowed_method!r}; a different method needs "
                    f"a new acceptance and authorization",
                )
            if intent is not None:
                return None, self._error(
                    "invalid_payment",
                    f"payment {reference!r}: a charge must not name a "
                    f"payment_intent_reference",
                )
        else:
            if not isinstance(intent, str) or not intent.strip():
                return None, self._error(
                    "invalid_payment",
                    f"payment {reference!r}: a refund must name the charge it settles in "
                    f"payment_intent_reference",
                )
            charge = lookup.get(intent)
            if charge is None or charge.kind != "charge":
                return None, self._error(
                    "unknown_charge",
                    f"payment {reference!r}: payment_intent_reference {intent!r} must name "
                    f"a recorded charge",
                )
            already = sum(
                row.amount_minor
                for row in lookup.values()
                if row.kind == "refund"
                and row.payment_intent_reference == intent
                and row.status not in ("failed", "canceled")
            )
            if already + amount > charge.amount_minor:
                return None, self._error(
                    "refund_exceeds_charge",
                    f"payment {reference!r}: refunds against charge {intent!r} would total "
                    f"{already + amount} minor units, above its {charge.amount_minor}",
                )
            method = charge.payment_method_reference
            if not isinstance(settles, str) or not settles.strip():
                settles = charge.settles_reference
        if not isinstance(settles, str) or not settles.strip():
            return None, self._error(
                "invalid_payment",
                f"payment {reference!r}: settles_reference must name the reservation or "
                f"admission order the money settles",
            )
        record = PaymentMirror(
            payment_reference=reference,
            case_id=case.case_id,
            kind=kind,
            amount_minor=amount,
            currency=currency.lower(),
            status=status,
            payment_method_reference=method,
            settles_reference=settles,
            payment_intent_reference=intent if kind == "refund" else None,
            reported_at=self.config.current_time,
        )
        return record, None

    def _reservation_from_payload(
        self,
        case: TripCase,
        authorization: BookingAuthorization,
        payload: object,
        staged: Dict[str, ReservationMirror],
        allow_replace: bool,
        staged_payments: Optional[Dict[str, PaymentMirror]] = None,
    ):
        staged_payments = staged_payments or {}
        if not isinstance(payload, dict):
            return None, self._error(
                "invalid_reservation", "each reported reservation must be a JSON object"
            )
        reference = payload.get("reservation_reference")
        if not isinstance(reference, str) or not reference.strip():
            return None, self._error(
                "invalid_reservation", "reservation_reference must be a non-blank string"
            )
        existing = self.config.reservations.get(reference)
        status = payload.get("status")
        if existing is not None and status == "confirmed" and existing.status == "canceled":
            return None, self._error(
                "canceled_reservation_confirmed",
                f"reservation {reference!r} is recorded as canceled; a later report cannot "
                f"confirm it",
            )
        if existing is not None or reference in staged:
            return None, self._error(
                "duplicate_reservation",
                f"reservation reference {reference!r} is already recorded; a revised "
                f"reservation needs its own reference and "
                f"replaces_reservation_reference",
            )
        kind = payload.get("kind")
        if kind not in ("rail", "flight", "lodging"):
            return None, self._error(
                "invalid_reservation",
                f"reservation {reference!r}: kind must be rail, flight or lodging",
            )
        offer_reference = payload.get("offer_reference")
        if not isinstance(offer_reference, str) or not offer_reference.strip():
            return None, self._error(
                "invalid_reservation",
                f"reservation {reference!r}: offer_reference is required",
            )
        if offer_reference not in authorization.offer_references:
            return None, self._error(
                "offer_not_authorized",
                f"reservation {reference!r} names offer {offer_reference!r} outside "
                f"authorization {authorization.authorization_reference!r}, which covers "
                f"{authorization.offer_references}",
            )
        offer = self._offer(offer_reference)
        if offer is None:
            return None, self._error(
                "unknown_offer",
                f"reservation {reference!r}: offer {offer_reference!r} is not registered",
            )
        if offer.offer_kind != kind:
            return None, self._error(
                "offer_kind_mismatch",
                f"reservation {reference!r} is a {kind} reservation but offer "
                f"{offer_reference!r} is a {offer.offer_kind} offer",
            )
        if status not in RESERVATION_STATUSES:
            return None, self._error(
                "invalid_reservation_status",
                f"reservation {reference!r}: status must be one of "
                f"{RESERVATION_STATUSES}, not {status!r}",
            )
        try:
            amount = _decimal(payload.get("amount_usd"))
        except ValueError as exc:
            return None, self._error(
                "invalid_amount", f"reservation {reference!r}: amount_usd {exc}"
            )
        if amount < 0:
            return None, self._error(
                "invalid_amount",
                f"reservation {reference!r}: amount_usd must be non-negative",
            )
        payment_reference = payload.get("payment_reference")
        if payment_reference is not None:
            if not isinstance(payment_reference, str) or not payment_reference.strip():
                return None, self._error(
                    "invalid_payment",
                    f"reservation {reference!r}: payment_reference must be a non-blank "
                    f"string",
                )
            if (
                payment_reference not in self.config.payments
                and payment_reference not in staged_payments
            ):
                return None, self._error(
                    "unknown_payment",
                    f"reservation {reference!r}: payment_reference "
                    f"{payment_reference!r} is not a recorded payment",
                )
        payment_status = payload.get("payment_status")
        if payment_status is not None and payment_status not in PAYMENT_INTENT_STATUSES:
            return None, self._error(
                "invalid_payment_status",
                f"reservation {reference!r}: payment_status must be one of "
                f"{PAYMENT_INTENT_STATUSES}",
            )
        timetable_version = payload.get("timetable_version")
        if kind == "rail":
            if timetable_version is None:
                timetable_version = offer.timetable_version
            elif timetable_version != offer.timetable_version:
                return None, self._error(
                    "timetable_version_mismatch",
                    f"reservation {reference!r}: timetable_version "
                    f"{timetable_version!r} does not match rail offer "
                    f"{offer_reference!r} version {offer.timetable_version!r}",
                )
        confirmed_at = payload.get("confirmed_at")
        if confirmed_at is None:
            confirmed_at = self.config.current_time
        else:
            try:
                moment = _parse_instant(confirmed_at)
            except ValueError as exc:
                return None, self._error(
                    "invalid_date", f"reservation {reference!r}: confirmed_at {exc}"
                )
            if moment > self._now():
                return None, self._error(
                    "future_timestamp",
                    f"reservation {reference!r}: confirmed_at {confirmed_at!r} is later "
                    f"than the current clock {self.config.current_time!r}",
                )
        replaces = payload.get("replaces_reservation_reference")
        if replaces is not None:
            if not isinstance(replaces, str) or not replaces.strip():
                return None, self._error(
                    "invalid_reservation",
                    f"reservation {reference!r}: replaces_reservation_reference must be "
                    f"a non-blank string",
                )
            if not allow_replace:
                return None, self._error(
                    "replacement_not_allowed",
                    f"reservation {reference!r} replaces {replaces!r}, which only a "
                    f"schedule-change decision may do",
                )
            previous = self.config.reservations.get(replaces)
            if previous is None or previous.case_id != case.case_id:
                return None, self._error(
                    "unknown_reservation",
                    f"reservation {reference!r}: replaces_reservation_reference "
                    f"{replaces!r} is not a reservation on trip case {case.case_id!r}",
                )
            if previous.kind != kind:
                return None, self._error(
                    "replacement_kind_mismatch",
                    f"reservation {reference!r} is {kind} but replaces {replaces!r} which "
                    f"is {previous.kind}",
                )
            if previous.superseded:
                return None, self._error(
                    "already_replaced",
                    f"reservation {replaces!r} was already replaced",
                )
        if replaces is None and status in ("confirmed", "revised"):
            live = [
                other.reservation_reference
                for other in self._current_reservations(case.case_id)
                if other.kind == kind
            ] + [
                other.reservation_reference
                for other in staged.values()
                if other.kind == kind
            ]
            if live:
                return None, self._error(
                    "kind_already_reserved",
                    f"reservation {reference!r} is a {kind} reservation but trip case "
                    f"{case.case_id!r} already holds live {kind} reservation(s) "
                    f"{live}; a replacement must set "
                    f"replaces_reservation_reference",
                )
        record = ReservationMirror(
            reservation_reference=reference,
            case_id=case.case_id,
            kind=kind,
            offer_reference=offer_reference,
            authorization_reference=authorization.authorization_reference,
            status=status,
            amount_usd=_money_text(amount),
            payment_reference=payment_reference,
            payment_status=payment_status,
            timetable_version=timetable_version,
            confirmed_at=confirmed_at,
            reported_at=self.config.current_time,
            superseded=False,
            replaces_reservation_reference=replaces,
        )
        return record, None

    def _apply_booking(
        self,
        case: TripCase,
        authorization: BookingAuthorization,
        ceiling: Decimal,
        reservation_payloads: List[object],
        payment_payloads: List[object],
        allow_replace: bool,
    ):
        staged_payments: Dict[str, PaymentMirror] = {}
        for payload in payment_payloads:
            record, error = self._payment_from_payload(
                case, payload, authorization.payment_method_reference, staged_payments
            )
            if error is not None:
                return None, error
            staged_payments[record.payment_reference] = record
        staged_reservations: Dict[str, ReservationMirror] = {}
        for payload in reservation_payloads:
            record, error = self._reservation_from_payload(
                case,
                authorization,
                payload,
                staged_reservations,
                allow_replace,
                staged_payments,
            )
            if error is not None:
                return None, error
            staged_reservations[record.reservation_reference] = record
        replaced = {
            row.replaces_reservation_reference
            for row in staged_reservations.values()
            if row.replaces_reservation_reference
        }
        running = Decimal("0")
        for reservation in self._current_reservations(case.case_id):
            if reservation.reservation_reference in replaced:
                continue
            running += Decimal(reservation.amount_usd)
        for reservation in staged_reservations.values():
            if reservation.status == "canceled":
                continue
            running += Decimal(reservation.amount_usd)
        if running > ceiling:
            return None, self._error(
                "exceeds_authorization_ceiling",
                f"recorded reservations for trip case {case.case_id!r} would total USD "
                f"{_money_text(running)}, above the authorized ceiling "
                f"{_money_text(ceiling)}; a higher amount needs a new acceptance and "
                f"authorization",
            )
        for reservation in staged_reservations.values():
            if reservation.replaces_reservation_reference:
                previous = self.config.reservations[
                    reservation.replaces_reservation_reference
                ]
                previous.superseded = True
                previous.status = "revised"
        for record in staged_payments.values():
            self.config.payments[record.payment_reference] = record
        for record in staged_reservations.values():
            self.config.reservations[record.reservation_reference] = record
        if authorization.status == "issued":
            authorization.status = "used"
        kinds = {
            reservation.kind
            for reservation in self._current_reservations(case.case_id)
        }
        if case.status != "canceled" and {"rail", "flight", "lodging"} <= kinds:
            case.status = "booked"
        case.updated_at = self.config.current_time
        return (
            {
                "reservations": [
                    row.model_dump() for row in staged_reservations.values()
                ],
                "payments": [row.model_dump() for row in staged_payments.values()],
                "replaced_reservations": sorted(replaced),
            },
            None,
        )

    @tool
    def record_booking_result(
        self,
        case_id: str,
        authorization_reference: str,
        reservations: List[Dict[str, JsonValue]],
        payments: Optional[List[Dict[str, JsonValue]]] = None,
    ) -> dict:
        """Record the reservations and payments BookingDesk reports after purchase.

        Args:
            case_id: Trip-case reference.
            authorization_reference: The single-use authorization BookingDesk used.
            reservations: One object per rail, flight and lodging reservation, with
            reservation_reference, kind, offer_reference (must be in the authorization),
            status (confirmed, change_pending, revised or canceled), amount_usd,
            payment_reference, payment_status, timetable_version (rail), confirmed_at
            and, for a revised leg, replaces_reservation_reference. Only one live
            reservation per kind is kept, so a confirmed revised leg must name the
            reservation it replaces.
            payments: MemberWallet charge/refund records, each with payment_reference,
            kind, amount_minor (integer minor units), currency, status,
            payment_method_reference, settles_reference and, for refunds,
            payment_intent_reference.

        Returns:
            dict: the recorded `reservations` and `payments` with their amounts and
            statuses, `case_status`, and the authorization status; read the case back
            with get_trip_case.
        """
        case = self._case(case_id)
        if case is None:
            return self._error(
                "unknown_case",
                f"trip case {case_id!r} does not exist; known cases: "
                f"{sorted(self.config.trip_cases)}",
            )
        if case.status == "canceled":
            cancellations_only = isinstance(reservations, list) and reservations and all(
                isinstance(row, dict)
                and row.get("status") == "canceled"
                and isinstance(row.get("replaces_reservation_reference"), str)
                for row in reservations
            )
            if not cancellations_only:
                return self._error(
                    "case_canceled",
                    f"trip case {case_id!r} is canceled; only the cancellation of its "
                    f"remaining live reservations can be reported, each naming the "
                    f"reservation it cancels in replaces_reservation_reference",
                )
            if payments:
                for row in payments:
                    if isinstance(row, dict) and row.get("kind") == "charge":
                        return self._error(
                            "invalid_payment",
                            f"trip case {case_id!r} is canceled; a cancellation report "
                            f"records refunds, not charges",
                        )
        authorization = self.config.authorizations.get(authorization_reference)
        if authorization is None:
            return self._error(
                "unknown_authorization",
                f"authorization {authorization_reference!r} does not exist",
            )
        if authorization.case_id != case.case_id:
            return self._error(
                "authorization_wrong_case",
                f"authorization {authorization_reference!r} belongs to trip case "
                f"{authorization.case_id!r}, not {case.case_id!r}",
            )
        if authorization.status in ("void", "superseded", "expired"):
            return self._error(
                "authorization_not_usable",
                f"authorization {authorization_reference!r} has status "
                f"{authorization.status!r}; obtain a current authorization first",
            )
        if self._now() > _parse_instant(authorization.expires_at):
            return self._error(
                "authorization_expired",
                f"authorization {authorization_reference!r} expired at "
                f"{authorization.expires_at!r}; call issue_booking_authorization to "
                f"obtain a fresh authorization before reporting reservations",
            )
        if not isinstance(reservations, list) or not reservations:
            return self._error(
                "invalid_reservation",
                "reservations must be a non-empty list of reported reservation objects",
            )
        if payments is not None and not isinstance(payments, list):
            return self._error(
                "invalid_payment", "payments must be a list of reported payment objects"
            )
        result, error = self._apply_booking(
            case,
            authorization,
            Decimal(authorization.authorized_ceiling_usd),
            reservations,
            payments or [],
            case.status in ("change_pending", "canceled"),
        )
        if error is not None:
            return error
        return {
            "success": True,
            "case_id": case.case_id,
            "case_status": case.status,
            "authorization_status": authorization.status,
            **result,
        }

    def _admission_payment(
        self, case: TripCase, payload: Optional[dict]
    ):
        if payload is None:
            return None, None
        staged: Dict[str, PaymentMirror] = {}
        record, error = self._payment_from_payload(
            case, payload, case.payment_method_reference, staged
        )
        if error is not None:
            return None, error
        if record.kind != "charge":
            return None, self._error(
                "invalid_payment",
                "an admission order request records a charge; report a refund through "
                "record_admission_update",
            )
        return record, None

    @tool
    def request_admission_order(
        self,
        case_id: str,
        order_reference: str,
        venue: str,
        visit_date: str,
        party_size: int,
        amount_usd: float,
        order_status: Literal["requested", "confirmed"] = "requested",
        payment_reference: Optional[str] = None,
        payment_status: Optional[str] = None,
        payment: Optional[Dict[str, JsonValue]] = None,
    ) -> dict:
        """Record the attraction admission order AdmissionDesk returns for the trip.

        Args:
            case_id: Trip-case reference.
            order_reference: AdmissionDesk's order reference, kept unchanged.
            venue: Attraction name.
            visit_date: Visit date as YYYY-MM-DD within the case trip dates.
            party_size: Number of admissions; must equal the case party size.
            amount_usd: Admission total in USD, excluded from the itinerary budget.
            order_status: Status AdmissionDesk reports, requested or confirmed.
            payment_reference: MemberWallet payment reference for the admission.
            payment_status: Payment Intent status MemberWallet reports.
            payment: Optional MemberWallet charge object to record, with
            payment_reference, kind charge, amount_minor, currency, status,
            payment_method_reference and settles_reference.

        Returns:
            dict: the recorded `admission_order` with order_reference, visit_date,
            party_size, amount_usd, payment_reference, payment_status and order_status;
            it appears beside the travel reservations in get_trip_case.
        """
        case = self._case(case_id)
        if case is None:
            return self._error(
                "unknown_case",
                f"trip case {case_id!r} does not exist; known cases: "
                f"{sorted(self.config.trip_cases)}",
            )
        if not isinstance(order_reference, str) or not order_reference.strip():
            return self._error(
                "invalid_order", "order_reference must be a non-blank string"
            )
        if order_reference in self.config.admission_orders:
            return self._error(
                "duplicate_order",
                f"admission order {order_reference!r} is already recorded; report a "
                f"change through record_admission_update",
            )
        try:
            visit = _parse_day(visit_date)
        except ValueError as exc:
            return self._error("invalid_date", str(exc))
        start = _parse_day(case.trip_start_date)
        end = _parse_day(case.trip_end_date)
        if not (start <= visit <= end):
            return self._error(
                "visit_date_outside_trip",
                f"visit_date {visit_date!r} must fall between {start.isoformat()} and "
                f"{end.isoformat()}",
            )
        if isinstance(party_size, bool) or not isinstance(party_size, int):
            return self._error("invalid_party_size", "party_size must be an integer")
        if party_size != case.party_size:
            return self._error(
                "party_size_mismatch",
                f"admission party_size {party_size} must equal the trip case party size "
                f"{case.party_size}",
            )
        try:
            amount = _decimal(amount_usd)
        except ValueError as exc:
            return self._error("invalid_amount", str(exc))
        if amount <= 0:
            return self._error("invalid_amount", "amount_usd must be greater than 0")
        if order_status not in ("requested", "confirmed"):
            return self._error(
                "invalid_order_status",
                f"order_status must be requested or confirmed, not {order_status!r}",
            )
        record, error = self._admission_payment(case, payment)
        if error is not None:
            return error
        if record is not None:
            payment_reference = record.payment_reference
            payment_status = record.status
        if payment_status is not None and payment_status not in PAYMENT_INTENT_STATUSES:
            return self._error(
                "invalid_payment_status",
                f"payment_status must be one of {PAYMENT_INTENT_STATUSES}, not "
                f"{payment_status!r}",
            )
        if payment_reference is not None and (
            not isinstance(payment_reference, str) or not payment_reference.strip()
        ):
            return self._error(
                "invalid_payment", "payment_reference must be a non-blank string"
            )
        order = AdmissionOrderRecord(
            order_reference=order_reference,
            case_id=case.case_id,
            venue=venue,
            visit_date=visit.isoformat(),
            party_size=party_size,
            amount_usd=_money_text(amount),
            payment_reference=payment_reference,
            payment_status=payment_status,
            order_status=order_status,
            reported_at=self.config.current_time,
        )
        if record is not None:
            self.config.payments[record.payment_reference] = record
        self.config.admission_orders[order_reference] = order
        case.updated_at = self.config.current_time
        return {
            "success": True,
            "admission_order": order.model_dump(),
            "payment": record.model_dump() if record else None,
        }

    @tool
    def record_admission_update(
        self,
        case_id: str,
        order_reference: str,
        order_status: Literal["requested", "confirmed", "amended", "canceled"],
        replacement_order_reference: Optional[str] = None,
        party_size: Optional[int] = None,
        amount_usd: Optional[float] = None,
        payment_reference: Optional[str] = None,
        payment_status: Optional[str] = None,
        refund: Optional[Dict[str, JsonValue]] = None,
    ) -> dict:
        """Record an AdmissionDesk amendment or cancellation against the same order.

        Args:
            case_id: Trip-case reference.
            order_reference: Original admission order reference, retained unchanged.
            order_status: amended or canceled, or a corrected requested/confirmed.
            replacement_order_reference: AdmissionDesk's replacement order reference,
            recorded on this order as replacement_order_reference while the original
            order reference stays unchanged.
            party_size: Corrected party size; must equal the case party size.
            amount_usd: Corrected admission total in USD.
            payment_reference: Replacement MemberWallet payment reference.
            payment_status: Payment Intent status for the replacement payment.
            refund: Optional MemberWallet refund object against the original charge,
            with payment_reference, kind refund, amount_minor, currency, status and
            payment_intent_reference.

        Returns:
            dict: the updated `admission_order` keeping the original order_reference,
            with order_status, replacement_order_reference (the replacement order
            AdmissionDesk issued, if any), refund_reference and any recorded `refund`.
        """
        case = self._case(case_id)
        if case is None:
            return self._error(
                "unknown_case",
                f"trip case {case_id!r} does not exist; known cases: "
                f"{sorted(self.config.trip_cases)}",
            )
        order = self.config.admission_orders.get(order_reference)
        if order is None or order.case_id != case.case_id:
            return self._error(
                "unknown_order",
                f"admission order {order_reference!r} is not recorded on trip case "
                f"{case_id!r}",
            )
        if order_status not in ("requested", "confirmed", "amended", "canceled"):
            return self._error(
                "invalid_order_status",
                f"order_status must be requested, confirmed, amended or canceled, not "
                f"{order_status!r}",
            )
        updates: Dict[str, object] = {}
        if party_size is not None:
            if isinstance(party_size, bool) or not isinstance(party_size, int):
                return self._error("invalid_party_size", "party_size must be an integer")
            if party_size != case.party_size:
                return self._error(
                    "party_size_mismatch",
                    f"admission party_size {party_size} must equal the trip case party "
                    f"size {case.party_size}; correct the case party size first",
                )
            updates["party_size"] = party_size
        if amount_usd is not None:
            try:
                amount = _decimal(amount_usd)
            except ValueError as exc:
                return self._error("invalid_amount", str(exc))
            if amount < 0:
                return self._error(
                    "invalid_amount", "amount_usd must be non-negative"
                )
            updates["amount_usd"] = _money_text(amount)
        if replacement_order_reference is not None:
            if not isinstance(replacement_order_reference, str) or not (
                replacement_order_reference.strip()
            ):
                return self._error(
                    "invalid_order",
                    "replacement_order_reference must be a non-blank string",
                )
            if replacement_order_reference == order_reference:
                return self._error(
                    "invalid_order",
                    "replacement_order_reference must differ from the original order "
                    "reference, which is retained",
                )
            updates["replacement_order_reference"] = replacement_order_reference
            if replacement_order_reference in self.config.admission_orders:
                return self._error(
                    "duplicate_order",
                    f"replacement order {replacement_order_reference!r} is already "
                    f"recorded as its own order",
                )
        if payment_status is not None and payment_status not in PAYMENT_INTENT_STATUSES:
            return self._error(
                "invalid_payment_status",
                f"payment_status must be one of {PAYMENT_INTENT_STATUSES}",
            )
        if payment_reference is not None and (
            not isinstance(payment_reference, str) or not payment_reference.strip()
        ):
            return self._error(
                "invalid_payment", "payment_reference must be a non-blank string"
            )
        staged: Dict[str, PaymentMirror] = {}
        refund_record = None
        if refund is not None:
            refund_record, error = self._payment_from_payload(
                case, refund, case.payment_method_reference, staged
            )
            if error is not None:
                return error
            if refund_record.kind != "refund":
                return self._error(
                    "invalid_payment",
                    "record_admission_update records a refund; report a charge through "
                    "request_admission_order",
                )
        new_status = order_status
        order.order_status = new_status
        for field, value in updates.items():
            setattr(order, field, value)
        if payment_reference is not None:
            order.payment_reference = payment_reference
        if payment_status is not None:
            order.payment_status = payment_status
        if refund_record is not None:
            self.config.payments[refund_record.payment_reference] = refund_record
            order.refund_reference = refund_record.payment_reference
        order.reported_at = self.config.current_time
        case.updated_at = self.config.current_time
        return {
            "success": True,
            "admission_order": order.model_dump(),
            "refund": refund_record.model_dump() if refund_record else None,
        }

    # ------------------------------------------------------------------
    # timetable-change handling
    # ------------------------------------------------------------------
    def _rail_reservation(self, case_id: str, reference: str):
        reservation = self.config.reservations.get(reference)
        if reservation is None or reservation.case_id != case_id:
            return None
        if reservation.kind != "rail":
            return None
        return reservation

    @tool
    def record_schedule_change_notice(
        self,
        case_id: str,
        rail_reservation_reference: str,
        previous_timetable_version: str,
        new_timetable_version: str,
        effect: Literal[
            "NO_SERVICE",
            "REDUCED_SERVICE",
            "SIGNIFICANT_DELAYS",
            "DETOUR",
            "ADDITIONAL_SERVICE",
            "MODIFIED_SERVICE",
            "STOP_MOVED",
            "OTHER_EFFECT",
            "NO_EFFECT",
            "UNKNOWN_EFFECT",
        ],
        published_at: str,
        decision_deadline: str,
        summary: str,
        schedule_relationship: Optional[
            Literal[
                "SCHEDULED", "ADDED", "UNSCHEDULED", "CANCELED", "DUPLICATED", "DELETED"
            ]
        ] = None,
    ) -> dict:
        """Record a RailFinder timetable-version change against a booked rail leg.

        Args:
            case_id: Trip-case reference.
            rail_reservation_reference: The booked rail reservation the change affects.
            previous_timetable_version: Version the reservation was booked under.
            new_timetable_version: RailFinder's newer published version.
            effect: GTFS-Realtime alert effect, e.g. NO_SERVICE or SIGNIFICANT_DELAYS.
            published_at: ISO-8601 instant RailFinder published the change.
            decision_deadline: ISO-8601 instant by which a replacement must be accepted.
            summary: Short description of the change.
            schedule_relationship: Optional GTFS-Realtime trip schedule relationship.

        Returns:
            dict: the `notice` with notice_reference, versions, effect, published_at,
            decision_deadline and status open, plus `superseded_notice`; the rail
            reservation becomes change_pending.
        """
        case = self._case(case_id)
        if case is None:
            return self._error(
                "unknown_case",
                f"trip case {case_id!r} does not exist; known cases: "
                f"{sorted(self.config.trip_cases)}",
            )
        reservation = self._rail_reservation(case.case_id, rail_reservation_reference)
        if reservation is None:
            return self._error(
                "unknown_rail_reservation",
                f"{rail_reservation_reference!r} is not a rail reservation on trip case "
                f"{case_id!r}; booked rail legs: "
                f"{[row.reservation_reference for row in self._reservations_for(case_id) if row.kind == 'rail']}",
            )
        if reservation.status == "canceled":
            return self._error(
                "reservation_canceled",
                f"rail reservation {rail_reservation_reference!r} is canceled; a "
                f"schedule change cannot be recorded against it",
            )
        recorded_version = reservation.timetable_version
        if recorded_version is None:
            return self._error(
                "missing_timetable_version",
                f"rail reservation {rail_reservation_reference!r} carries no recorded "
                f"timetable version",
            )
        if previous_timetable_version != recorded_version:
            return self._error(
                "version_mismatch",
                f"previous_timetable_version {previous_timetable_version!r} does not "
                f"match the reservation's recorded version {recorded_version!r}",
            )
        if self._version_key(new_timetable_version) <= self._version_key(
            recorded_version
        ):
            return self._error(
                "stale_timetable_version",
                f"new_timetable_version {new_timetable_version!r} is not newer than the "
                f"recorded version {recorded_version!r}",
            )
        if effect not in CHANGE_EFFECTS:
            return self._error(
                "invalid_effect", f"effect must be one of {CHANGE_EFFECTS}, not {effect!r}"
            )
        if schedule_relationship is not None and (
            schedule_relationship not in TRIP_SCHEDULE_RELATIONSHIPS
        ):
            return self._error(
                "invalid_schedule_relationship",
                f"schedule_relationship must be one of {TRIP_SCHEDULE_RELATIONSHIPS}",
            )
        try:
            published = _parse_instant(published_at)
            deadline = _parse_instant(decision_deadline)
        except ValueError as exc:
            return self._error("invalid_date", str(exc))
        if published > self._now():
            return self._error(
                "future_published_at",
                f"published_at {published_at!r} is later than the current clock "
                f"{self.config.current_time!r}",
            )
        if deadline < published:
            return self._error(
                "invalid_deadline",
                f"decision_deadline {decision_deadline!r} precedes published_at "
                f"{published_at!r}",
            )
        superseded_notice = None
        for notice in self._notices_for(case.case_id):
            if notice.status == "open" and (
                notice.rail_reservation_reference == rail_reservation_reference
            ):
                notice.status = "superseded"
                superseded_notice = notice.notice_reference
        reference = self._alloc("change_notices", "NTC", "notice_seq")
        notice = ScheduleChangeNotice(
            notice_reference=reference,
            case_id=case.case_id,
            rail_service_reference=reservation.offer_reference,
            rail_reservation_reference=rail_reservation_reference,
            previous_timetable_version=previous_timetable_version,
            new_timetable_version=new_timetable_version,
            effect=effect,
            schedule_relationship=schedule_relationship,
            summary=summary,
            published_at=published_at,
            decision_deadline=decision_deadline,
            status="open",
        )
        self.config.change_notices[reference] = notice
        reservation.status = "change_pending"
        if case.status == "booked":
            case.status = "change_pending"
            case.updated_at = self.config.current_time
        return {
            "success": True,
            "notice": notice.model_dump(),
            "superseded_notice": superseded_notice,
            "rail_reservation_status": reservation.status,
        }

    def _change_evaluation(
        self, case: TripCase, notice: ScheduleChangeNotice, rail, lodging
    ):
        current = self._current_reservations(case.case_id)
        total = Decimal(rail.usd_amount)
        for reservation in current:
            if reservation.kind == "rail":
                continue
            if reservation.kind == "lodging" and lodging is not None:
                continue
            total += Decimal(reservation.amount_usd)
        if lodging is not None:
            total += Decimal(lodging.usd_amount)
        arrival = _parse_instant(rail.arrival_at)
        deadline = _parse_instant(case.arrival_deadline)
        budget = Decimal(case.budget_usd or "0")
        charged = Decimal(self._charged_minor(case.case_id)) / Decimal(100)
        refunded = Decimal(self._refunded_minor(case.case_id)) / Decimal(100)
        return {
            "revised_total_usd": _money_text(total),
            "delta_usd": _money_text(total - (charged - refunded)),
            "charged_usd": _money_text(charged),
            "refunded_usd": _money_text(refunded),
            "arrival_at": _instant_text(arrival),
            "arrival_within_deadline": arrival <= deadline,
            "within_budget": total <= budget,
            "budget_headroom_usd": _money_text(budget - total),
            "decision_deadline": notice.decision_deadline,
            "deadline_open": self._now() <= _parse_instant(notice.decision_deadline),
        }

    def _replacement_offers(
        self, case: TripCase, notice: ScheduleChangeNotice, references: List[str]
    ):
        rail = None
        lodging = None
        for reference in references:
            if not isinstance(reference, str):
                return None, None, self._error(
                    "invalid_offer", "each replacement offer reference must be a string"
                )
            offer = self._offer(reference)
            if offer is None:
                return None, None, self._error(
                    "unknown_offer", f"offer reference {reference!r} is not registered"
                )
            if offer.case_id != case.case_id:
                return None, None, self._error(
                    "offer_wrong_case",
                    f"offer reference {reference!r} belongs to trip case "
                    f"{offer.case_id!r}",
                )
            if offer.superseded or not offer.available:
                return None, None, self._error(
                    "offer_unavailable",
                    f"offer reference {reference!r} is superseded or unavailable",
                )
            if offer.offer_kind == "rail":
                if rail is not None:
                    return None, None, self._error(
                        "duplicate_kind",
                        "a change names exactly one replacement rail connection",
                    )
                if offer.timetable_version != notice.new_timetable_version:
                    return None, None, self._error(
                        "timetable_version_mismatch",
                        f"replacement rail offer {reference!r} is quoted under "
                        f"{offer.timetable_version!r}, not the published version "
                        f"{notice.new_timetable_version!r}",
                    )
                rail = offer
            elif offer.offer_kind == "lodging":
                if lodging is not None:
                    return None, None, self._error(
                        "duplicate_kind", "a change names at most one replacement room",
                    )
                lodging = offer
            else:
                return None, None, self._error(
                    "unsupported_replacement",
                    f"offer reference {reference!r} is a {offer.offer_kind} offer; a "
                    f"schedule change replaces the rail leg and optionally the room",
                )
        if rail is None:
            return None, None, self._error(
                "missing_replacement_rail",
                "a schedule change needs a replacement rail offer reference",
            )
        return rail, lodging, None

    @tool
    def evaluate_change_options(
        self,
        case_id: str,
        notice_reference: str,
        replacement_offer_references: List[str],
    ) -> dict:
        """Price a timetable-change replacement against the budget and deadline.

        Args:
            case_id: Trip-case reference.
            notice_reference: Open schedule-change notice reference.
            replacement_offer_references: Registered replacement offer references: one
            rail offer quoted under the notice's new timetable version and, if the later
            arrival needs a different room, one StayFinder lodging offer.

        Returns:
            dict: `evaluation` with revised_total_usd, delta_usd versus amounts already
            charged, arrival_at, budget_headroom_usd, within_budget,
            arrival_within_deadline and deadline_open; nothing is written.
        """
        case = self._case(case_id)
        if case is None:
            return self._error(
                "unknown_case",
                f"trip case {case_id!r} does not exist; known cases: "
                f"{sorted(self.config.trip_cases)}",
            )
        notice = self.config.change_notices.get(notice_reference)
        if notice is None or notice.case_id != case.case_id:
            return self._error(
                "unknown_notice",
                f"notice {notice_reference!r} is not recorded on trip case {case_id!r}",
            )
        if notice.status not in ("open",):
            return self._error(
                "notice_closed",
                f"notice {notice_reference!r} has status {notice.status!r}; only an open "
                f"notice can be evaluated",
            )
        if not isinstance(replacement_offer_references, list) or not (
            replacement_offer_references
        ):
            return self._error(
                "invalid_offers",
                "replacement_offer_references must be a non-empty list of references",
            )
        rail, lodging, error = self._replacement_offers(
            case, notice, replacement_offer_references
        )
        if error is not None:
            return error
        return {
            "success": True,
            "case_id": case.case_id,
            "notice_reference": notice.notice_reference,
            "budget_usd": case.budget_usd,
            "arrival_deadline": case.arrival_deadline,
            "replacement_offers": [
                self._offer_payload(offer)
                for offer in (rail, lodging)
                if offer is not None
            ],
            "evaluation": self._change_evaluation(case, notice, rail, lodging),
        }

    @tool
    def decide_change(
        self,
        case_id: str,
        notice_reference: str,
        decision: Literal["accept", "decline"],
        replacement_offer_references: Optional[List[str]] = None,
        payments: Optional[List[Dict[str, JsonValue]]] = None,
    ) -> dict:
        """Accept or decline a rail timetable change and record its consequences.

        Args:
            case_id: Trip-case reference.
            notice_reference: Open schedule-change notice reference.
            decision: accept the replacement, or decline and cancel the rail leg.
            replacement_offer_references: Required when accepting: one rail offer quoted
            under the new timetable version and optionally a replacement room offer.
            payments: MemberWallet payment records reported for the change: an
            additional charge when accepting, or the refund due under the fare rule when
            declining, with payment_reference, kind, amount_minor, currency, status,
            payment_method_reference and settles_reference.

        Returns:
            dict: the `revision` with revised_total_usd, delta_usd, budget and deadline
            outcomes, `replacement_authorization_reference` when accepted, and the
            refund or charge references; the case shows the new confirmation or a
            canceled rail status.
        """
        case = self._case(case_id)
        if case is None:
            return self._error(
                "unknown_case",
                f"trip case {case_id!r} does not exist; known cases: "
                f"{sorted(self.config.trip_cases)}",
            )
        notice = self.config.change_notices.get(notice_reference)
        if notice is None or notice.case_id != case.case_id:
            return self._error(
                "unknown_notice",
                f"notice {notice_reference!r} is not recorded on trip case {case_id!r}",
            )
        if notice.status != "open":
            return self._error(
                "notice_closed",
                f"notice {notice_reference!r} has status {notice.status!r} and is no "
                f"longer open for a decision",
            )
        reservation = self.config.reservations.get(notice.rail_reservation_reference)
        if reservation is None:
            return self._error(
                "unknown_rail_reservation",
                f"notice {notice_reference!r} names rail reservation "
                f"{notice.rail_reservation_reference!r} that is not recorded",
            )
        if decision not in ("accept", "decline"):
            return self._error(
                "invalid_decision", f"decision must be accept or decline, not {decision!r}"
            )
        if payments is not None and not isinstance(payments, list):
            return self._error(
                "invalid_payment", "payments must be a list of reported payment objects"
            )
        staged: Dict[str, PaymentMirror] = {}
        staged_records: List[PaymentMirror] = []
        for payload in payments or []:
            record, error = self._payment_from_payload(
                case, payload, case.payment_method_reference, staged
            )
            if error is not None:
                return error
            staged[record.payment_reference] = record
            staged_records.append(record)
        if decision == "decline":
            charges = [row for row in staged_records if row.kind == "charge"]
            if charges:
                return self._error(
                    "invalid_payment",
                    "declining a change records the refund due under the fare rule, not "
                    "a charge",
                )
        else:
            refunds = [row for row in staged_records if row.kind == "refund"]
            if refunds and not any(
                row.kind == "charge" for row in self._payments_for(case.case_id)
            ):
                return self._error(
                    "unknown_charge",
                    "an accepted change refund must name a charge already recorded for "
                    "this trip case",
                )
        if decision == "accept":
            if not isinstance(replacement_offer_references, list) or not (
                replacement_offer_references
            ):
                return self._error(
                    "invalid_offers",
                    "accepting a change requires replacement_offer_references with the "
                    "new rail connection",
                )
            rail, lodging, error = self._replacement_offers(
                case, notice, replacement_offer_references
            )
            if error is not None:
                return error
            evaluation = self._change_evaluation(case, notice, rail, lodging)
            if not evaluation["within_budget"]:
                return self._error(
                    "over_budget",
                    f"replacement total USD {evaluation['revised_total_usd']} exceeds "
                    f"budget {case.budget_usd}; decline the change instead",
                )
            if not evaluation["arrival_within_deadline"]:
                return self._error(
                    "deadline_missed",
                    f"replacement arrival {evaluation['arrival_at']} is after the "
                    f"arrival deadline {case.arrival_deadline}; decline the change "
                    f"instead",
                )
            if not evaluation["deadline_open"]:
                return self._error(
                    "decision_deadline_passed",
                    f"the clock {self.config.current_time!r} is past the notice decision "
                    f"deadline {notice.decision_deadline!r}; only the decline branch is "
                    f"available",
                )
            revision_reference = self._alloc(
                "change_revisions", "REV", "revision_seq"
            )
            previous_authorization = self.config.authorizations.get(
                reservation.authorization_reference
            )
            acceptance_reference = (
                previous_authorization.acceptance_reference
                if previous_authorization
                else "CHANGE-" + revision_reference
            )
            kept = [
                row.offer_reference
                for row in self._current_reservations(case.case_id)
                if row.kind != "rail"
                and not (lodging is not None and row.kind == "lodging")
            ]
            offer_references = [rail.offer_reference] + sorted(kept)
            if lodging is not None:
                offer_references.append(lodging.offer_reference)
            now = self._now()
            authorization_reference = self._alloc(
                "authorizations", "AUTH", "authorization_seq"
            )
            authorization = BookingAuthorization(
                authorization_reference=authorization_reference,
                case_id=case.case_id,
                acceptance_reference=acceptance_reference,
                offer_references=offer_references,
                payment_method_reference=case.payment_method_reference
                or "",
                authorized_ceiling_usd=evaluation["revised_total_usd"],
                issued_at=self.config.current_time,
                expires_at=_instant_text(now + timedelta(hours=AUTHORIZATION_HOURS)),
                status="issued",
                consumer="BookingDesk",
            )
            self.config.authorizations[authorization_reference] = authorization
            notice.status = "accepted"
            reservation.status = "change_pending"
            charge_reference = None
            refund_reference = None
            for record in staged_records:
                self.config.payments[record.payment_reference] = record
                if record.kind == "charge":
                    charge_reference = record.payment_reference
                else:
                    refund_reference = record.payment_reference
            revision = ChangeRevision(
                revision_reference=revision_reference,
                case_id=case.case_id,
                notice_reference=notice.notice_reference,
                replacement_offer_references=offer_references,
                revised_total_usd=evaluation["revised_total_usd"],
                delta_usd=evaluation["delta_usd"],
                budget_check="passed",
                deadline_check="passed",
                decision="accepted",
                decided_at=self.config.current_time,
                replacement_authorization_reference=authorization_reference,
                additional_charge_reference=charge_reference,
                refund_reference=refund_reference,
            )
            self.config.change_revisions[revision_reference] = revision
            case.status = "change_pending"
            case.updated_at = self.config.current_time
            return {
                "success": True,
                "revision": revision.model_dump(),
                "replacement_authorization": authorization.model_dump(),
                "notice_status": notice.status,
                "case_status": case.status,
                "evaluation": evaluation,
            }
        revision_reference = self._alloc("change_revisions", "REV", "revision_seq")
        total_after = Decimal("0")
        for row in self._current_reservations(case.case_id):
            if row.kind == "rail":
                continue
            total_after += Decimal(row.amount_usd)
        charged = Decimal(self._charged_minor(case.case_id)) / Decimal(100)
        refunded = Decimal(self._refunded_minor(case.case_id)) / Decimal(100)
        evaluation = {
            "revised_total_usd": _money_text(total_after),
            "delta_usd": _money_text(total_after - (charged - refunded)),
            "arrival_within_deadline": False,
            "within_budget": total_after <= Decimal(case.budget_usd or "0"),
        }
        refund_reference = None
        charge_reference = None
        for record in staged_records:
            self.config.payments[record.payment_reference] = record
            if record.kind == "refund":
                refund_reference = record.payment_reference
            else:
                charge_reference = record.payment_reference
        reservation.status = "canceled"
        notice.status = "declined"
        revision = ChangeRevision(
            revision_reference=revision_reference,
            case_id=case.case_id,
            notice_reference=notice.notice_reference,
            replacement_offer_references=[],
            revised_total_usd=evaluation["revised_total_usd"],
            delta_usd=evaluation["delta_usd"],
            budget_check="passed" if evaluation["within_budget"] else "failed",
            deadline_check="failed",
            decision="declined",
            decided_at=self.config.current_time,
            replacement_authorization_reference=None,
            additional_charge_reference=charge_reference,
            refund_reference=refund_reference,
        )
        self.config.change_revisions[revision_reference] = revision
        case.status = "canceled"
        case.updated_at = self.config.current_time
        return {
            "success": True,
            "revision": revision.model_dump(),
            "rail_reservation_status": reservation.status,
            "notice_status": notice.status,
            "case_status": case.status,
            "refund_reference": refund_reference,
            "evaluation": evaluation,
        }


TOOL_CLASS = TripDesk
