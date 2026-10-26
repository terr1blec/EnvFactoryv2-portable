from __future__ import annotations

import calendar
from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional, Literal

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Deterministic helpers
# ---------------------------------------------------------------------------

def _b36(n: int) -> str:
    digits = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    if n == 0:
        return "0"
    out = []
    while n:
        out.append(digits[n % 36])
        n //= 36
    return "".join(reversed(out))


def _code(seed: str, length: int = 5) -> str:
    n = 0
    for ch in seed:
        n = (n * 131 + ord(ch)) & 0xFFFFFFF
    return _b36(n).rjust(length, "0")


def _seq_of_id(id_: str, prefix: str) -> int:
    if not id_.startswith(prefix):
        return 0
    digits = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    s = "".join(c for c in id_[len(prefix):] if c in digits)
    try:
        return int(s or "0", 36)
    except (ValueError, IndexError):
        return 0


def _parse(dtstr) -> Optional[datetime]:
    if not dtstr:
        return None
    s = dtstr.strip()
    if len(s) == 10:  # date only
        s = s + "T00:00:00+02:00"
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def _eod(dt: datetime) -> datetime:
    return dt.replace(hour=23, minute=59, second=59, microsecond=0)


def _add_months_eod(dt: datetime, months: int) -> datetime:
    y = dt.year + (dt.month - 1 + months) // 12
    m = (dt.month - 1 + months) % 12 + 1
    d = min(dt.day, calendar.monthrange(y, m)[1])
    return datetime(y, m, d, 23, 59, 59, tzinfo=dt.tzinfo)


def _mul(amount: str, factor) -> str:
    amt = Decimal(amount) * Decimal(str(factor))
    q = amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{q:.2f}"


def _fmt(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

Money = Literal["EUR"]
JourneyStatus = Literal["PLANNED", "ADDED", "ALTERED", "PART_CANCELLED", "CANCELLED"]
BookingStatus = Literal["RESERVED", "CONFIRMED", "TICKETED", "CANCELLED"]
TicketStatus = Literal["ISSUED", "USED", "EXPIRED", "CANCELLED"]
ClaimKind = Literal["compensation", "refund", "rerouting", "seat_refund"]
ClaimStatus = Literal["SUBMITTED", "RESPONSIBLE", "EXCLUDED", "APPROVED", "PAID", "DECLINED"]
Cause = Literal["operator", "rolling_stock", "passenger_incident", "infrastructure", "weather", "force_majeure"]
ProductType = Literal["high_speed", "intercity", "regional", "night"]
FareProductName = Literal["Super Sparpreis", "Sparpreis", "Flexpreis"]
PassengerType = Literal["adult", "child", "youth", "senior"]
RailcardName = Literal["BahnCard 25", "BahnCard 50", "BahnCard 100"]
ArrivalStatus = Literal["SCHEDULED", "PREDICTED", "CANCELLED", "PLATFORM_CHANGED"]


class MoneyAmount(BaseModel):
    amount: str = Field(..., description="Monetary amount as string decimal in EUR")
    currency: Money = Field("EUR", description="ISO currency code")


class PolicyWindows(BaseModel):
    compensation_pay_days: int = Field(30, ge=0, description="Days to pay compensation (Art 20)")
    refund_pay_days: int = Field(14, ge=0, description="Days to refund a cancelled service")
    reroute_window_hours: int = Field(72, ge=0, description="Hours in which rerouting must be offered")
    travel_credit_validity_months: int = Field(12, ge=0, description="Minimum travel-credit validity in months")


class DeskProfile(BaseModel):
    operator_name: str = Field("DB Fernverkehr", description="Rail operator/retailer name")
    currency: Money = Field("EUR", description="Currency (EUR)")
    default_class: Literal["1", "2"] = Field("2", description="Default travel class")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Statutory policy windows")


class Location(BaseModel):
    latitude: float = Field(..., description="Latitude")
    longitude: float = Field(..., description="Longitude")


class Station(BaseModel):
    eva_id: int = Field(..., ge=0, description="EVA/IBNR station code")
    name: str = Field(..., description="Station display name")
    state: str = Field(..., description="Federal state or country")
    title: str = Field(..., description="Full station title")
    category: str = Field(..., description="Station category")
    location: Location = Field(..., description="Geographic location")
    timezone: str = Field(..., description="IANA timezone")


class Stop(BaseModel):
    eva_id: int = Field(..., ge=0, description="Station EVA code")
    name: str = Field(..., description="Station name")
    scheduled_arrival: Optional[str] = Field(None, description="Scheduled arrival")
    scheduled_departure: Optional[str] = Field(None, description="Scheduled departure")
    predicted_arrival: Optional[str] = Field(None, description="Predicted arrival")
    predicted_departure: Optional[str] = Field(None, description="Predicted departure")
    arrival_status: ArrivalStatus = Field("SCHEDULED", description="Arrival prognosis status")
    scheduled_platform: Optional[str] = Field(None, description="Planned platform")
    predicted_platform: Optional[str] = Field(None, description="Predicted platform")
    arrival_delay_minutes: int = Field(0, ge=0, description="Arrival delay minutes")
    departure_delay_minutes: int = Field(0, ge=0, description="Departure delay minutes")
    sequence: int = Field(0, ge=0, description="Order on the leg")


class TrainLeg(BaseModel):
    id: str = Field(..., description="Leg id, 'leg_' prefixed")
    journey_id: str = Field(..., description="Owning journey id")
    line_name: str = Field(..., description="Service name, e.g. 'ICE 78'")
    product_type: ProductType = Field(..., description="Product category")
    carrier_name: str = Field(..., description="Operating carrier")
    direction: str = Field(..., description="Direction text")
    scheduled_departure: str = Field(..., description="Scheduled departure")
    scheduled_arrival: str = Field(..., description="Scheduled arrival")
    stops: List[Stop] = Field(default_factory=list, description="Stops on the leg")
    track: Optional[str] = Field(None, description="Platform/track")
    remarks: List[str] = Field(default_factory=list, description="Free-text remarks")


class Journey(BaseModel):
    id: str = Field(..., description="Journey id, 'jny_' prefixed")
    origin_eva_id: int = Field(..., ge=0, description="Origin station EVA")
    destination_eva_id: int = Field(..., ge=0, description="Destination station EVA")
    planned_departure: str = Field(..., description="Scheduled departure")
    planned_arrival: str = Field(..., description="Scheduled arrival")
    duration_minutes: int = Field(..., ge=0, description="Total duration minutes")
    transfers: int = Field(0, ge=0, description="Number of transfers")
    class_: str = Field("2", description="Travel class '1' or '2'")
    status: JourneyStatus = Field("PLANNED", description="Journey status")
    legs: List[TrainLeg] = Field(default_factory=list, description="Legs")
    fares_available: bool = Field(True, description="Whether fares are available")




class Railcard(BaseModel):
    type: RailcardName = Field(..., description="Railcard type")
    discount_percent: int = Field(0, ge=0, le=100, description="Discount percent")


class SeatPreferences(BaseModel):
    window_seat: Optional[bool] = Field(None, description="Prefer window seat")
    aisle_seat: Optional[bool] = Field(None, description="Prefer aisle seat")
    direction: Optional[str] = Field(None, description="Seat direction preference")


class SeatReservation(BaseModel):
    coach: str = Field(..., description="Coach")
    seat: str = Field(..., description="Seat number")
    car_class: str = Field("2", description="Car class")


class FareConditions(BaseModel):
    exchangeable: bool = Field(False, description="Exchangeable")
    refundable: bool = Field(False, description="Refundable")
    seat_reservation_required: bool = Field(False, description="Seat reservation required")


class FareOffer(BaseModel):
    id: str = Field(..., description="Offer id, 'off_' prefixed")
    journey_id: str = Field(..., description="Owning journey id")
    product_name: FareProductName = Field(..., description="Fare product")
    class_: str = Field("2", description="Travel class")
    price_per_passenger: MoneyAmount = Field(..., description="Per-passenger price")
    total_price: MoneyAmount = Field(..., description="Total price")
    railcard_reduction: Railcard = Field(..., description="Railcard reduction shown")
    conditions: FareConditions = Field(..., description="Exchange/refund conditions")
    expires_at: str = Field(..., description="Offer expiry")




class BookingPassenger(BaseModel):
    id: str = Field(..., description="Passenger id, 'psg_' prefixed")
    booking_id: str = Field(..., description="Owning booking id")
    first_name: str = Field(..., description="Given name")
    last_name: str = Field(..., description="Surname")
    type: PassengerType = Field(..., description="Passenger category")
    birth_date: str = Field(..., description="ISO date")
    railcard: Optional[Railcard] = Field(None, description="Railcard")
    seat_preferences: Optional[SeatPreferences] = Field(None, description="Seat preferences")


class Booking(BaseModel):
    id: str = Field(..., description="Booking id, 'bk_' prefixed")
    booking_reference: str = Field(..., description="Human reference")
    journey_id: str = Field(..., description="Linked journey id")
    offer_id: str = Field(..., description="Linked fare offer id")
    passengers: List[BookingPassenger] = Field(default_factory=list, description="Passengers")
    class_: str = Field("2", description="Travel class")
    total_amount: MoneyAmount = Field(..., description="Total amount")
    status: BookingStatus = Field("RESERVED", description="Booking status")
    payment_method: str = Field("card", description="Payment method")
    created_at: str = Field(..., description="Creation time")
    confirmed_at: Optional[str] = Field(None, description="Confirmation time")
    ticketed_at: Optional[str] = Field(None, description="Ticketing time")
    ticket_ids: List[str] = Field(default_factory=list, description="Issued ticket ids")




class Ticket(BaseModel):
    id: str = Field(..., description="Ticket id, 'tic_' prefixed")
    booking_id: str = Field(..., description="Owning booking id")
    booking_reference: str = Field(..., description="Booking reference")
    passenger_ids: List[str] = Field(default_factory=list, description="Covered passenger ids")
    status: TicketStatus = Field("ISSUED", description="Ticket status")
    travel_period_start: str = Field(..., description="Validity start")
    travel_period_end: str = Field(..., description="Validity end")
    seat_reservation: Optional[SeatReservation] = Field(None, description="Seat reservation")
    document_url: str = Field("", description="Ticket document URL")
    issued_at: Optional[str] = Field(None, description="Issuance time")
    cancelled_at: Optional[str] = Field(None, description="Cancellation time")


class DelayEvent(BaseModel):
    id: str = Field(..., description="Delay event id, 'dly_' prefixed")
    train_number: str = Field(..., description="Train number")
    offering_line: str = Field(..., description="Service line")
    leg_start_stop_id: int = Field(0, ge=0, description="Leg start EVA")
    leg_end_stop_id: int = Field(0, ge=0, description="Leg end EVA")
    departure_planned: Optional[str] = Field(None, description="Planned departure")
    departure_predicted: Optional[str] = Field(None, description="Predicted departure")
    arrival_planned: Optional[str] = Field(None, description="Planned arrival")
    arrival_predicted: Optional[str] = Field(None, description="Predicted arrival")
    arrival_delay_minutes: int = Field(0, ge=0, description="Arrival delay minutes")
    cause: Cause = Field(..., description="Delay cause")
    journey_status_after: JourneyStatus = Field("ALTERED", description="Journey status after event")
    delivered_at: str = Field(..., description="Delivery time")
    acknowledged: bool = Field(False, description="Acknowledged flag")
    linked_ticket_ids: List[str] = Field(default_factory=list, description="Affected ticket ids")


class Payout(BaseModel):
    mode: Literal["money", "credit"] = Field("money", description="Payout mode")
    amount: str = Field(..., description="Payout amount")
    currency: Money = Field("EUR", description="Currency")
    reference: Optional[str] = Field(None, description="Payout reference")
    paid_at: Optional[str] = Field(None, description="Payout time")
    valid_until: Optional[str] = Field(None, description="Validity (credit)")


class PassengerClaim(BaseModel):
    id: str = Field(..., description="Claim id, 'clm_' prefixed")
    kind: ClaimKind = Field(..., description="Claim kind")
    booking_id: str = Field(..., description="Related booking id")
    ticket_id: Optional[str] = Field(None, description="Related ticket id")
    delay_event_id: Optional[str] = Field(None, description="Triggering delay event id")
    claimant_name: str = Field(..., description="Claimant name")
    claimed_amount: MoneyAmount = Field(..., description="Claimed amount")
    status: ClaimStatus = Field("SUBMITTED", description="Claim status")
    liability: Literal["responsible", "excluded"] = Field("responsible", description="Liability")
    decision_notes: str = Field("", description="Decision rationale")
    payout: Optional[Payout] = Field(None, description="Payout record")
    due_at: str = Field(..., description="Statutory deadline")
    resolved_at: Optional[str] = Field(None, description="Resolution time")


class PassengerRightsDeadline(BaseModel):
    deadline_id: str = Field(..., description="Stable identifier")
    subject_type: str = Field("claim", description="claim or booking")
    subject_id: str = Field(..., description="Subject id")
    category: str = Field(..., description="compensation, refund or rerouting")
    obligation: str = Field(..., description="Obligation description")
    basis_at: str = Field(..., description="Reference time")
    due_at: str = Field(..., description="Statutory deadline")
    hours_remaining: float = Field(0.0, description="Hours remaining")
    status: str = Field("open", description="open, due_soon, overdue or met")
    consequence: str = Field("", description="Penalty on violation")


class RailRightsState(BaseModel):
    current_time: str = Field("2026-09-10T10:00:00+02:00", description="Simulated clock (ISO-8601)")
    profile: DeskProfile = Field(default_factory=DeskProfile, description="Operator configuration")
    stations: Dict[int, Station] = Field(default_factory=dict, description="Stations by EVA code")
    journeys: Dict[str, Journey] = Field(default_factory=dict, description="Journeys by id")
    offers: Dict[str, FareOffer] = Field(default_factory=dict, description="Fare offers by id")
    bookings: Dict[str, Booking] = Field(default_factory=dict, description="Bookings by id")
    tickets: Dict[str, Ticket] = Field(default_factory=dict, description="Tickets by id")
    delay_events: Dict[str, DelayEvent] = Field(default_factory=dict, description="Delay events by id")
    claims: Dict[str, PassengerClaim] = Field(default_factory=dict, description="Claims by id")
    # ID allocators
    booking_seq: int = Field(0, ge=0, description="Booking id counter")
    passenger_seq: int = Field(0, ge=0, description="Passenger id counter")
    ticket_seq: int = Field(0, ge=0, description="Ticket id counter")
    payout_seq: int = Field(0, ge=0, description="Payout reference counter")
    booking_ref_seq: int = Field(0, ge=0, description="Booking reference counter")
    delay_seq: int = Field(0, ge=0, description="Delay event id counter")
    claim_seq: int = Field(0, ge=0, description="Claim id counter")


DATABASE_SCHEMA = [
    MoneyAmount, PolicyWindows, DeskProfile, Location, Station, Stop, TrainLeg, Journey,
    Railcard, SeatPreferences, SeatReservation, FareConditions, FareOffer,
    BookingPassenger, Booking, Ticket, DelayEvent, Payout, PassengerClaim,
    PassengerRightsDeadline, RailRightsState,
]


AUTHORING_POLICY = {
    "seed": [
        "/profile", "/stations", "/journeys", "/offers",
    ],
    "advance": [
        "/delay_events", "/claims", "/bookings", "/tickets",
    ],
    "protected": [
        "/profile/operator_name", "/bookings/*/total_amount", "/offers/*/price_per_passenger",
    ],
    "collections": {
        "/bookings": {"key": "id", "counter": "/booking_seq", "counter_base": 36},
        "/tickets": {"key": "id", "counter": "/ticket_seq", "counter_base": 36},
        "/delay_events": {"key": "id", "counter": "/delay_seq", "counter_base": 36},
        "/claims": {"key": "id", "counter": "/claim_seq", "counter_base": 36},
        "/journeys": {"key": "id"},
        "/offers": {"key": "id"},
        "/stations": {"key": "eva_id"},
    },
}


def _pointers_before_after(before: dict, after: dict, prefix: str = "") -> set:
    changed = set()
    all_keys = set(before.keys()) | set(after.keys())
    for k in all_keys:
        path = f"{prefix}/{k}" if prefix else f"/{k}"
        bv = before.get(k)
        av = after.get(k)
        if isinstance(bv, dict) and isinstance(av, dict):
            changed |= _pointers_before_after(bv, av, path)
        elif isinstance(bv, list) and isinstance(av, list):
            if bv != av:
                changed.add(path)
        else:
            if bv != av:
                changed.add(path)
    return changed


def _path_allowed(path: str, prefixes: List[str]) -> bool:
    segs = [s for s in path.split("/") if s]
    for p in prefixes:
        psegs = [s for s in p.split("/") if s]
        if len(psegs) > len(segs):
            continue
        ok = True
        for ps, ss in zip(psegs, segs):
            if ps != "*" and ps != ss:
                ok = False
                break
        if ok:
            return True
    return False


def _protected_changed(changed: set, protected: List[str]) -> List[str]:
    bad = []
    for path in changed:
        segs = [s for s in path.split("/") if s]
        for p in protected:
            psegs = [s for s in p.split("/") if s]
            if len(psegs) > len(segs):
                continue
            match = True
            for ps, ss in zip(psegs, segs):
                if ps != "*" and ps != ss:
                    match = False
                    break
            if match:
                bad.append(path)
                break
    return bad


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    changed = _pointers_before_after(before, after)
    allowed = AUTHORING_POLICY.get(mode, [])
    for path in sorted(changed):
        if not _path_allowed(path, allowed):
            raise ValueError(f"Author mode '{mode}' may not write path '{path}'")
    for path in _protected_changed(changed, AUTHORING_POLICY["protected"]):
        raise ValueError(f"Protected field changed: '{path}'")

    # Domain invariants: link integrity + duplicate compensation claims
    before_claims = before.get("claims", {}) or {}
    after_claims = after.get("claims", {}) or {}
    after_tickets = after.get("tickets", {}) or {}
    after_bookings = after.get("bookings", {}) or {}
    after_delays = after.get("delay_events", {}) or {}

    seen = {}
    for cid, c in after_claims.items():
        key = (c.get("booking_id"), c.get("delay_event_id"))
        if c.get("kind") == "compensation" and key[0] and key[1]:
            if key in seen:
                raise ValueError(f"Duplicate compensation claim for booking {key[0]} / delay {key[1]}: {cid}")
            seen[key] = cid
        if c.get("booking_id") not in after_bookings:
            raise ValueError(f"Claim {cid} references unknown booking {c.get('booking_id')}")
        if c.get("ticket_id") and c.get("ticket_id") not in after_tickets:
            raise ValueError(f"Claim {cid} references unknown ticket {c.get('ticket_id')}")
    for tid, t in after_tickets.items():
        if t.get("booking_id") not in after_bookings:
            raise ValueError(f"Ticket {tid} references unknown booking {t.get('booking_id')}")


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class RailRightsDesk:
    def __init__(self, config: dict):
        self.config = RailRightsState(**config)
        if not self.config.stations:
            self._seed()

    # ---- helpers ----------------------------------------------------------
    def _now(self) -> Optional[datetime]:
        return _parse(self.config.current_time)

    def _err(self, code: str, message: str, fields: List[str]) -> dict:
        return {"error": {"code": code, "message": message, "fields": fields}}

    def _alloc(self, prefix: str, counter: str, coll: Dict[str, object]) -> str:
        while True:
            n = getattr(self.config, counter) + 1
            setattr(self.config, counter, n)
            cid = f"{prefix}{_b36(n)}"
            if cid not in coll:
                return cid

    def _money(self, amount: str) -> dict:
        return {"amount": amount, "currency": "EUR"}

    def _get_station(self, eva_id: int) -> Optional[Station]:
        return self.config.stations.get(int(eva_id))

    def _liability_for_cause(self, cause: str) -> str:
        return "responsible" if cause in ("operator", "rolling_stock", "passenger_incident") else "excluded"

    def _matching_tickets(self, train_number: str, start_eva: int, end_eva: int) -> List[str]:
        hits = []
        for tid, ticket in self.config.tickets.items():
            if ticket.status == "CANCELLED":
                continue
            booking = self.config.bookings.get(ticket.booking_id)
            if not booking:
                continue
            journey = self.config.journeys.get(booking.journey_id)
            if not journey:
                continue
            for leg in journey.legs:
                if leg.line_name != train_number:
                    continue
                evas = [st.eva_id for st in leg.stops]
                if start_eva in evas and end_eva in evas and evas.index(start_eva) < evas.index(end_eva):
                    hits.append(tid)
                    break
        return hits

    def _event_for_booking(self, booking_id: str) -> Optional[DelayEvent]:
        b_tickets = {t.id for t in self.config.tickets.values() if t.booking_id == booking_id}
        for ev in self.config.delay_events.values():
            if any(t in ev.linked_ticket_ids for t in b_tickets):
                return ev
        return None

    def _effective_ticket(self, t: Ticket) -> dict:
        d = t.model_dump()
        now = self._now()
        if t.status == "ISSUED":
            start = _parse(t.travel_period_start)
            end = _parse(t.travel_period_end)
            if now and end and now >= end:
                d["status"] = "EXPIRED"
            elif now and start and now >= start:
                d["status"] = "USED"
        return d

    def _claim_expected(self, c: PassengerClaim, now: Optional[datetime]) -> List[dict]:
        violations = []
        ev = self.config.delay_events.get(c.delay_event_id or "")
        if c.kind == "compensation":
            if ev:
                expected = self._liability_for_cause(ev.cause)
                if c.liability != expected:
                    violations.append({"subject_id": c.id, "check": "liability_mismatch",
                                       "detail": f"Delay cause {ev.cause} implies {expected} but claim is {c.liability}"})
            if c.payout and c.payout.mode == "money" and c.payout.paid_at and c.due_at:
                pa = _parse(c.payout.paid_at)
                du = _parse(c.due_at)
                if pa and du and pa > du:
                    violations.append({"subject_id": c.id, "check": "late_payment",
                                       "detail": f"Compensation paid after due_at {c.due_at}"})
            if c.status in ("SUBMITTED", "RESPONSIBLE", "APPROVED") and now and _parse(c.due_at) and now > _parse(c.due_at):
                violations.append({"subject_id": c.id, "check": "overdue_window",
                                   "detail": f"Compensation deadline {c.due_at} passed without payment"})
        if c.kind == "refund":
            if c.payout and c.payout.paid_at and c.due_at:
                pa = _parse(c.payout.paid_at)
                du = _parse(c.due_at)
                if pa and du and pa > du:
                    violations.append({"subject_id": c.id, "check": "late_payment",
                                       "detail": f"Refund paid after due_at {c.due_at}"})
            if c.status == "PAID" and c.ticket_id:
                t = self.config.tickets.get(c.ticket_id)
                if t and t.status != "CANCELLED":
                    violations.append({"subject_id": c.id, "check": "ticket_status_inconsistent",
                                       "detail": f"Refunded ticket {c.ticket_id} is not CANCELLED"})
        if c.kind == "rerouting" and c.status in ("SUBMITTED",) and now and _parse(c.due_at) and now > _parse(c.due_at):
            violations.append({"subject_id": c.id, "check": "overdue_window",
                               "detail": f"Rerouting window {c.due_at} passed without rebooking"})
        if c.payout and c.payout.mode == "credit" and c.payout.valid_until and c.payout.paid_at:
            months = self.config.profile.policy_windows.travel_credit_validity_months
            pa = _parse(c.payout.paid_at)
            vu = _parse(c.payout.valid_until)
            if pa and vu:
                expected = _add_months_eod(pa, months)
                if vu < expected:
                    violations.append({"subject_id": c.id, "check": "credit_validity_violation",
                                       "detail": f"Travel credit valid until {c.payout.valid_until}, below {months} months"})
        return violations

    # ---- seeding ----------------------------------------------------------
    def _seed(self):
        stations = [
            (8011160, "Berlin Hbf", "Berlin Hauptbahnhof", "ICE", "Berlin", 52.5251, 13.3694, "Europe/Berlin"),
            (8002549, "Hamburg Hbf", "Hamburg Hauptbahnhof", "ICE", "Hamburg", 53.5528, 10.0066, "Europe/Berlin"),
            (8000105, "Frankfurt(Main)Hbf", "Frankfurt (Main) Hauptbahnhof", "ICE", "Hessen", 50.1072, 8.6637, "Europe/Berlin"),
            (8000261, "Munich Hbf", "München Hauptbahnhof", "ICE", "Bayern", 48.1402, 11.5602, "Europe/Berlin"),
            (8000207, "Cologne Hbf", "Köln Hauptbahnhof", "ICE", "Nordrhein-Westfalen", 50.9433, 6.9583, "Europe/Berlin"),
            (8000152, "Hanover Hbf", "Hannover Hauptbahnhof", "ICE", "Niedersachsen", 52.3769, 9.7414, "Europe/Berlin"),
            (8000096, "Stuttgart Hbf", "Stuttgart Hauptbahnhof", "ICE", "Baden-Württemberg", 48.7840, 9.1816, "Europe/Berlin"),
            (8010205, "Leipzig Hbf", "Leipzig Hauptbahnhof", "ICE", "Sachsen", 51.3453, 12.3822, "Europe/Berlin"),
            (8010085, "Dresden Hbf", "Dresden Hauptbahnhof", "ICE", "Sachsen", 51.0404, 13.7318, "Europe/Berlin"),
            (8000284, "Nuremberg Hbf", "Nürnberg Hauptbahnhof", "ICE", "Bayern", 49.4461, 11.0820, "Europe/Berlin"),
            (8000050, "Bremen Hbf", "Bremen Hauptbahnhof", "ICE", "Bremen", 53.0830, 8.8135, "Europe/Berlin"),
            (8400058, "Amsterdam Centraal", "Amsterdam Centraal", "ICE", "Noord-Holland", 52.3790, 4.9004, "Europe/Amsterdam"),
            (87271010, "Paris Est", "Paris Est", "TGV", "Île-de-France", 48.8768, 2.3595, "Europe/Paris"),
            (8503000, "Zürich HB", "Zürich Hauptbahnhof", "ICE", "Zürich", 47.3782, 8.5402, "Europe/Zurich"),
        ]
        for eva, name, title, cat, state, lat, lon, tz in stations:
            self.config.stations[eva] = Station(eva_id=eva, name=name, state=state, title=title,
                                                category=cat, location=Location(latitude=lat, longitude=lon),
                                                timezone=tz)

        base_prices = {
            ("Super Sparpreis", "1"): "47.90", ("Super Sparpreis", "2"): "29.90",
            ("Sparpreis", "1"): "63.90", ("Sparpreis", "2"): "39.90",
            ("Flexpreis", "1"): "127.90", ("Flexpreis", "2"): "79.90",
        }
        conditions = {
            "Super Sparpreis": (False, False, False),
            "Sparpreis": (False, False, False),
            "Flexpreis": (True, True, False),
        }

        def local_dt(date, hhmm, offset, sec=0):
            if hhmm is None:
                return None
            return _parse(date + "T" + hhmm + f":{sec:02d}" + offset)

        def build(service: dict, cls: str):
            train = service["train"]
            date = service["date"]
            offset = service["offset"]
            origin = service["stops"][0]
            dest = service["stops"][-1]
            dep = local_dt(date, origin["dep"], offset)
            arr = local_dt(date, dest["arr"], offset)
            duration = int((arr - dep).total_seconds() // 60)
            jid = "jny_" + _code(train + "|" + date + "|" + cls, 5)
            if jid in self.config.journeys:
                return
            stops = []
            for i, s in enumerate(service["stops"]):
                sa = _fmt(local_dt(date, s.get("arr"), offset)) if s.get("arr") else None
                sd = _fmt(local_dt(date, s.get("dep"), offset)) if s.get("dep") else None
                stops.append(Stop(eva_id=s["eva"], name=s["name"], scheduled_arrival=sa, scheduled_departure=sd,
                                  predicted_arrival=sa, predicted_departure=sd, arrival_status="SCHEDULED",
                                  scheduled_platform=s.get("platform"), predicted_platform=s.get("platform"),
                                  arrival_delay_minutes=0, departure_delay_minutes=0, sequence=i))
            leg_id = "leg_" + _code(train + "|" + date + "|" + cls, 5)
            leg = TrainLeg(id=leg_id, journey_id=jid, line_name=train, product_type=service["product"],
                           carrier_name=service["carrier"], direction=service["direction"],
                           scheduled_departure=_fmt(dep), scheduled_arrival=_fmt(arr), stops=stops,
                           track=service.get("track"), remarks=[])
            journey = Journey(id=jid, origin_eva_id=origin["eva"], destination_eva_id=dest["eva"],
                              planned_departure=_fmt(dep), planned_arrival=_fmt(arr), duration_minutes=duration,
                              transfers=0, status="PLANNED", legs=[leg], fares_available=True, **{"class_": cls})
            self.config.journeys[jid] = journey
            for product, (ex, rf, sr) in conditions.items():
                oid = "off_" + _code(jid + "|" + product + "|" + cls, 5)
                price = base_prices[(product, cls)]
                expires = _fmt(_eod(local_dt(date, "00:00", offset)) - timedelta(days=2))
                offer = FareOffer(id=oid, journey_id=jid, product_name=product,
                                  price_per_passenger=MoneyAmount(amount=price),
                                  total_price=MoneyAmount(amount=price),
                                  railcard_reduction=Railcard(type="BahnCard 25", discount_percent=25),
                                  conditions=FareConditions(exchangeable=ex, refundable=rf, seat_reservation_required=sr),
                                  expires_at=expires, **{"class_": cls})
                self.config.offers[oid] = offer

        services = [
            {"train": "ICE 78", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Berlin Hbf - Hamburg Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8011160, "name": "Berlin Hbf", "dep": "08:12", "platform": "5"},
                       {"eva": 8002549, "name": "Hamburg Hbf", "arr": "11:45", "platform": "14"}]},
            {"train": "ICE 82", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Berlin Hbf - Hamburg Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8011160, "name": "Berlin Hbf", "dep": "09:30", "platform": "6"},
                       {"eva": 8002549, "name": "Hamburg Hbf", "arr": "13:00", "platform": "11"}]},
            {"train": "ICE 90", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Berlin Hbf - Hamburg Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8011160, "name": "Berlin Hbf", "dep": "12:14", "platform": "4"},
                       {"eva": 8002549, "name": "Hamburg Hbf", "arr": "15:30", "platform": "12"}]},
            {"train": "ICE 79", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Hamburg Hbf - Berlin Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8002549, "name": "Hamburg Hbf", "dep": "09:00", "platform": "12"},
                       {"eva": 8011160, "name": "Berlin Hbf", "arr": "12:30", "platform": "7"}]},
            {"train": "ICE 83", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Hamburg Hbf - Berlin Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8002549, "name": "Hamburg Hbf", "dep": "14:00", "platform": "9"},
                       {"eva": 8011160, "name": "Berlin Hbf", "arr": "17:20", "platform": "8"}]},
            {"train": "ICE 745", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Berlin Hbf - Frankfurt(Main)Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8011160, "name": "Berlin Hbf", "dep": "07:00", "platform": "5"},
                       {"eva": 8000105, "name": "Frankfurt(Main)Hbf", "arr": "10:33", "platform": "15"}]},
            {"train": "ICE 848", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Berlin Hbf - Frankfurt(Main)Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8011160, "name": "Berlin Hbf", "dep": "10:00", "platform": "6"},
                       {"eva": 8000105, "name": "Frankfurt(Main)Hbf", "arr": "13:48", "platform": "14"}]},
            {"train": "ICE 851", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Berlin Hbf - Frankfurt(Main)Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8011160, "name": "Berlin Hbf", "dep": "15:00", "platform": "7"},
                       {"eva": 8000105, "name": "Frankfurt(Main)Hbf", "arr": "18:42", "platform": "16"}]},
            {"train": "ICE 701", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Frankfurt(Main)Hbf - Berlin Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8000105, "name": "Frankfurt(Main)Hbf", "dep": "08:00", "platform": "12"},
                       {"eva": 8011160, "name": "Berlin Hbf", "arr": "11:30", "platform": "5"}]},
            {"train": "ICE 625", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Frankfurt(Main)Hbf - Munich Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8000105, "name": "Frankfurt(Main)Hbf", "dep": "09:00", "platform": "14"},
                       {"eva": 8000261, "name": "Munich Hbf", "arr": "13:30", "platform": "18"}]},
            {"train": "ICE 627", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Frankfurt(Main)Hbf - Munich Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8000105, "name": "Frankfurt(Main)Hbf", "dep": "11:00", "platform": "15"},
                       {"eva": 8000261, "name": "Munich Hbf", "arr": "15:15", "platform": "17"}]},
            {"train": "ICE 629", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Frankfurt(Main)Hbf - Munich Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8000105, "name": "Frankfurt(Main)Hbf", "dep": "13:30", "platform": "13"},
                       {"eva": 8000261, "name": "Munich Hbf", "arr": "18:00", "platform": "19"}]},
            {"train": "ICE 782", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Munich Hbf - Frankfurt(Main)Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8000261, "name": "Munich Hbf", "dep": "08:30", "platform": "16"},
                       {"eva": 8000105, "name": "Frankfurt(Main)Hbf", "arr": "13:00", "platform": "14"}]},
            {"train": "ICE 1503", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Berlin Hbf - Munich Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8011160, "name": "Berlin Hbf", "dep": "08:00", "platform": "6"},
                       {"eva": 8000261, "name": "Munich Hbf", "arr": "13:10", "platform": "16"}]},
            {"train": "ICE 1505", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Berlin Hbf - Munich Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8011160, "name": "Berlin Hbf", "dep": "11:00", "platform": "5"},
                       {"eva": 8000261, "name": "Munich Hbf", "arr": "16:20", "platform": "17"}]},
            {"train": "ICE 525", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Hamburg Hbf - Munich Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8002549, "name": "Hamburg Hbf", "dep": "10:00", "platform": "12"},
                       {"eva": 8000261, "name": "Munich Hbf", "arr": "16:40", "platform": "18"}]},
            {"train": "ICE 527", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Hamburg Hbf - Munich Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8002549, "name": "Hamburg Hbf", "dep": "13:00", "platform": "11"},
                       {"eva": 8000261, "name": "Munich Hbf", "arr": "19:30", "platform": "15"}]},
            {"train": "ICE 120", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Cologne Hbf - Munich Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8000207, "name": "Cologne Hbf", "dep": "09:00", "platform": "8"},
                       {"eva": 8000261, "name": "Munich Hbf", "arr": "13:30", "platform": "17"}]},
            {"train": "ICE 551", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Hamburg Hbf - Cologne Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8002549, "name": "Hamburg Hbf", "dep": "10:30", "platform": "13"},
                       {"eva": 8000207, "name": "Cologne Hbf", "arr": "14:45", "platform": "10"}]},
            {"train": "ICE 547", "product": "high_speed", "carrier": "DB Fernverkehr",
             "direction": "Berlin Hbf - Cologne Hbf", "date": "2026-09-14", "offset": "+02:00",
             "stops": [{"eva": 8011160, "name": "Berlin Hbf", "dep": "08:00", "platform": "7"},
                       {"eva": 8000207, "name": "Cologne Hbf", "arr": "11:30", "platform": "9"}]},
        ]
        for svc in services:
            for cls in ("1", "2"):
                build(svc, cls)

        # Transfer journey Berlin -> Munich via Hamburg (ICE 78 + ICE 527)
        cls = "2"
        date = "2026-09-14"
        offset = "+02:00"
        d1 = local_dt(date, "08:12", offset)
        a1 = local_dt(date, "11:45", offset)
        d2 = local_dt(date, "13:00", offset)
        a2 = local_dt(date, "19:30", offset)
        jid = "jny_" + _code("ICE78+ICE527|" + date + "|" + cls, 5)
        if jid not in self.config.journeys:
            leg1 = TrainLeg(id="leg_" + _code("ICE78|" + date + "|TR", 5), journey_id=jid, line_name="ICE 78",
                            product_type="high_speed", carrier_name="DB Fernverkehr", direction="Berlin Hbf - Hamburg Hbf",
                            scheduled_departure=_fmt(d1), scheduled_arrival=_fmt(a1),
                            stops=[Stop(eva_id=8011160, name="Berlin Hbf", scheduled_departure=_fmt(d1),
                                        predicted_departure=_fmt(d1), scheduled_platform="5", predicted_platform="5",
                                        sequence=0),
                                   Stop(eva_id=8002549, name="Hamburg Hbf", scheduled_arrival=_fmt(a1),
                                        predicted_arrival=_fmt(a1), arrival_status="SCHEDULED", scheduled_platform="14",
                                        predicted_platform="14", sequence=1)],
                            track="5", remarks=[])
            leg2 = TrainLeg(id="leg_" + _code("ICE527|" + date + "|TR", 5), journey_id=jid, line_name="ICE 527",
                            product_type="high_speed", carrier_name="DB Fernverkehr", direction="Hamburg Hbf - Munich Hbf",
                            scheduled_departure=_fmt(d2), scheduled_arrival=_fmt(a2),
                            stops=[Stop(eva_id=8002549, name="Hamburg Hbf", scheduled_departure=_fmt(d2),
                                        predicted_departure=_fmt(d2), scheduled_platform="11", predicted_platform="11",
                                        sequence=0),
                                   Stop(eva_id=8000261, name="Munich Hbf", scheduled_arrival=_fmt(a2),
                                        predicted_arrival=_fmt(a2), arrival_status="SCHEDULED", scheduled_platform="15",
                                        predicted_platform="15", sequence=1)],
                            track="11", remarks=[])
            duration = int((a2 - d1).total_seconds() // 60)
            journey = Journey(id=jid, origin_eva_id=8011160, destination_eva_id=8000261,
                              planned_departure=_fmt(d1), planned_arrival=_fmt(a2), duration_minutes=duration,
                              transfers=1, status="PLANNED", legs=[leg1, leg2], fares_available=True, **{"class_": cls})
            self.config.journeys[jid] = journey
            for product, (ex, rf, sr) in conditions.items():
                oid = "off_" + _code(jid + "|" + product + "|" + cls, 5)
                price = base_prices[(product, cls)]
                expires = _fmt(_eod(local_dt(date, "00:00", offset)) - timedelta(days=2))
                offer = FareOffer(id=oid, journey_id=jid, product_name=product,
                                  price_per_passenger=MoneyAmount(amount=price), total_price=MoneyAmount(amount=price),
                                  railcard_reduction=Railcard(type="BahnCard 25", discount_percent=25),
                                  conditions=FareConditions(exchangeable=ex, refundable=rf, seat_reservation_required=sr),
                                  expires_at=expires, **{"class_": cls})
                self.config.offers[oid] = offer

    # ---- tools ------------------------------------------------------------
    @tool
    def get_desk_profile(self) -> dict:
        """Return the operator's configuration and simulated clock.

        Returns:
            The DeskProfile record with policy windows and today's simulated datetime.
        """
        p = self.config.profile
        return {
            "operator_name": p.operator_name, "currency": p.currency, "default_class": p.default_class,
            "policy_windows": p.policy_windows.model_dump(), "today": self.config.current_time,
        }

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None, limit: int = 100) -> dict:
        """Return a closed reference vocabulary.

        Args:
            table: One of product_types, fare_products, passenger_types, railcards,
                delay_causes, journey_statuses, claim_kinds, compensation_rates,
                booking_statuses, ticket_statuses, or error_codes.
            query: Optional substring filter.
            limit: Maximum rows to return.

        Returns:
            Dictionary with the table name and filtered data rows.
        """
        tables = {
            "product_types": ["high_speed", "intercity", "regional", "night"],
            "fare_products": ["Super Sparpreis", "Sparpreis", "Flexpreis", "Deutschlandticket"],
            "passenger_types": [
                {"type": "adult", "description": "16-59 years"},
                {"type": "child", "description": "4-14 years"},
                {"type": "youth", "description": "15-26 years"},
                {"type": "senior", "description": "60+ years"},
            ],
            "railcards": [
                {"type": "BahnCard 25", "discount_percent": 25},
                {"type": "BahnCard 50", "discount_percent": 50},
                {"type": "BahnCard 100", "discount_percent": 100},
            ],
            "delay_causes": [
                {"cause": "operator", "liability": "responsible"},
                {"cause": "rolling_stock", "liability": "responsible"},
                {"cause": "passenger_incident", "liability": "responsible"},
                {"cause": "infrastructure", "liability": "excluded"},
                {"cause": "weather", "liability": "excluded"},
                {"cause": "force_majeure", "liability": "excluded"},
            ],
            "journey_statuses": ["PLANNED", "ADDED", "ALTERED", "PART_CANCELLED", "CANCELLED"],
            "claim_kinds": ["compensation", "refund", "rerouting", "seat_refund"],
            "compensation_rates": [
                {"min_delay": 60, "percent": 25},
                {"min_delay": 120, "percent": 50},
            ],
            "booking_statuses": ["RESERVED", "CONFIRMED", "TICKETED", "CANCELLED"],
            "ticket_statuses": ["ISSUED", "USED", "EXPIRED", "CANCELLED"],
            "error_codes": ["OFFER_EXPIRED", "OFFER_NOT_FOUND", "UNKNOWN_TABLE", "INVALID_QUERY",
                            "STATION_NOT_FOUND", "JOURNEY_NOT_FOUND", "BOOKING_NOT_FOUND",
                            "TICKET_NOT_FOUND", "CLAIM_NOT_FOUND", "INVALID_CAUSE", "DUPLICATE_CLAIM",
                            "CLAIM_NOT_APPROVED", "CLAIM_NOT_SUBMITTED", "CLAIM_NOT_OPEN",
                            "TICKET_NOT_REFUNDABLE", "BOOKING_NOT_CANCELLABLE", "NO_ALTERNATIVE",
                            "INSUFFICIENT_INPUT", "INVALID_MODE", "INVALID_DATETIME", "INVALID_STATION",
                            "DELAY_BELOW_THRESHOLD", "PAYMENT_REQUIRED", "BOOKING_NOT_TICKETABLE",
                            "NOT_COMPARABLE", "INVALID_PASSENGER", "SUBJECT_NOT_FOUND", "TICKET_ALREADY_REFUNDED"],
        }
        if table not in tables:
            return self._err("UNKNOWN_TABLE", "Unknown reference table. Available tables: "
                             + ", ".join(tables) + ".", ["table"])
        rows = tables[table]
        if query:
            rows = [r for r in rows if query.lower() in str(r).lower()]
        rows = rows[:limit]
        return {"table": table, "data": rows, "count": len(rows), "next": None}

    @tool
    def search_stations(self, query: str, limit: int = 10) -> dict:
        """Search stations by name/title substring to discover EVA codes.

        Args:
            query: Substring to match station names or titles.
            limit: Maximum number of stations.

        Returns:
            List envelope of matching stations.
        """
        if not query or not query.strip():
            return self._err("INVALID_QUERY", "Query must not be empty.", ["query"])
        q = query.strip().lower()
        matched = []
        for s in self.config.stations.values():
            if q in s.name.lower() or q in s.title.lower():
                d = s.model_dump()
                d["location"] = {"latitude": d["location"]["latitude"], "longitude": d["location"]["longitude"]}
                matched.append(d)
        matched.sort(key=lambda x: x["eva_id"])
        matched = matched[:limit]
        return {"data": matched, "count": len(matched), "next": None}

    @tool
    def get_station(self, eva_id: int) -> dict:
        """Read one station by EVA code.

        Args:
            eva_id: EVA/IBNR station code.

        Returns:
            The station record.
        """
        s = self._get_station(eva_id)
        if s is None:
            return self._err("STATION_NOT_FOUND", "Unknown station.", ["eva_id"])
        d = s.model_dump()
        d["location"] = {"latitude": d["location"]["latitude"], "longitude": d["location"]["longitude"]}
        return d

    @tool
    def list_journeys(self, origin_eva_id: int, destination_eva_id: int, departing_at: str,
                      class_: str = "2", passengers: Optional[List[str]] = None,
                      max_transfers: int = 3, filter_products: Optional[List[str]] = None) -> dict:
        """Plan journeys between two stations on a date/class.

        Args:
            origin_eva_id: Origin EVA code.
            destination_eva_id: Destination EVA code.
            departing_at: Departure datetime (ISO 8601).
            class_: Travel class '1' or '2'.
            passengers: Passenger types.
            max_transfers: Maximum allowed transfers.
            filter_products: Allowed product types.

        Returns:
            List envelope of journeys with legs and status.
        """
        if self._get_station(origin_eva_id) is None or self._get_station(destination_eva_id) is None:
            return self._err("INVALID_STATION", "Unknown origin or destination station.",
                             ["origin_eva_id", "destination_eva_id"])
        dep = _parse(departing_at)
        if dep is None:
            return self._err("INVALID_DATETIME", "departing_at must be a valid ISO-8601 datetime.", ["departing_at"])
        if class_ not in ("1", "2"):
            return self._err("INVALID_CLASS", "class must be '1' or '2'.", ["class"])
        allowed_products = set(filter_products) if filter_products else None
        results = []
        for j in self.config.journeys.values():
            if j.origin_eva_id != origin_eva_id or j.destination_eva_id != destination_eva_id:
                continue
            if getattr(j, "class_") != class_:
                continue
            if j.transfers > max_transfers:
                continue
            if j.status == "CANCELLED":
                continue
            jdep = _parse(j.planned_departure)
            if jdep is None or jdep.date() != dep.date():
                continue
            if allowed_products is not None and not all(leg.product_type in allowed_products for leg in j.legs):
                continue
            d = j.model_dump()
            
            results.append(d)
        results.sort(key=lambda x: x["planned_departure"])
        return {"count": len(results), "next": None, "data": results}

    @tool
    def get_journey(self, journey_id: str) -> dict:
        """Refresh one journey including latest prognosis.

        Args:
            journey_id: Journey id from list_journeys.

        Returns:
            The journey record.
        """
        j = self.config.journeys.get(journey_id)
        if j is None:
            return self._err("JOURNEY_NOT_FOUND", "Unknown journey.", ["journey_id"])
        d = j.model_dump()
        
        return d

    @tool
    def list_fare_offers(self, journey_id: str, passengers: Optional[List[str]] = None) -> dict:
        """List priced products for a journey and its passengers.

        Args:
            journey_id: Journey id.
            passengers: Passenger types.

        Returns:
            List envelope of fare offers.
        """
        j = self.config.journeys.get(journey_id)
        if j is None:
            return self._err("JOURNEY_NOT_FOUND", "Unknown journey.", ["journey_id"])
        n = max(1, len(passengers)) if passengers else 1
        results = []
        for o in self.config.offers.values():
            if o.journey_id != journey_id:
                continue
            if getattr(o, "class_") != getattr(j, "class_"):
                continue
            d = o.model_dump()
            
            d["total_price"] = {"amount": _mul(str(o.price_per_passenger.amount), n), "currency": "EUR"}
            results.append(d)
        order = {"Super Sparpreis": 0, "Sparpreis": 1, "Flexpreis": 2}
        results.sort(key=lambda x: order.get(x["product_name"], 9))
        return {"data": results, "count": len(results), "next": None}

    @tool
    def get_fare_offer(self, offer_id: str) -> dict:
        """Read one offer's conditions and expiry.

        Args:
            offer_id: Offer id from list_fare_offers.

        Returns:
            The fare offer record.
        """
        o = self.config.offers.get(offer_id)
        if o is None:
            return self._err("OFFER_NOT_FOUND", "Unknown offer.", ["offer_id"])
        d = o.model_dump()
        
        return d

    def _passenger_view(self, p: BookingPassenger) -> dict:
        d = p.model_dump()
        d.pop("birth_date", None)
        d.pop("booking_id", None)
        d.pop("seat_preferences", None)
        return d

    def _booking_view(self, bid: str, include_tickets: bool) -> dict:
        b = self.config.bookings[bid]
        d = b.model_dump()
        
        d["passengers"] = [self._passenger_view(p) for p in b.passengers]
        if include_tickets:
            d["tickets"] = [self._effective_ticket(self.config.tickets[t])
                            for t in b.ticket_ids if t in self.config.tickets]
        return d

    @tool
    def create_booking(self, selected_offer: dict, passengers: list, payment_method: str,
                       seat_reservations: Optional[list] = None) -> dict:
        """Reserve a fare offer into a RESERVED booking.

        Args:
            selected_offer: Dict with offer_id (and optional class).
            passengers: List of passenger dicts.
            payment_method: Payment method (e.g. 'card').
            seat_reservations: Optional list of seat reservations.

        Returns:
            Booking with id and booking_reference.
        """
        oid = (selected_offer or {}).get("offer_id")
        offer = self.config.offers.get(oid or "")
        if offer is None:
            return self._err("OFFER_NOT_FOUND", "Unknown offer.", ["selected_offer"])
        if self.config.journeys.get(offer.journey_id) is None:
            return self._err("JOURNEY_NOT_FOUND", "Offer's journey is unknown.", ["selected_offer"])
        if not payment_method or not str(payment_method).strip():
            return self._err("PAYMENT_REQUIRED", "A payment method is required.", ["payment_method"])
        if not passengers:
            return self._err("INVALID_PASSENGER", "At least one passenger is required.", ["passengers"])
        valid_types = {"adult", "child", "youth", "senior"}
        parsed = []
        for p in passengers:
            if not isinstance(p, dict):
                return self._err("INVALID_PASSENGER",
                                 "Each passenger must be a dict with first_name, last_name, type and birth_date.",
                                 ["passengers"])
            fn = (p or {}).get("first_name", "")
            ln = (p or {}).get("last_name", "")
            ptype = (p or {}).get("type")
            birth = (p or {}).get("birth_date")
            if not fn or not ln:
                return self._err("INVALID_PASSENGER", "Passenger first_name and last_name are required.", ["passengers"])
            if ptype not in valid_types:
                return self._err("INVALID_PASSENGER", f"Unknown passenger type '{ptype}'.", ["passengers"])
            if _parse(birth) is None:
                return self._err("INVALID_PASSENGER", "passenger birth_date must be a valid ISO date.", ["passengers"])
            railcard = (p or {}).get("railcard")
            rc = None
            if railcard:
                rtype = railcard.get("type")
                if rtype not in ("BahnCard 25", "BahnCard 50", "BahnCard 100"):
                    return self._err("INVALID_PASSENGER", f"Unknown railcard '{rtype}'.", ["passengers"])
                pct = railcard.get("discount_percent")
                if pct is None:
                    pct = {"BahnCard 25": 25, "BahnCard 50": 50, "BahnCard 100": 100}[rtype]
                rc = Railcard(type=rtype, discount_percent=pct)
            parsed.append({"first_name": fn, "last_name": ln, "type": ptype, "birth_date": birth, "railcard": rc})

        bid = self._alloc("bk_", "booking_seq", self.config.bookings)
        self.config.booking_ref_seq += 1
        bref = "BR-" + _b36(self.config.booking_ref_seq)
        total = _mul(offer.price_per_passenger.amount, len(parsed))
        now = self.config.current_time
        b = Booking(id=bid, booking_reference=bref, journey_id=offer.journey_id, offer_id=offer.id,
                    passengers=[], class_=getattr(offer, "class_"), total_amount=MoneyAmount(amount=total),
                    status="RESERVED", payment_method=payment_method, created_at=now, ticket_ids=[])
        self.config.bookings[bid] = b
        pset = dict(self.config.bookings)
        for p in parsed:
            pid = self._alloc("psg_", "passenger_seq", pset)
            pset[pid] = True
            bp = BookingPassenger(id=pid, booking_id=bid, first_name=p["first_name"], last_name=p["last_name"],
                                  type=p["type"], birth_date=p["birth_date"], railcard=p["railcard"])
            self.config.bookings[bid].passengers.append(bp)
        return self._booking_view(bid, include_tickets=False)

    @tool
    def get_booking(self, booking_id: str) -> dict:
        """Read a booking's current state.

        Args:
            booking_id: Booking id.

        Returns:
            The booking record.
        """
        if booking_id not in self.config.bookings:
            return self._err("BOOKING_NOT_FOUND", "Unknown booking.", ["booking_id"])
        return self._booking_view(booking_id, include_tickets=True)

    @tool
    def list_bookings(self, passenger_name: Optional[str] = None, departure_from: Optional[str] = None,
                      departure_to: Optional[str] = None, status: Optional[str] = None, limit: int = 50) -> dict:
        """List bookings as a desk queue.

        Args:
            passenger_name: Substring of passenger last name.
            departure_from: Lower departure bound.
            departure_to: Upper departure bound.
            status: Booking status filter.
            limit: Maximum rows.

        Returns:
            List envelope of booking summaries.
        """
        valid_statuses = {"RESERVED", "CONFIRMED", "TICKETED", "CANCELLED"}
        if status and status not in valid_statuses:
            return self._err("INVALID_STATUS", "Unknown booking status.", ["status"])
        df = _parse(departure_from) if departure_from else None
        dt_ = _parse(departure_to) if departure_to else None
        rows = []
        for b in self.config.bookings.values():
            if status and b.status != status:
                continue
            if passenger_name:
                nm = passenger_name.strip().lower()
                if not any(nm in p.last_name.lower() for p in b.passengers):
                    continue
            j = self.config.journeys.get(b.journey_id)
            dep = _parse(j.planned_departure) if j else None
            if df and (dep is None or dep < df):
                continue
            if dt_ and (dep is None or dep > dt_):
                continue
            rows.append({"id": b.id, "booking_reference": b.booking_reference, "journey_id": b.journey_id,
                         "offer_id": b.offer_id, "status": b.status, "class": getattr(b, "class_"),
                         "created_at": b.created_at})
        rows.sort(key=lambda x: x["created_at"], reverse=True)
        rows = rows[:limit]
        return {"data": rows, "count": len(rows), "next": None}

    @tool
    def issue_ticket(self, booking_id: str) -> dict:
        """Confirm payment and mint Ticket(s) for a booking.

        Args:
            booking_id: Booking id to ticket.

        Returns:
            Booking enriched with issued tickets.
        """
        b = self.config.bookings.get(booking_id)
        if b is None:
            return self._err("BOOKING_NOT_FOUND", "Unknown booking.", ["booking_id"])
        if b.status != "RESERVED":
            return self._err("BOOKING_NOT_TICKETABLE",
                             "Booking is not in a ticketing state (must be RESERVED).", ["booking_id"])
        offer = self.config.offers.get(b.offer_id)
        if offer is None:
            return self._err("OFFER_NOT_FOUND", "Unknown offer on booking.", ["booking_id"])
        now = self._now()
        expiry = _parse(offer.expires_at)
        if expiry is not None and now is not None and now > expiry:
            return self._err("OFFER_EXPIRED",
                             "The selected fare offer is no longer available; refresh get_fare_offer and rebook.",
                             ["offer_id"])
        journey = self.config.journeys.get(b.journey_id)
        tstart = journey.planned_departure if journey else self.config.current_time
        tend = journey.planned_arrival if journey else tstart
        b.status = "CONFIRMED"
        b.confirmed_at = self.config.current_time
        b.status = "TICKETED"
        b.ticketed_at = self.config.current_time
        for idx, p in enumerate(b.passengers):
            tid = self._alloc("tic_", "ticket_seq", self.config.tickets)
            seat_res = SeatReservation(coach="21", seat=str(42 + idx + 1), car_class=getattr(b, "class_"))
            t = Ticket(id=tid, booking_id=b.id, booking_reference=b.booking_reference, passenger_ids=[p.id],
                       status="ISSUED", travel_period_start=tstart, travel_period_end=tend,
                       seat_reservation=seat_res, document_url=f"https://example.com/tickets/{tid}.pdf",
                       issued_at=self.config.current_time, cancelled_at=None)
            self.config.tickets[tid] = t
            b.ticket_ids.append(tid)
        return self._booking_view(booking_id, include_tickets=True)

    @tool
    def list_tickets(self, booking_id: Optional[str] = None, status: Optional[str] = None, limit: int = 50) -> dict:
        """List tickets as inventory.

        Args:
            booking_id: Booking id filter.
            status: Ticket status filter.
            limit: Maximum rows.

        Returns:
            List envelope of ticket summaries.
        """
        valid_statuses = {"ISSUED", "USED", "EXPIRED", "CANCELLED"}
        if status and status not in valid_statuses:
            return self._err("INVALID_STATUS", "Unknown ticket status.", ["status"])
        rows = []
        for t in self.config.tickets.values():
            if booking_id and t.booking_id != booking_id:
                continue
            eff = self._effective_ticket(t)
            if status and eff["status"] != status:
                continue
            rows.append({"id": eff["id"], "booking_id": eff["booking_id"], "booking_reference": eff["booking_reference"],
                         "status": eff["status"], "travel_period_start": eff["travel_period_start"],
                         "travel_period_end": eff["travel_period_end"]})
        rows.sort(key=lambda x: x.get("issued_at", "") or x.get("id", ""), reverse=True)
        rows = rows[:limit]
        return {"data": rows, "count": len(rows), "next": None}

    @tool
    def get_ticket(self, ticket_id: str) -> dict:
        """Read one ticket.

        Args:
            ticket_id: Ticket id.

        Returns:
            The ticket record with effective status.
        """
        t = self.config.tickets.get(ticket_id)
        if t is None:
            return self._err("TICKET_NOT_FOUND", "Unknown ticket.", ["ticket_id"])
        return self._effective_ticket(t)

    @tool
    def record_delay_event(self, train_number: str, offering_line: str, leg_start_stop_id: int,
                           leg_end_stop_id: int, departure_planned: Optional[str] = None,
                           departure_predicted: Optional[str] = None, arrival_planned: Optional[str] = None,
                           arrival_predicted: Optional[str] = None, arrival_delay_minutes: int = 0,
                           cause: str = "operator", journey_status_after: str = "ALTERED") -> dict:
        """Deliver an inbound disruption and link affected tickets.

        Args:
            train_number: Train number.
            offering_line: Service line.
            leg_start_stop_id: Leg start EVA code.
            leg_end_stop_id: Leg end EVA code.
            departure_planned: Planned departure.
            departure_predicted: Predicted departure.
            arrival_planned: Planned arrival.
            arrival_predicted: Predicted arrival.
            arrival_delay_minutes: Arrival delay in minutes.
            cause: Delay cause.
            journey_status_after: Journey status after event.

        Returns:
            The delay event and linked ticket ids.
        """
        valid_causes = {"operator", "rolling_stock", "passenger_incident", "infrastructure", "weather", "force_majeure"}
        if cause not in valid_causes:
            return self._err("INVALID_CAUSE", "Unknown delay cause.", ["cause"])
        valid_status = {"PLANNED", "ADDED", "ALTERED", "PART_CANCELLED", "CANCELLED"}
        if journey_status_after not in valid_status:
            return self._err("INVALID_STATUS", "Unknown journey status.", ["journey_status_after"])
        if arrival_delay_minutes < 0:
            return self._err("INVALID_DELAY", "arrival_delay_minutes must be non-negative.", ["arrival_delay_minutes"])
        if int(leg_start_stop_id) < 0 or int(leg_end_stop_id) < 0:
            return self._err("INVALID_STATION", "Leg station ids must be non-negative EVA codes.", ["leg_start_stop_id", "leg_end_stop_id"])
        did = self._alloc("dly_", "delay_seq", self.config.delay_events)
        linked = self._matching_tickets(offering_line or train_number, int(leg_start_stop_id), int(leg_end_stop_id))
        ev = DelayEvent(id=did, train_number=train_number, offering_line=offering_line,
                        leg_start_stop_id=int(leg_start_stop_id), leg_end_stop_id=int(leg_end_stop_id),
                        departure_planned=departure_planned, departure_predicted=departure_predicted,
                        arrival_planned=arrival_planned, arrival_predicted=arrival_predicted,
                        arrival_delay_minutes=arrival_delay_minutes, cause=cause,
                        journey_status_after=journey_status_after, delivered_at=self.config.current_time,
                        acknowledged=False, linked_ticket_ids=linked)
        self.config.delay_events[did] = ev
        return {"id": did, "train_number": train_number, "arrival_delay_minutes": arrival_delay_minutes,
                "cause": cause, "acknowledged": False, "linked_ticket_ids": linked}

    def _compute_compensation_inner(self, booking_id: str, delay_event_id: Optional[str]):
        ev = None
        booking = None
        if booking_id:
            booking = self.config.bookings.get(booking_id)
            if booking is None:
                return None, self._err("BOOKING_NOT_FOUND", "Unknown booking.", ["booking_id"])
        if delay_event_id:
            ev = self.config.delay_events.get(delay_event_id)
            if ev is None:
                return None, self._err("DELAY_NOT_FOUND", "Unknown delay event.", ["delay_event_id"])
        if booking is None and ev is not None:
            if ev.linked_ticket_ids:
                t = self.config.tickets.get(ev.linked_ticket_ids[0])
                if t:
                    booking = self.config.bookings.get(t.booking_id)
        elif booking is not None and ev is not None:
            b_tickets = {t.id for t in self.config.tickets.values() if t.booking_id == booking.id}
            if not any(x in ev.linked_ticket_ids for x in b_tickets):
                return None, self._err("NO_DELAY_EVENT",
                                       "Delay event is not linked to any ticket of this booking.",
                                       ["booking_id", "delay_event_id"])
        elif booking is None and ev is None:
            return None, self._err("INSUFFICIENT_INPUT", "Provide either booking_id or delay_event_id.",
                                   ["booking_id", "delay_event_id"])
        if booking is None and ev is not None:
            return None, self._err("BOOKING_NOT_FOUND", "No booking linked to this delay event.", ["delay_event_id"])
        # Only booking_id supplied: resolve its linked delay event so a single
        # argument works (documented as 'alternative to delay_event_id').
        if booking is not None and ev is None:
            ev = self._event_for_booking(booking.id)
            if ev is None:
                return None, self._err("NO_DELAY_EVENT", "No delay event linked to this booking.", ["booking_id"])
        # Both supplied: booking always wins; verify the explicit delay event
        # matches it, otherwise refuse before computing anything.
        if booking is not None and ev is not None:
            b_tickets = {t.id for t in self.config.tickets.values() if t.booking_id == booking.id}
            if not any(x in ev.linked_ticket_ids for x in b_tickets):
                return None, self._err("NO_DELAY_EVENT",
                                       "Delay event is not linked to any ticket of this booking.",
                                       ["booking_id", "delay_event_id"])
        basis = booking.total_amount.amount
        delay = ev.arrival_delay_minutes
        percent = 50 if delay >= 120 else (25 if delay >= 60 else 0)
        liability = self._liability_for_cause(ev.cause)
        amount = _mul(basis, percent / 100.0)
        notes = f"arrival delay {delay}min => {percent}% of price"
        return (ev, booking, percent, amount, liability, basis, notes, delay), None

    @tool
    def list_delay_events(self, train_number: Optional[str] = None, cause: Optional[str] = None,
                          acknowledged: Optional[bool] = None, booking_id: Optional[str] = None,
                          limit: int = 50) -> dict:
        """List recorded disruption events, newest recording first (read-only).

        Args:
            train_number: Only events recorded for this train number.
            cause: Only events with this delay cause.
            acknowledged: Only events with this acknowledgement flag.
            booking_id: Only events linked to a ticket of this booking.
            limit: Maximum rows to return.

        Returns:
            List envelope of stored delay event records.
        """
        if cause is not None and cause.strip() not in (
                "operator", "rolling_stock", "passenger_incident",
                "infrastructure", "weather", "force_majeure"):
            return self._err("INVALID_CAUSE", "Unknown delay cause.", ["cause"])
        if limit is None or limit < 1:
            return self._err("INSUFFICIENT_INPUT", "limit must be a positive integer.", ["limit"])
        linked_ids: Optional[set] = None
        if booking_id is not None:
            if booking_id not in self.config.bookings:
                return self._err("BOOKING_NOT_FOUND", "Unknown booking.", ["booking_id"])
            linked_ids = {t.id for t in self.config.tickets.values() if t.booking_id == booking_id}
        rows = []
        for ev in self.config.delay_events.values():
            if train_number is not None and ev.train_number != train_number:
                continue
            if cause is not None and ev.cause != cause:
                continue
            if acknowledged is not None and ev.acknowledged != acknowledged:
                continue
            if linked_ids is not None and not any(t in ev.linked_ticket_ids for t in linked_ids):
                continue
            rows.append(ev.model_dump())
        rows.sort(key=lambda r: (_seq_of_id(r["id"], "dly_"), r["id"]), reverse=True)
        rows = rows[:int(limit)]
        return {"data": rows, "count": len(rows), "next": None}

    @tool
    def compute_compensation(self, booking_id: Optional[str] = None, delay_event_id: Optional[str] = None) -> dict:
        """Compute compensation percent, amount, and liability (read-only).

        Args:
            booking_id: Booking id (alternative to delay_event_id).
            delay_event_id: Delay event id (alternative to booking_id).

        Returns:
            Compensation decision support result.
        """
        res, err = self._compute_compensation_inner(booking_id, delay_event_id)
        if err:
            return err
        ev, booking, percent, amount, liability, basis, notes, delay = res
        return {"liability": liability, "percent": percent, "delay_minutes": delay,
                "amount": self._money(amount), "basis_price": self._money(basis), "notes": notes}

    @tool
    def submit_compensation_claim(self, booking_id: str, delay_event_id: str,
                                  claimant_name: Optional[str] = None) -> dict:
        """Open a compensation claim with a 30-day payment deadline.

        Args:
            booking_id: Booking id.
            delay_event_id: Delay event id.
            claimant_name: Claimant display name.

        Returns:
            The created compensation claim.
        """
        res, err = self._compute_compensation_inner(booking_id, delay_event_id)
        if err:
            return err
        ev, booking, percent, amount, liability, basis, notes, delay = res
        if delay < 60:
            return self._err("DELAY_BELOW_THRESHOLD",
                             "Compensation only applies from 60 minutes arrival delay.", ["delay_event_id"])
        for c in self.config.claims.values():
            if c.kind == "compensation" and c.booking_id == booking_id and c.delay_event_id == delay_event_id:
                return self._err("DUPLICATE_CLAIM", "A claim already exists for this booking and delay event.",
                                 ["booking_id", "delay_event_id"])
        ticket = None
        for t in self.config.tickets.values():
            if t.booking_id == booking_id and t.status != "CANCELLED":
                ticket = t
                break
        if ticket is None:
            return self._err("TICKET_NOT_FOUND", "No ticketed ticket found for this booking.", ["booking_id"])
        name = claimant_name or (f"{booking.passengers[0].first_name} {booking.passengers[0].last_name}"
                                 if booking.passengers else "Passenger")
        now = self._now()
        days = self.config.profile.policy_windows.compensation_pay_days
        due_at = _fmt(_eod(now + timedelta(days=days)))
        status = "SUBMITTED" if liability == "responsible" else "EXCLUDED"
        cid = self._alloc("clm_", "claim_seq", self.config.claims)
        claim = PassengerClaim(id=cid, kind="compensation", booking_id=booking_id, ticket_id=ticket.id,
                               delay_event_id=delay_event_id, claimant_name=name,
                               claimed_amount=MoneyAmount(amount=amount), status=status, liability=liability,
                               decision_notes=notes, due_at=due_at, resolved_at=None)
        self.config.claims[cid] = claim
        d = claim.model_dump()
        d["claimed_amount"] = {"amount": d["claimed_amount"]["amount"], "currency": "EUR"}
        return d

    @tool
    def pay_compensation(self, claim_id: str, mode: str = "money", paid_at: Optional[str] = None) -> dict:
        """Pay an approved compensation claim in money or credit.

        Args:
            claim_id: Claim id.
            mode: 'money' or 'credit'.
            paid_at: Payment datetime (defaults to clock).

        Returns:
            The PAID compensation claim with payout.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", "Unknown claim.", ["claim_id"])
        if claim.kind != "compensation":
            return self._err("CLAIM_NOT_APPROVED", "Claim is not a compensation claim.", ["claim_id"])
        if claim.liability != "responsible":
            return self._err("CLAIM_NOT_APPROVED", "Claim is not payable (liability excluded).", ["claim_id"])
        if claim.status not in ("SUBMITTED", "RESPONSIBLE", "APPROVED"):
            return self._err("CLAIM_NOT_APPROVED", "Claim is not in a payable state.", ["claim_id"])
        if mode not in ("money", "credit"):
            return self._err("INVALID_MODE", "mode must be 'money' or 'credit'.", ["mode"])
        if paid_at:
            pay = _parse(paid_at)
            if pay is None:
                return self._err("INVALID_DATETIME", "paid_at must be a valid ISO-8601 datetime.", ["paid_at"])
        else:
            pay = self._now()
        pay_str = _fmt(pay)
        self.config.payout_seq += 1
        ref = "PY-" + _b36(self.config.payout_seq)
        valid_until = None
        if mode == "credit":
            months = self.config.profile.policy_windows.travel_credit_validity_months
            valid_until = _fmt(_add_months_eod(pay, months))
        claim.payout = Payout(mode=mode, amount=claim.claimed_amount.amount, reference=ref,
                              paid_at=pay_str, valid_until=valid_until)
        claim.status = "PAID"
        claim.resolved_at = pay_str
        violations = []
        if _parse(claim.due_at) and pay and pay > _parse(claim.due_at):
            violations.append({"code": "LATE_PAYMENT", "detail": f"Paid after statutory due_at {claim.due_at}"})
        d = claim.model_dump()
        d["claimed_amount"] = {"amount": d["claimed_amount"]["amount"], "currency": "EUR"}
        if violations:
            d["violations"] = violations
        return d

    @tool
    def request_ticket_refund(self, booking_id: Optional[str] = None, ticket_id: Optional[str] = None,
                              full_or_partial: str = "full") -> dict:
        """Open a refund claim for a cancelled or not-provided service.

        Args:
            booking_id: Booking id (alternative to ticket_id).
            ticket_id: Ticket id (alternative to booking_id).
            full_or_partial: 'full' or 'partial'.

        Returns:
            The created refund claim.
        """
        ticket = None
        if ticket_id:
            ticket = self.config.tickets.get(ticket_id)
            if ticket is None:
                return self._err("TICKET_NOT_FOUND", "Unknown ticket.", ["ticket_id"])
        elif booking_id:
            b = self.config.bookings.get(booking_id)
            if b is None:
                return self._err("BOOKING_NOT_FOUND", "Unknown booking.", ["booking_id"])
            cands = [t for t in self.config.tickets.values() if t.booking_id == booking_id and t.status != "CANCELLED"]
            if not cands:
                return self._err("TICKET_NOT_REFUNDABLE", "Booking has no ticketed, non-refunded ticket.", ["booking_id"])
            ticket = cands[0]
        else:
            return self._err("INSUFFICIENT_INPUT", "Provide either booking_id or ticket_id.",
                             ["booking_id", "ticket_id"])
        if ticket.status == "CANCELLED":
            return self._err("TICKET_ALREADY_REFUNDED", "Ticket is already refunded (CANCELLED).", ["ticket_id"])
        if ticket.status != "ISSUED":
            return self._err("TICKET_NOT_REFUNDABLE", "Ticket is not in a refundable state.", ["ticket_id"])
        if full_or_partial not in ("full", "partial"):
            return self._err("INVALID_MODE", "full_or_partial must be 'full' or 'partial'.", ["full_or_partial"])
        for c in self.config.claims.values():
            if c.kind == "refund" and c.ticket_id == ticket.id and c.status not in ("PAID", "DECLINED"):
                return self._err("TICKET_ALREADY_REFUNDED", "An open refund claim already exists for this ticket.",
                                 ["ticket_id"])
        booking = self.config.bookings[ticket.booking_id]
        frac = 1.0 if full_or_partial == "full" else 0.5
        amount = _mul(booking.total_amount.amount, frac)
        name = f"{booking.passengers[0].first_name} {booking.passengers[0].last_name}" if booking.passengers else "Passenger"
        now = self._now()
        days = self.config.profile.policy_windows.refund_pay_days
        due_at = _fmt(_eod(now + timedelta(days=days)))
        cid = self._alloc("clm_", "claim_seq", self.config.claims)
        claim = PassengerClaim(id=cid, kind="refund", booking_id=booking.id, ticket_id=ticket.id, delay_event_id=None,
                               claimant_name=name, claimed_amount=MoneyAmount(amount=amount), status="SUBMITTED",
                               liability="responsible", decision_notes=f"{full_or_partial} refund of ticket price",
                               due_at=due_at, resolved_at=None)
        self.config.claims[cid] = claim
        d = claim.model_dump()
        d["claimed_amount"] = {"amount": d["claimed_amount"]["amount"], "currency": "EUR"}
        return d

    @tool
    def process_ticket_refund(self, claim_id: str, mode: str = "money", paid_at: Optional[str] = None) -> dict:
        """Settle a refund claim and void the ticket's onward validity.

        Args:
            claim_id: Refund claim id.
            mode: 'money' or 'credit'.
            paid_at: Payment datetime.

        Returns:
            The PAID refund claim.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", "Unknown claim.", ["claim_id"])
        if claim.kind != "refund":
            return self._err("CLAIM_NOT_SUBMITTED", "Claim is not a refund claim.", ["claim_id"])
        if claim.status != "SUBMITTED":
            return self._err("CLAIM_NOT_SUBMITTED", "Claim is not in a refundable state.", ["claim_id"])
        if mode not in ("money", "credit"):
            return self._err("INVALID_MODE", "mode must be 'money' or 'credit'.", ["mode"])
        ticket = self.config.tickets.get(claim.ticket_id or "")
        if ticket is None:
            return self._err("TICKET_NOT_FOUND", "Refund claim references unknown ticket.", ["claim_id"])
        if paid_at:
            pay = _parse(paid_at)
            if pay is None:
                return self._err("INVALID_DATETIME", "paid_at must be a valid ISO-8601 datetime.", ["paid_at"])
        else:
            pay = self._now()
        pay_str = _fmt(pay)
        self.config.payout_seq += 1
        ref = "RF-" + _b36(self.config.payout_seq)
        valid_until = None
        if mode == "credit":
            months = self.config.profile.policy_windows.travel_credit_validity_months
            valid_until = _fmt(_add_months_eod(pay, months))
        claim.payout = Payout(mode=mode, amount=claim.claimed_amount.amount, reference=ref,
                              paid_at=pay_str, valid_until=valid_until)
        claim.status = "PAID"
        claim.resolved_at = pay_str
        ticket.status = "CANCELLED"
        ticket.cancelled_at = pay_str
        violations = []
        if _parse(claim.due_at) and pay and pay > _parse(claim.due_at):
            violations.append({"code": "LATE_PAYMENT", "detail": f"Refund paid after statutory due_at {claim.due_at}"})
        d = claim.model_dump()
        if violations:
            d["violations"] = violations
        return d

    @tool
    def request_rerouting(self, booking_id: str, delay_event_id: str,
                          preferred_window: Optional[dict] = None) -> dict:
        """Open a rerouting claim with comparable alternative journeys.

        Args:
            booking_id: Booking id.
            delay_event_id: Delay event id.
            preferred_window: Dict with 'earliest' and/or 'latest' departure bounds.

        Returns:
            The rerouting claim with candidate journeys.
        """
        booking = self.config.bookings.get(booking_id)
        if booking is None:
            return self._err("BOOKING_NOT_FOUND", "Unknown booking.", ["booking_id"])
        ev = self.config.delay_events.get(delay_event_id)
        if ev is None:
            return self._err("DELAY_NOT_FOUND", "Unknown delay event.", ["delay_event_id"])
        journey = self.config.journeys.get(booking.journey_id)
        if journey is None:
            return self._err("JOURNEY_NOT_FOUND", "Booking journey unknown.", ["booking_id"])
        now = self._now()
        window_hours = self.config.profile.policy_windows.reroute_window_hours
        base = _parse(journey.planned_departure) or _parse(journey.planned_arrival) or (_parse(ev.delivered_at) or now)
        pw = preferred_window or {}
        earliest = _parse(pw.get("earliest")) if pw.get("earliest") else base
        latest = _parse(pw.get("latest")) if pw.get("latest") else base + timedelta(hours=window_hours)
        if earliest is None or latest is None:
            return self._err("INVALID_DATETIME", "preferred_window bounds must be valid ISO-8601 datetimes.",
                             ["preferred_window"])
        candidates = []
        for j in self.config.journeys.values():
            if j.id == journey.id:
                continue
            if j.origin_eva_id != journey.origin_eva_id or j.destination_eva_id != journey.destination_eva_id:
                continue
            if j.status == "CANCELLED":
                continue
            if getattr(j, "class_") != getattr(booking, "class_"):
                continue
            dep = _parse(j.planned_departure)
            if dep is None:
                continue
            if dep < earliest or dep > latest:
                continue
            if dep > base + timedelta(hours=window_hours):
                continue
            candidates.append({"id": j.id, "planned_departure": j.planned_departure,
                               "planned_arrival": j.planned_arrival, "status": j.status, "transfers": j.transfers})
        candidates.sort(key=lambda x: x["planned_departure"])
        if not candidates:
            return self._err("NO_ALTERNATIVE", "No comparable alternative found in window.", ["preferred_window"])
        ticket = None
        for t in self.config.tickets.values():
            if t.booking_id == booking_id and t.status != "CANCELLED":
                ticket = t
                break
        name = f"{booking.passengers[0].first_name} {booking.passengers[0].last_name}" if booking.passengers else "Passenger"
        due_at = _fmt(base + timedelta(hours=window_hours))
        cid = self._alloc("clm_", "claim_seq", self.config.claims)
        claim = PassengerClaim(id=cid, kind="rerouting", booking_id=booking_id,
                               ticket_id=ticket.id if ticket else None, delay_event_id=delay_event_id,
                               claimant_name=name, claimed_amount=MoneyAmount(amount=booking.total_amount.amount),
                               status="SUBMITTED", liability="responsible",
                               decision_notes="Comparable rebooking at no extra cost", due_at=due_at, resolved_at=None)
        self.config.claims[cid] = claim
        d = claim.model_dump()
        d["candidate_journeys"] = candidates
        d["due_at"] = due_at
        return d

    @tool
    def rebook_passenger(self, claim_id: str, new_journey_id: str, new_offer_id: str) -> dict:
        """Rebook a passenger to a comparable service at no extra cost.

        Args:
            claim_id: Rerouting claim id.
            new_journey_id: New journey id.
            new_offer_id: New offer id.

        Returns:
            The RESOLVED rerouting claim with new booking/ticket ids.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return self._err("CLAIM_NOT_FOUND", "Unknown claim.", ["claim_id"])
        if claim.kind != "rerouting":
            return self._err("CLAIM_NOT_OPEN", "Claim is not a rerouting claim.", ["claim_id"])
        if claim.status != "SUBMITTED":
            return self._err("CLAIM_NOT_OPEN", "Claim is not in a rebookable state.", ["claim_id"])
        orig_booking = self.config.bookings.get(claim.booking_id)
        new_journey = self.config.journeys.get(new_journey_id)
        new_offer = self.config.offers.get(new_offer_id)
        if orig_booking is None or new_journey is None or new_offer is None:
            return self._err("NOT_COMPARABLE", "Missing booking, journey, or offer.",
                             ["claim_id", "new_journey_id", "new_offer_id"])
        orig_journey = self.config.journeys.get(orig_booking.journey_id)
        if orig_journey is None:
            return self._err("NOT_COMPARABLE", "Original journey unknown.", ["claim_id"])
        if (new_journey.origin_eva_id != orig_journey.origin_eva_id or
                new_journey.destination_eva_id != orig_journey.destination_eva_id):
            return self._err("NOT_COMPARABLE", "New journey is not a comparable service to the original.",
                             ["new_journey_id"])
        if new_offer.journey_id != new_journey.id:
            return self._err("NOT_COMPARABLE", "Offer does not belong to the chosen journey.", ["new_offer_id"])
        if getattr(new_offer, "class_") != getattr(orig_booking, "class_"):
            return self._err("NOT_COMPARABLE", "New offer class differs from original booking.", ["new_offer_id"])

        new_bid = self._alloc("bk_", "booking_seq", self.config.bookings)
        self.config.booking_ref_seq += 1
        new_bref = "BR-" + _b36(self.config.booking_ref_seq)
        total = orig_booking.total_amount.amount  # no extra cost
        new_b = Booking(id=new_bid, booking_reference=new_bref, journey_id=new_journey.id, offer_id=new_offer.id,
                        passengers=[], class_=getattr(orig_booking, "class_"),
                        total_amount=MoneyAmount(amount=total), status="TICKETED",
                        payment_method=orig_booking.payment_method, created_at=self.config.current_time,
                        confirmed_at=self.config.current_time, ticketed_at=self.config.current_time, ticket_ids=[])
        self.config.bookings[new_bid] = new_b
        pset = dict(self.config.bookings)
        for p in orig_booking.passengers:
            pid = self._alloc("psg_", "passenger_seq", pset)
            pset[pid] = True
            bp = BookingPassenger(id=pid, booking_id=new_bid, first_name=p.first_name, last_name=p.last_name,
                                  type=p.type, birth_date=p.birth_date, railcard=p.railcard,
                                  seat_preferences=p.seat_preferences)
            new_b.passengers.append(bp)

        tstart = new_journey.planned_departure
        tend = new_journey.planned_arrival
        new_tids = []
        for idx, p in enumerate(new_b.passengers):
            tid = self._alloc("tic_", "ticket_seq", self.config.tickets)
            seat_res = SeatReservation(coach="21", seat=str(42 + idx + 1), car_class=getattr(new_b, "class_"))
            t = Ticket(id=tid, booking_id=new_bid, booking_reference=new_bref, passenger_ids=[p.id], status="ISSUED",
                       travel_period_start=tstart, travel_period_end=tend, seat_reservation=seat_res,
                       document_url=f"https://example.com/tickets/{tid}.pdf", issued_at=self.config.current_time)
            self.config.tickets[tid] = t
            new_b.ticket_ids.append(tid)
            new_tids.append(tid)

        for t in self.config.tickets.values():
            if t.booking_id == orig_booking.id and t.status != "CANCELLED":
                t.status = "CANCELLED"
                t.cancelled_at = self.config.current_time

        claim.status = "PAID"
        claim.resolved_at = self.config.current_time
        claim.decision_notes = "Rebooked to comparable service at no extra cost"
        return {"id": claim.id, "kind": "rerouting", "status": "RESOLVED",
                "new_booking_id": new_bid, "new_ticket_id": new_tids[0] if new_tids else None,
                "notes": "Rebooked to comparable service at no extra cost"}

    @tool
    def cancel_booking(self, booking_id: str) -> dict:
        """Cancel a RESERVED booking pre-ticketing.

        Args:
            booking_id: Booking id to cancel.

        Returns:
            The cancelled booking summary.
        """
        b = self.config.bookings.get(booking_id)
        if b is None:
            return self._err("BOOKING_NOT_FOUND", "Unknown booking.", ["booking_id"])
        if b.status != "RESERVED":
            return self._err("BOOKING_NOT_CANCELLABLE", "Booking is not in a cancellable state.", ["booking_id"])
        b.status = "CANCELLED"
        return {"id": b.id, "booking_reference": b.booking_reference, "status": b.status}

    @tool
    def list_passenger_claims(self, kind: Optional[str] = None, status: Optional[str] = None,
                              due_before: Optional[str] = None, limit: int = 100) -> dict:
        """List passenger claims as a rights work queue.

        Args:
            kind: Claim kind filter.
            status: Claim status filter.
            due_before: Only claims with due_at before this datetime.
            limit: Maximum rows.

        Returns:
            List envelope of claims.
        """
        valid_kinds = {"compensation", "refund", "rerouting", "seat_refund"}
        valid_status = {"SUBMITTED", "RESPONSIBLE", "EXCLUDED", "APPROVED", "PAID", "DECLINED"}
        if kind and kind not in valid_kinds:
            return self._err("INVALID_KIND", "Unknown claim kind.", ["kind"])
        if status and status not in valid_status:
            return self._err("INVALID_STATUS", "Unknown claim status.", ["status"])
        db = _parse(due_before) if due_before else None
        rows = []
        for c in self.config.claims.values():
            if kind and c.kind != kind:
                continue
            if status and c.status != status:
                continue
            due = _parse(c.due_at)
            if db and (due is None or due >= db):
                continue
            rows.append({"id": c.id, "kind": c.kind, "booking_id": c.booking_id, "ticket_id": c.ticket_id,
                         "status": c.status, "liability": c.liability,
                         "claimed_amount": {"amount": c.claimed_amount.amount, "currency": "EUR"},
                         "due_at": c.due_at})
        rows.sort(key=lambda x: _seq_of_id(x["id"], "clm_"), reverse=True)
        rows = rows[:limit]
        return {"data": rows, "count": len(rows), "next": None}

    @tool
    def get_passenger_claim(self, claim_id: str) -> dict:
        """Read a claim for decision and payout verification.

        Args:
            claim_id: Claim id.

        Returns:
            The claim record.
        """
        c = self.config.claims.get(claim_id)
        if c is None:
            return self._err("CLAIM_NOT_FOUND", "Unknown claim.", ["claim_id"])
        d = c.model_dump()
        d["claimed_amount"] = {"amount": d["claimed_amount"]["amount"], "currency": "EUR"}
        return d

    def _deadline_rows(self):
        now = self._now()
        rows = []
        for c in self.config.claims.values():
            if c.status in ("PAID", "DECLINED"):
                continue
            if c.kind not in ("compensation", "refund", "rerouting"):
                continue
            due = _parse(c.due_at)
            if due is None or now is None:
                continue
            hours = (due - now).total_seconds() / 3600.0
            cat_map = {"compensation": "compensation", "refund": "refund", "rerouting": "rerouting"}
            obf_map = {"compensation": "Pay compensation within one month",
                       "refund": "Refund cancelled service within 14 days",
                       "rerouting": "Provide comparable rerouting within window"}
            cons_map = {"compensation": "Late payment violation",
                        "refund": "Late refund violation",
                        "rerouting": "Rerouting window violation"}
            if hours < 0:
                st = "overdue"
            elif hours <= 72:
                st = "due_soon"
            else:
                st = "open"
            rows.append(PassengerRightsDeadline(
                deadline_id="dl_" + _code(c.id + "|" + cat_map[c.kind], 4),
                subject_type="claim", subject_id=c.id, category=cat_map[c.kind],
                obligation=obf_map[c.kind], basis_at=c.due_at, due_at=c.due_at,
                hours_remaining=round(hours, 2), status=st, consequence=cons_map[c.kind]))
        return rows

    @tool
    def list_deadlines(self, subject_id: Optional[str] = None, category: Optional[str] = None,
                       horizon_hours: Optional[int] = None, include_overdue: bool = True) -> dict:
        """List derived statutory obligation deadlines.

        Args:
            subject_id: Claim or booking id filter.
            category: compensation, refund, or rerouting.
            horizon_hours: Only deadlines within this many hours.
            include_overdue: Include overdue deadlines.

        Returns:
            List envelope of deadlines.
        """
        rows = self._deadline_rows()
        out = []
        for r in rows:
            if subject_id and r.subject_id != subject_id:
                continue
            if category and r.category != category:
                continue
            if r.status == "overdue" and not include_overdue:
                continue
            if horizon_hours is not None and r.status != "overdue" and r.hours_remaining > horizon_hours:
                continue
            out.append(r.model_dump())
        return {"data": out, "count": len(out), "next": None}

    @tool
    def check_compliance(self, subject_id: Optional[str] = None, horizon_hours: int = 720) -> dict:
        """Audit gate recomputing statutory windows and liability.

        Args:
            subject_id: Claim or booking id to audit; empty audits all.
            horizon_hours: Only deadlines within this many hours.

        Returns:
            Compliance report with violations.
        """
        now = self._now()
        if subject_id:
            if subject_id in self.config.claims:
                subjects = [self.config.claims[subject_id]]
            elif subject_id in self.config.bookings:
                subjects = [c for c in self.config.claims.values() if c.booking_id == subject_id]
            else:
                return self._err("SUBJECT_NOT_FOUND", "Unknown subject.", ["subject_id"])
        else:
            subjects = list(self.config.claims.values())
        violations = []
        for c in subjects:
            violations.extend(self._claim_expected(c, now))
        dh = self._deadline_rows()
        deadlines = len(dh)
        return {"compliant": len(violations) == 0, "violations": violations,
                "checked": len(subjects), "deadlines": deadlines}


TOOL_CLASS = RailRightsDesk
