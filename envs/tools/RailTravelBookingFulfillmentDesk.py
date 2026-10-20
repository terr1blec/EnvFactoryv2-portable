from pydantic import BaseModel, Field, field_validator
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

CURRENCY = "EUR"


class DeskPolicyWindows(BaseModel):
    """Policy windows driving every derived deadline."""
    offer_validity_minutes: int = Field(default=30, ge=0, description="Offer validity window in minutes")
    pending_payment_minutes: int = Field(default=300, ge=0, description="Time allowed to pay a PENDING order")
    return_refund_days_if_unused: int = Field(default=30, ge=0, description="Refund window for unused return legs (days)")
    station_collect_advance_minutes: int = Field(default=60, ge=0, description="How long before departure tickets must be collected")
    ancillary_cutoff_minutes: int = Field(default=120, ge=0, description="Cutoff before departure for ancillaries")
    decision_window_minutes: int = Field(default=2880, ge=0, description="Carrier decision window for refunds")


class DeskProfile(BaseModel):
    """Singleton identity/clock/policy configuration."""
    desk_id: str = Field(default="DESK-RAIL-001", description="Unique desk identifier")
    operator_name: str = Field(default="DeskRail", description="Operator display name")
    billing_currency: str = Field(default="EUR", description="ISO currency for billing")
    agency_id: str = Field(default="TST-AG-0001", description="Agency identifier")
    point_of_sale: str = Field(default="FR", description="Point-of-sale country code")
    simulated_today: str = Field(default="2026-03-19T00:00:00Z", description="The environment's single clock ISO datetime")
    distance_unit: str = Field(default="KM", description="KM, MI, or MILES")
    card_fee_pct: float = Field(default=1.0, ge=0, description="Percentage applied to card payments")
    policy_windows: DeskPolicyWindows = Field(default_factory=DeskPolicyWindows, description="Policy windows")
    holiday_calendar: List[str] = Field(default_factory=list, description="Carrier holidays (dates)")
    carrier_down_schedule: List[Dict[str, str]] = Field(
        default_factory=list, description="Scheduled carrier outages (start/end datetimes)")


class Station(BaseModel):
    """Read-only rail station reference."""
    code: str = Field(..., description="Station code")
    name: str = Field(..., description="Station name")
    cityCode: str = Field(..., description="City code")
    countryCode: str = Field(..., description="ISO country code")
    timeZone: str = Field(..., description="IANA time zone")
    type: str = Field(..., description="RAIL_STATION or METRO_STATION")
    latitude: float = Field(..., description="Latitude")
    longitude: float = Field(..., description="Longitude")
    isSubjectToGrid: bool = Field(default=False, description="Whether subject to grid")
    isInJJ: bool = Field(default=False, description="Whether in the JJ network")
    isBus: bool = Field(default=False, description="Whether a bus station")


class Price(BaseModel):
    """Monetary amount with currency."""
    currency: str = Field(default=CURRENCY, description="Currency code")
    total: float = Field(default=0.0, ge=0, description="Total amount")


class SegmentTrain(BaseModel):
    id: str = Field(..., description="Train/reference id")
    carrierCompanyCode: str = Field(..., description="Carrier code")
    carrierCompanyName: str = Field(..., description="Carrier name")
    number: str = Field(..., description="Train number")
    type: str = Field(..., description="Train type")
    name: str = Field(default="", description="Train name")


class Segment(BaseModel):
    """A rail segment in an itinerary."""
    train: SegmentTrain = Field(default_factory=SegmentTrain, description="Train reference")
    cabin: Dict[str, bool] = Field(default_factory=dict, description="Cabin attributes")
    operatingCompany: Dict[str, str] = Field(default_factory=dict, description="Operating company")
    marketingCompany: Dict[str, str] = Field(default_factory=dict, description="Marketing company")
    terminal: Dict[str, str] = Field(default_factory=dict, description="Terminal departure/arrival")
    stopOvers: List[Dict[str, Any]] = Field(default_factory=list, description="Stopovers")
    duration: str = Field(default="", description="Duration ISO-8601")
    departure: Dict[str, str] = Field(default_factory=dict, description="Departure location/date")
    arrival: Dict[str, str] = Field(default_factory=dict, description="Arrival location/date")
    id: str = Field(default="", description="Segment id")


class Itinerary(BaseModel):
    """An outbound or return leg."""
    departure: Dict[str, str] = Field(default_factory=dict, description="Departure location/date")
    arrival: Dict[str, str] = Field(default_factory=dict, description="Arrival location/date")
    duration: str = Field(default="", description="Duration ISO-8601")
    segments: List[Segment] = Field(default_factory=list, description="Segments")


class Passenger(BaseModel):
    """A traveller on an offer/order."""
    id: str = Field(..., description="Passenger id (category code)")
    category: str = Field(..., description="Passenger category code")
    bookingFee: Dict[str, Any] = Field(default_factory=dict, description="Booking fee")
    freeBaggage: Dict[str, Any] = Field(default_factory=dict, description="Free baggage")
    identityDocuments: List[Dict[str, str]] = Field(default_factory=list, description="Identity documents")
    name: str = Field(default="", description="Passenger display name")


class RailOffer(BaseModel):
    """A priced, expiring, bookable rail quote."""
    id: str = Field(..., description="Offer id")
    type: str = Field(default="rail-offer", description="Always rail-offer")
    offerType: str = Field(default="RAIL_OFFER", description="RAIL_OFFER or RAIL_DEAL")
    exchangeableOnly: bool = Field(default=False, description="Whether exchange-only")
    offerSearchId: str = Field(default="", description="Id of the search that produced this offer")
    itineraries: List[Itinerary] = Field(default_factory=list, description="Itineraries")
    passengers: List[Passenger] = Field(default_factory=list, description="Passengers")
    price: Dict[str, Any] = Field(default_factory=dict, description="Price object")
    payments: List[Dict[str, Any]] = Field(default_factory=list, description="Accepted payment methods")
    cardFees: List[Dict[str, Any]] = Field(default_factory=list, description="Card fees")
    refundable: bool = Field(default=True, description="Whether refundable")
    refundInfo: Dict[str, Any] = Field(default_factory=dict, description="Refund info (ticketRule/refundCharge)")
    exchangeInfo: Dict[str, Any] = Field(default_factory=dict, description="Exchange info")
    bookingParameters: Dict[str, Any] = Field(default_factory=dict, description="Booking parameters")
    travelAgency: Dict[str, str] = Field(default_factory=dict, description="Travel agency")
    reservations: List[Dict[str, Any]] = Field(default_factory=list, description="Reservations")
    tickets: List[Dict[str, Any]] = Field(default_factory=list, description="Ticket previews")
    services: Dict[str, Any] = Field(default_factory=dict, description="Available ancillaries")
    linkedOffers: List[str] = Field(default_factory=list, description="Linked offers")
    expiresAt: str = Field(default="", description="Derived expiry datetime")
    createdAt: str = Field(default="", description="Created datetime")
    booked: bool = Field(default=False, description="Whether consumed by a booking")


class SeatMap(BaseModel):
    """Per-train-per-user-segment seating availability."""
    id: str = Field(..., description="Seat-map id")
    type: str = Field(default="seat-map", description="Always seat-map")
    departure: Dict[str, str] = Field(default_factory=dict, description="Departure location/date")
    arrival: Dict[str, str] = Field(default_factory=dict, description="Arrival location/date")
    carriages: List[Dict[str, Any]] = Field(default_factory=list, description="Carriages with seats")
    userSegmentId: str = Field(default="", description="User segment reference")
    bookingCode: str = Field(default="", description="Booking code")
    serviceTypeCode: str = Field(default="SEAT", description="Service type code")


class AncillaryService(BaseModel):
    """A bookable rail ancillary."""
    id: str = Field(..., description="Ancillary id")
    type: str = Field(..., description="Ancillary type code")
    name: str = Field(default="", description="Display name")
    description: str = Field(default="", description="Description")
    fee: Price = Field(default_factory=Price, description="Fee")
    quantity: int = Field(default=1, ge=0, description="Number of units")
    segmentIds: List[str] = Field(default_factory=list, description="Segment ids")
    passengerIds: List[str] = Field(default_factory=list, description="Passenger ids")
    bookBy: str = Field(default="", description="Derived booking cutoff")
    availability: int = Field(default=0, ge=0, description="Remaining availability")

    @field_validator("type")
    @classmethod
    def _valid_type(cls, v):
        allowed = {"seatReservation", "catering", "lounge", "loyaltyPoint", "insurance", "specialService", "buggy"}
        if v not in allowed:
            raise ValueError(f"Unknown ancillary type {v}")
        return v


class RailTicket(BaseModel):
    """An issued rail ticket."""
    uniqueIdentifier: str = Field(..., description="Unique identifier")
    type: str = Field(..., description="Ticket type")
    deliveryType: str = Field(default="", description="Delivery type")
    scheduleNumber: str = Field(default="", description="Schedule number")
    ticketNumber: str = Field(default="", description="Ticket number")
    printing: bool = Field(default=False, description="Whether printed")
    itineraryNo: str = Field(default="", description="Itinerary number")
    issueInstructions: Dict[str, Any] = Field(default_factory=dict, description="Issue instructions")
    collectBy: Optional[str] = Field(default=None, description="Collection deadline")
    collected: bool = Field(default=False, description="Whether collected")
    segmentRef: str = Field(default="", description="Refunded segment/segment ref")


class Order(BaseModel):
    """The core PNR-less rail booking record."""
    id: str = Field(..., description="Order id")
    type: str = Field(default="rail-order", description="Always rail-order")
    offerId: str = Field(..., description="Source offer id")
    status: str = Field(default="PENDING", description="Order status")
    passengers: List[Passenger] = Field(default_factory=list, description="Passengers")
    bookingParameters: Dict[str, Any] = Field(default_factory=dict, description="Booking parameters")
    tickets: List[RailTicket] = Field(default_factory=list, description="Issued tickets")
    travelAgency: Dict[str, str] = Field(default_factory=dict, description="Travel agency")
    card: Dict[str, Any] = Field(default_factory=dict, description="Masked card")
    totalAmount: Price = Field(default_factory=Price, description="Total amount")
    createdAt: str = Field(default="", description="Created datetime")
    updatedAt: str = Field(default="", description="Last update datetime")
    confirmedAt: Optional[str] = Field(default=None, description="Confirmed datetime")
    cancelledAt: Optional[str] = Field(default=None, description="Cancelled/delated datetime")
    availableAncillaryOffers: List[AncillaryService] = Field(default_factory=list, description="Post-booking ancillaries")
    validatedForPay: bool = Field(default=False, description="Whether payment preconditions validated")
    refunded: bool = Field(default=False, description="Whether fully refunded")

    @field_validator("status")
    @classmethod
    def _valid_status(cls, v):
        if v not in {"PENDING", "CONFIRMED", "CANCELLED", "DELETED"}:
            raise ValueError(f"Unknown order status {v}")
        return v


class RefundTicketDetail(BaseModel):
    """Per-ticket refund detail."""
    ticketNumber: str = Field(..., description="Ticket number")
    status: str = Field(..., description="Refund status")


class Refund(BaseModel):
    """A submitted refund request and its adjudication ledger."""
    id: str = Field(..., description="Refund id")
    type: str = Field(default="refund-response", description="Always refund-response")
    orderId: str = Field(..., description="Source order id")
    refundAmount: Price = Field(default_factory=Price, description="Refund amount")
    refundStatus: str = Field(default="PENDING", description="Refund status")
    refundDate: str = Field(default="", description="Refund processing datetime")
    paymentRefund: Dict[str, Any] = Field(default_factory=dict, description="Payment refund info")
    voucherRefund: Dict[str, Any] = Field(default_factory=dict, description="Voucher refund info")
    validity: Dict[str, Any] = Field(default_factory=dict, description="Validity object")
    refunds: List[RefundTicketDetail] = Field(default_factory=list, description="Per-ticket detail")
    submittedAt: str = Field(default="", description="Submitted datetime")
    decisionDueAt: str = Field(default="", description="Carrier decision deadline")

    @field_validator("refundStatus")
    @classmethod
    def _valid_status(cls, v):
        if v not in {"PENDING", "ACCEPTED", "REFUNDED", "REJECTED", "CANCELLED", "EXPIRED"}:
            raise ValueError(f"Unknown refund status {v}")
        return v


class Deadline(BaseModel):
    """A derived, never-stored obligation row."""
    deadline_id: str = Field(..., description="Unique deadline id")
    kind: str = Field(..., description="Deadline kind")
    subject_type: str = Field(..., description="offer, order, refund, or ticket")
    subject_id: str = Field(..., description="Subject record id")
    obligation: str = Field(default="", description="Human-readable obligation")
    basis_at: str = Field(default="", description="Basis datetime")
    due_at: str = Field(default="", description="Due datetime")
    minutes_remaining: int = Field(default=0, description="Minutes remaining")
    status: str = Field(default="OPEN", description="OPEN, OVERDUE, ACCEPTED, or CLOSED")
    consequence: str = Field(default="", description="Consequence of missing the deadline")


class DeskEvent(BaseModel):
    """Append-only audit ledger entry."""
    event_id: str = Field(..., description="Event id")
    kind: str = Field(..., description="Event kind")
    subject_type: str = Field(default="", description="Subject type")
    subject_id: str = Field(default="", description="Subject id")
    created_at: str = Field(default="", description="Created datetime")
    payload_ref: str = Field(default="", description="Payload reference")


class OfferSearch(BaseModel):
    """A recorded offer-search result container."""
    offerSearchId: str = Field(..., description="Search id")
    offers: List[str] = Field(default_factory=list, description="Offer ids")


class MainModel(BaseModel):
    """Top-level scenario model holding the complete rail desk state."""
    current_time: str = Field(default="2026-03-19T00:00:00Z",
                              description="Current time ISO-8601 string (the runtime clock)")
    profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk profile singleton")
    stations: Dict[str, Station] = Field(default_factory=dict, description="Station reference by code")
    offers: Dict[str, RailOffer] = Field(default_factory=dict, description="Rail offers by id")
    offerSearches: Dict[str, OfferSearch] = Field(default_factory=dict, description="Offer searches by id")
    seatMaps: Dict[str, SeatMap] = Field(default_factory=dict, description="Seat maps by id")
    orders: Dict[str, Order] = Field(default_factory=dict, description="Orders by id")
    refunds: Dict[str, Refund] = Field(default_factory=dict, description="Refunds by id")
    events: Dict[int, DeskEvent] = Field(default_factory=dict, description="Audit events")
    event_seq: int = Field(default=0, description="Event sequence counter")
    order_seq: int = Field(default=0, description="Order id counter")
    offer_seq: int = Field(default=0, description="Offer id counter")
    refund_seq: int = Field(default=0, description="Refund id counter")

    @property
    def simulated_today(self) -> str:
        """Order and refund clocks track current_time unless profile opinion differs (kept consistent)."""
        return self.profile.simulated_today if self.profile.simulated_today else self.current_time


DATABASE_SCHEMA = [
    DeskPolicyWindows, DeskProfile, Station, Price, SegmentTrain, Segment, Itinerary,
    Passenger, RailOffer, SeatMap, AncillaryService, RailTicket, Order,
    RefundTicketDetail, Refund, Deadline, DeskEvent, OfferSearch, MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/profile", "/stations", "/events"],
    "advance": ["/offers", "/orders", "/refunds", "/seatMaps", "/offerSearches",
                "/orders/*/availableAncillaryOffers", "/orders/*/totalAmount",
                "/orders/*/validatedForPay", "/refunds/*/refundStatus",
                "/profile/simulated_today", "/current_time", "/events"],
    "protected": ["/profile/policy_windows", "/stations",
                  "/offers/*/id", "/orders/*/id", "/orders/*/offerId",
                  "/orders/*/createdAt", "/orders/*/confirmedAt", "/orders/*/cancelledAt",
                  "/refunds/*/id", "/refunds/*/orderId", "/refunds/*/submittedAt"],
    "collections": {
        "/orders": {"key": "id", "counter": "/order_seq"},
        "/offers": {"key": "id", "counter": "/offer_seq"},
        "/refunds": {"key": "id", "counter": "/refund_seq"},
        "/events": {"key": "event_id", "counter": "/event_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Pure domain-invariant validation for Seed/Advance authoring (no mutation)."""
    if mode == "advance":
        # Any order that becomes CONFIRMED must carry tickets.
        bo = before.get("orders", {}) or {}
        ao = after.get("orders", {}) or {}
        for oid, ob in ao.items():
            if ob.get("status") == "CONFIRMED" and not ob.get("tickets"):
                raise ValueError(
                    f"Order {oid} is CONFIRMED but has zero issued tickets; a CONFIRMED order requires "
                    "at least one issued ticket (field: /orders/{oid}/tickets).")
        # Only one PENDING refund per order.
        br = before.get("refunds", {}) or {}
        ar = after.get("refunds", {}) or {}
        pending_by_order: Dict[str, int] = {}
        for rid, rb in ar.items():
            if rb.get("refundStatus") == "PENDING":
                pending_by_order[rb.get("orderId")] = pending_by_order.get(rb.get("orderId"), 0) + 1
        for oid, count in pending_by_order.items():
            if count > 1:
                raise ValueError(
                    f"Order {oid} has {count} PENDING refunds; at most one PENDING refund is allowed "
                    "per order (field: /refunds).")
        # Refunds reference existing orders.
        for rid, rb in ar.items():
            oid = rb.get("orderId")
            if oid and oid not in ao:
                raise ValueError(
                    f"Refund {rid} references order {oid} which does not exist "
                    "(field: /refunds/{rid}/orderId).")
    if mode == "seed":
        # Passengers with identityDocuments may only be created for known categories? Keep seed light but
        # ensure stations keys match codes.
        st = after.get("stations", {}) or {}
        for code, stat in st.items():
            if stat.get("code") != code:
                raise ValueError(
                    f"Station dict key {code} does not match its code field {stat.get('code')} "
                    "(field: /stations/{code}).")


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

STATIONS = [
    {"code": "XPG", "name": "Gare du Nord, Paris", "cityCode": "PAR", "countryCode": "FR",
     "timeZone": "Europe/Paris", "type": "RAIL_STATION", "latitude": 48.8809, "longitude": 2.3553,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "XDL", "name": "Gare de Lyon, Paris", "cityCode": "PAR", "countryCode": "FR",
     "timeZone": "Europe/Paris", "type": "RAIL_STATION", "latitude": 48.8444, "longitude": 2.3735,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "ASDG", "name": "Amsterdam Centraal", "cityCode": "AMS", "countryCode": "NL",
     "timeZone": "Europe/Amsterdam", "type": "RAIL_STATION", "latitude": 52.3791, "longitude": 4.9003,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "MYB", "name": "St Pancras International, London", "cityCode": "LON", "countryCode": "GB",
     "timeZone": "Europe/London", "type": "RAIL_STATION", "latitude": 51.5300, "longitude": -0.1253,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "ZYR", "name": "Bruxelles-Midi", "cityCode": "BRU", "countryCode": "BE",
     "timeZone": "Europe/Brussels", "type": "RAIL_STATION", "latitude": 50.8357, "longitude": 4.3365,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "QKL", "name": "Köln Hbf", "cityCode": "CGN", "countryCode": "DE",
     "timeZone": "Europe/Berlin", "type": "RAIL_STATION", "latitude": 50.9430, "longitude": 6.9585,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "KFF", "name": "Frankfurt (M) Hbf", "cityCode": "FRA", "countryCode": "DE",
     "timeZone": "Europe/Berlin", "type": "RAIL_STATION", "latitude": 50.1072, "longitude": 8.6637,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "XZZ", "name": "Stuttgart Hbf", "cityCode": "STR", "countryCode": "DE",
     "timeZone": "Europe/Berlin", "type": "RAIL_STATION", "latitude": 48.7839, "longitude": 9.1824,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "BSL", "name": "Basel SBB", "cityCode": "BSL", "countryCode": "CH",
     "timeZone": "Europe/Zurich", "type": "RAIL_STATION", "latitude": 47.5478, "longitude": 7.5899,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "ZRH", "name": "Zürich HB", "cityCode": "ZRH", "countryCode": "CH",
     "timeZone": "Europe/Zurich", "type": "RAIL_STATION", "latitude": 47.3776, "longitude": 8.5403,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "GVA", "name": "Genève Cornavin", "cityCode": "GVA", "countryCode": "CH",
     "timeZone": "Europe/Zurich", "type": "RAIL_STATION", "latitude": 46.2102, "longitude": 6.1426,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "QYG", "name": "Roma Termini", "cityCode": "ROM", "countryCode": "IT",
     "timeZone": "Europe/Rome", "type": "RAIL_STATION", "latitude": 41.9009, "longitude": 12.5019,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "XMS", "name": "Madrid Chamartín", "cityCode": "MAD", "countryCode": "ES",
     "timeZone": "Europe/Madrid", "type": "RAIL_STATION", "latitude": 40.4722, "longitude": -3.6824,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "XFRA", "name": "Wien Hbf", "cityCode": "VIE", "countryCode": "AT",
     "timeZone": "Europe/Vienna", "type": "RAIL_STATION", "latitude": 48.1850, "longitude": 16.3759,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
    {"code": "QYC", "name": "Lausanne", "cityCode": "LS", "countryCode": "CH",
     "timeZone": "Europe/Zurich", "type": "RAIL_STATION", "latitude": 46.5167, "longitude": 6.6336,
     "isSubjectToGrid": False, "isInJJ": False, "isBus": False},
]

PASSENGER_CATEGORIES = [
    {"code": "ADT", "name": "Adult"},
    {"code": "CHD", "name": "Child"},
    {"code": "YTH", "name": "Youth"},
    {"code": "MIL", "name": "Military"},
    {"code": "SEA", "name": "Senior"},
    {"code": "GAG", "name": "Group"},
]

TICKET_TYPES = [
    {"code": "eTicket", "name": "Electronic"},
    {"code": "HOME_DELIVERY", "name": "posted"},
    {"code": "STATION_COLLECTION", "name": "collect-at-station"},
    {"code": "MAIL_COLLECTION", "name": "mailed"},
]

CABIN_TYPES = [
    {"code": "bed", "name": "Sleeper berth"},
    {"code": "compartment", "name": "Compartment"},
    {"code": "restaurant", "name": "Restaurant car"},
]

PURCHASE_CONDITIONS = [
    {"code": "ABE", "name": "Advance booking exemption"},
    {"code": "TCC", "name": "Travel class conditions (reservation held)"},
]

ANCILLARY_CODES = [
    {"code": "seatReservation", "name": "Seat reservation"},
    {"code": "catering", "name": "Catering"},
    {"code": "lounge", "name": "Lounge access"},
    {"code": "loyaltyPoint", "name": "Loyalty points"},
    {"code": "insurance", "name": "Travel insurance"},
    {"code": "specialService", "name": "Special service"},
]

ORDER_STATUSES = [
    {"code": "PENDING", "name": "Pending payment"},
    {"code": "CONFIRMED", "name": "Confirmed"},
    {"code": "CANCELLED", "name": "Cancelled"},
    {"code": "DELETED", "name": "Deleted"},
]

REFUND_STATUSES = [
    {"code": "PENDING", "name": "Pending"},
    {"code": "ACCEPTED", "name": "Accepted"},
    {"code": "REFUNDED", "name": "Refunded"},
    {"code": "REJECTED", "name": "Rejected"},
    {"code": "CANCELLED", "name": "Cancelled"},
    {"code": "EXPIRED", "name": "Expired"},
]

CARRIER_CODES = [
    {"code": "9B", "name": "SBB-ISO 247", "detail": "Swiss Railways"},
    {"code": "8B", "name": "Thalys"},
    {"code": "RES", "name": "TGV INOUI (SNCF)"},
    {"code": "2C", "name": "SNCF"},
    {"code": "ASH", "name": "Amtrak"},
    {"code": "9V", "name": "DB"},
    {"code": "X", "name": "Vy"},
    {"code": "0", "name": "Nederlandse Spoorwegen"},
]

ERROR_CODES = [
    {"code": "32171", "name": "Invalid input data"},
    {"code": "38197", "name": "Resource not found"},
    {"code": "1092", "name": "Invalid combination"},
    {"code": "1093", "name": "Contradiction"},
    {"code": "39151", "name": "Eligibility (non-refundable)"},
    {"code": "39152", "name": "Expired offer"},
    {"code": "39153", "name": "Past departure cutoff"},
    {"code": "39100", "name": "Recurring parameter"},
]

REFERENCE_TABLES = {
    "stations": STATIONS,
    "passenger_categories": PASSENGER_CATEGORIES,
    "ticket_types": TICKET_TYPES,
    "cabin_types": CABIN_TYPES,
    "offer_purchaseConditions": PURCHASE_CONDITIONS,
    "ancillary_service_codes": ANCILLARY_CODES,
    "order_statuses": ORDER_STATUSES,
    "refund_statuses": REFUND_STATUSES,
    "carrier_company_codes": CARRIER_CODES,
    "error_codes": ERROR_CODES,
}

# Quiet-zone seat charge constant
_SEAT_CHARGE = 5.0


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class RailTravelBookingFulfillmentDesk:
    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        if not config:
            config = {}
        self.config = MainModel(**config)
        if not self.config.stations:
            self.config.stations = {s["code"]: Station(**s) for s in STATIONS}

    # ---------- helpers ----------

    def _now(self) -> datetime:
        return _parse_dt(self.config.profile.simulated_today or self.config.current_time)

    def _log(self, kind: str, subject_type: str = "", subject_id: str = "",
             payload_ref: str = "") -> None:
        self.config.event_seq += 1
        self.config.events[self.config.event_seq] = DeskEvent(
            event_id=f"EV{self.config.event_seq}",
            kind=kind, subject_type=subject_type, subject_id=subject_id,
            created_at=self.config.profile.simulated_today or self.config.current_time,
            payload_ref=payload_ref,
        )

    def _next_offer_id(self) -> str:
        used = set(self.config.offers.keys())
        while True:
            self.config.offer_seq += 1
            cand = f"OF{self.config.offer_seq}"
            if cand not in used:
                return cand

    def _next_order_id(self) -> str:
        used = set(self.config.orders.keys())
        while True:
            self.config.order_seq += 1
            cand = f"ORD{self.config.order_seq}"
            if cand not in used:
                return cand

    def _next_refund_id(self) -> str:
        used = set(self.config.refunds.keys())
        while True:
            self.config.refund_seq += 1
            cand = f"RF{self.config.refund_seq}"
            if cand not in used:
                return cand

    def _parse_seg_date(self, seg: Segment) -> datetime:
        return _parse_dt(seg.departure.get("date", ""))

    def _first_departure(self, offer: RailOffer) -> Optional[datetime]:
        """Return the first departure across all itineraries' segments."""
        first = None
        for it in offer.itineraries:
            for seg in it.segments:
                dt = self._parse_seg_date(seg)
                if dt and (first is None or dt < first):
                    first = dt
        return first

    def _is_offer_expired(self, offer: RailOffer) -> bool:
        expires = offer.expiresAt
        if not expires:
            return False
        return self._now() >= _parse_dt(expires)

    def _is_carrier_down(self, journey_start: datetime) -> bool:
        for outage in self.config.profile.carrier_down_schedule:
            start = _parse_dt(outage.get("start", "")) if outage.get("start") else None
            end = _parse_dt(outage.get("end", "")) if outage.get("end") else None
            if start and end and start <= journey_start <= end:
                return True
        return False

    def _is_holiday(self, journey_start: datetime) -> bool:
        day = journey_start.date().isoformat()
        for h in self.config.profile.holiday_calendar:
            if h[:10] == day:
                return True
        return False

    def _ancillary_from_offer(self, offer: RailOffer, key: str) -> Optional[AncillaryService]:
        sv = offer.services.get(key)
        if not sv or not sv.get("available"):
            return None
        first = self._first_departure(offer)
        bookBy = ""
        if first:
            bookBy = (
                first - timedelta(minutes=self.config.profile.policy_windows.ancillary_cutoff_minutes)
            ).isoformat()
        cat_id = offer.passengers[0].id if offer.passengers else "ADT"
        seg_id = ""
        for it in offer.itineraries:
            if it.segments:
                seg_id = it.segments[0].id
                break
        fee = sv.get("fee", {}) or {}
        return AncillaryService(
            id=f"ANC_{key.upper()}_{self.config.offer_seq}",
            type=key,
            name=key,
            description=f"{key} ancillary",
            fee=Price(currency=fee.get("currency", CURRENCY), total=fee.get("total", 0.0)),
            quantity=1,
            segmentIds=[seg_id] if seg_id else [],
            passengerIds=[cat_id],
            bookBy=bookBy,
            availability=10,
        )

    def _first_segment_ref(self, offer: RailOffer) -> str:
        for it in offer.itineraries:
            for seg in it.segments:
                return seg.id
        return ""

    def _mask_card(self, payment: dict) -> dict:
        number = str(payment.get("number", ""))
        digits = "".join(ch for ch in number if ch.isdigit())
        masked = digits[-4:].rjust(16, "0")
        formatted = " ".join(masked[i:i + 4] for i in range(0, 16, 4))
        return {"number": formatted, "paymentAccount": "credit"}

    def _deadline(self, kind: str, subject_type: str, subject_id: str, obligation: str,
                  basis_at: str, due_at: str, consequence: str, dl_seq: int) -> Deadline:
        now = self._now()
        due = _parse_dt(due_at) if due_at else None
        if due is None:
            return Deadline(
                deadline_id=f"DL{dl_seq}", kind=kind, subject_type=subject_type,
                subject_id=subject_id, obligation=obligation, basis_at=basis_at,
                due_at=due_at, minutes_remaining=0, status="ACCEPTED",
                consequence=consequence)
        minutes_remaining = int((due - now).total_seconds() // 60)
        status = "OPEN" if due > now else "OVERDUE"
        return Deadline(
            deadline_id=f"DL{dl_seq}", kind=kind, subject_type=subject_type,
            subject_id=subject_id, obligation=obligation, basis_at=basis_at,
            due_at=due_at, minutes_remaining=minutes_remaining, status=status,
            consequence=consequence)

    def _deadlines_for_offer(self, offer: RailOffer, dl_seq: int) -> List[Deadline]:
        out = []
        if not offer.booked and not self._is_offer_expired(offer):
            out.append(self._deadline(
                "OFFER_EXPIRY", "offer", offer.id,
                "Book the offer before it expires",
                offer.createdAt, offer.expiresAt,
                "Offer expires and cannot be booked", dl_seq))
        elif self._is_offer_expired(offer):
            out.append(self._deadline(
                "OFFER_EXPIRY", "offer", offer.id,
                "Offer has expired",
                offer.createdAt, offer.expiresAt,
                "Offer expired; run a new offer search", dl_seq))
        return out

    def _offer_next_deadline(self, offer: RailOffer) -> Optional[Deadline]:
        dls = self._deadlines_for_offer(offer, 1)
        if not dls:
            return None
        dls.sort(key=lambda d: _parse_dt(d.due_at) if d.due_at else datetime.max)
        d = dls[0]
        return Deadline(
            deadline_id=d.deadline_id, kind=d.kind, subject_type=d.subject_type,
            subject_id=d.subject_id, obligation=d.obligation, basis_at=d.basis_at,
            due_at=d.due_at, minutes_remaining=d.minutes_remaining, status=d.status,
            consequence=d.consequence)

    def _order_next_deadline(self, order: Order, include_ticket_collect: bool = True) -> Optional[Deadline]:
        candidates = []
        if order.status == "PENDING":
            due = _parse_dt(_add_minutes(order.createdAt,
                                         self.config.profile.policy_windows.pending_payment_minutes)).isoformat()
            d = self._deadline("PENDING_PAYMENT", "order", order.id,
                               "Pay pending order before the carrier releases seats",
                               order.createdAt, due,
                               "Carrier releases reserved seats", 1)
            candidates.append(d)
        if include_ticket_collect and order.status == "CONFIRMED":
            for tkt in order.tickets:
                if tkt.collectBy and not tkt.collected:
                    d = self._deadline("TICKET_COLLECT", "ticket", tkt.uniqueIdentifier,
                                       f"Collect ticket {tkt.ticketNumber} before departure",
                                       order.createdAt, tkt.collectBy,
                                       "Ticket uncollected before departure — OVERDUE", 1)
                    candidates.append(d)
            # Ancillary cutoff deadline on the earliest bookBy among available ancillaries
            for anc in order.availableAncillaryOffers:
                if anc.bookBy:
                    d = self._deadline("ANCILLARY_CUTOFF", "order", order.id,
                                       f"Book {anc.name} before departure cutoff",
                                       order.confirmedAt or order.createdAt, anc.bookBy,
                                       "Ancillary no longer bookable", 1)
                    candidates.append(d)
        if not candidates:
            return None
        candidates.sort(key=lambda d: _parse_dt(d.due_at) if d.due_at else datetime.max)
        return candidates[0]

    def _all_deadlines(self) -> List[Deadline]:
        out = []
        seq = 0
        for offer in sorted(self.config.offers.values(), key=lambda o: o.id):
            seq += 1
            out.extend(self._deadlines_for_offer(offer, seq))
        for order in sorted(self.config.orders.values(), key=lambda o: o.id):
            if order.status == "PENDING":
                seq += 1
                due = _parse_dt(_add_minutes(
                    order.createdAt, self.config.profile.policy_windows.pending_payment_minutes)).isoformat()
                out.append(self._deadline(
                    "PENDING_PAYMENT", "order", order.id,
                    "Pay pending order before the carrier releases seats",
                    order.createdAt, due, "Carrier releases reserved seats", seq))
            for tkt in order.tickets:
                if tkt.collectBy and not tkt.collected:
                    seq += 1
                    out.append(self._deadline(
                        "TICKET_COLLECT", "ticket", tkt.uniqueIdentifier,
                        f"Collect ticket {tkt.ticketNumber} before departure",
                        order.createdAt, tkt.collectBy,
                        "Ticket uncollected before departure - OVERDUE", seq))
            for anc in order.availableAncillaryOffers:
                if anc.bookBy:
                    seq += 1
                    out.append(self._deadline(
                        "ANCILLARY_CUTOFF", "order", order.id,
                        f"Book {anc.name} before departure cutoff",
                        order.confirmedAt or order.createdAt, anc.bookBy,
                        "Ancillary no longer bookable", seq))
        for refund in sorted(self.config.refunds.values(), key=lambda r: r.id):
            if refund.refundStatus in {"PENDING"}:
                seq += 1
                now = self._now()
                due = _parse_dt(refund.decisionDueAt)
                status = "OVERDUE" if now > due else "OPEN"
                out.append(Deadline(
                    deadline_id=f"DL{seq}", kind="REFUND_DECISION", subject_type="refund",
                    subject_id=refund.id,
                    obligation="Carrier must adjudicate the refund",
                    basis_at=refund.submittedAt, due_at=refund.decisionDueAt,
                    minutes_remaining=max(int((due - now).total_seconds() // 60), 0),
                    status=status,
                    consequence="Refund EXPIRED if unanswered by due",
                ))
        return out

    # ---------- 1. get_desk_profile ----------

    @tool
    def get_desk_profile(self) -> dict:
        """Read the desk's identity, currency, policy windows, holiday/downtime calendar and simulated time.

        Returns:
            Dictionary with the singleton DeskProfile under the "data" key.
        """
        p = self.config.profile
        return {
            "data": {
                "desk_id": p.desk_id,
                "operator_name": p.operator_name,
                "billing_currency": p.billing_currency,
                "agency_id": p.agency_id,
                "point_of_sale": p.point_of_sale,
                "simulated_today": p.simulated_today or self.config.current_time,
                "distance_unit": p.distance_unit,
                "card_fee_pct": p.card_fee_pct,
                "policy_windows": p.policy_windows.model_dump(),
                "holiday_calendar": p.holiday_calendar,
                "carrier_down_schedule": p.carrier_down_schedule,
            }
        }

    # ---------- 2. get_reference_data ----------

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None,
                           limit: int = 50) -> dict:
        """Discover closed vocabularies used by the desk.

        Args:
            table: One of the reference table names (or None for all).
            query: Optional substring filter on name/code.
            limit: Maximum rows to return.

        Returns:
            Dictionary with the "data" array and "meta" count.
        """
        if table is None:
            rows = []
            for tname, trows in sorted(REFERENCE_TABLES.items()):
                for r in trows:
                    rr = dict(r)
                    rr["table"] = tname
                    rows.append(rr)
        else:
            if table not in REFERENCE_TABLES:
                return _error(404, 38197, "Resource not found",
                              f"No reference table '{table}'.")
            rows = [dict(r) for r in REFERENCE_TABLES[table]]

        if query:
            q = query.lower()
            filtered = []
            for r in rows:
                hay = " ".join(str(v) for v in r.values()).lower()
                if q in hay:
                    filtered.append(r)
            rows = filtered

        rows = rows[:max(limit, 0)]
        return {"data": rows, "meta": {"count": len(rows)}}

    # ---------- 3. search_stations ----------

    @tool
    def search_stations(self, query: Optional[str] = None, countryCode: Optional[str] = None,
                        limit: int = 15) -> dict:
        """Search the rail station reference.

        Args:
            query: Substring to match against code/name/city.
            countryCode: ISO country filter.
            limit: Maximum results.

        Returns:
            Dictionary with matching stations under "data".
        """
        rows = list(self.config.stations.values())
        if query:
            q = query.lower()
            rows = [s for s in rows
                    if q in s.code.lower() or q in s.name.lower() or q in s.cityCode.lower()]
        if countryCode:
            cc = countryCode.upper()
            rows = [s for s in rows if s.countryCode == cc]
        rows = rows[:max(limit, 0)]
        return {"data": [s.model_dump() for s in rows], "meta": {"count": len(rows)}}

    # ---------- 4. create_offer_search ----------

    @tool
    def create_offer_search(self, from_: str, to: str, departDate: str,
                            returnDate: Optional[str] = None,
                            departBy: Optional[str] = None, arriveBy: Optional[str] = None,
                            passengers: Optional[list] = None,
                            segmentRestrictions: Optional[list] = None,
                            onTimePerformance: bool = False,
                            ticketingPackage: Optional[str] = None,
                            purchaseConditions: Optional[list] = None,
                        deliveryType: Optional[str] = None) -> dict:
        """Run a rail offer search and obtain priced, expiring rail offers.

        Args:
            from_: Origin station code.
            to: Destination station code.
            departDate: Outbound departure ISO datetime.
            returnDate: Optional return ISO datetime.
            departBy: Latest outbound departure time.
            arriveBy: Latest arrival time.
            passengers: Passenger category codes (e.g. ["ADT"]).
            segmentRestrictions: Segment restrictions.
            onTimePerformance: Whether to weigh on-time performance.
            ticketingPackage: Ticketing package code.
            purchaseConditions: Purchase condition codes.
            deliveryType: Delivery type (eTicket, STATION_COLLECTION, MAIL_COLLECTION, HOME_DELIVERY).

        Returns:
            Dictionary with offerSearchId and offers under "data".
        """
        frm = (from_ or "").strip().upper()
        to_ = (to or "").strip().upper()
        if frm not in self.config.stations or to_ not in self.config.stations:
            return _error(400, 32171, "Invalid input data", "Unknown station code.")
        if not departDate:
            return _error(400, 32171, "Invalid input data", "departDate is required.")
        try:
            dep_dt = _parse_dt(departDate)
        except Exception:
            return _error(400, 32171, "Invalid input data", "Invalid departDate.")
        now = self._now()
        if dep_dt.replace(tzinfo=None) < now.replace(tzinfo=None):
            return _error(400, 32171, "Invalid input data", "departDate cannot be in the past.")

        if self._is_carrier_down(dep_dt) or self._is_holiday(dep_dt):
            return _error(400, 32171, "Invalid input data",
                          "The journey falls within a scheduled carrier outage or holiday.")

        # Passenger validation (closed vocabulary)
        pax = passengers or ["ADT"]
        for p in pax:
            code = p.get("category") if isinstance(p, dict) else p
            if code not in {"ADT", "CHD", "YTH", "MIL", "SEA", "GAG"}:
                return _error(400, 32171, "Invalid input data", f"Unknown passenger category '{p}'.")

        # purchaseConditions validation
        pc = purchaseConditions or ["TCC"]
        for c in pc:
            if c not in {"ABE", "TCC"}:
                return _error(400, 32171, "Invalid input data",
                              f"Unknown purchase condition '{c}'.")

        # Delivery-type validation (controls PENDING vs CONFIRMED on booking)
        delivery_type = deliveryType or "eTicket"
        if delivery_type not in {"eTicket", "STATION_COLLECTION", "MAIL_COLLECTION", "HOME_DELIVERY"}:
            return _error(400, 32171, "Invalid input data",
                          f"Unknown deliveryType '{deliveryType}'.")

        searched_at = now
        expires_at = searched_at + timedelta(
            minutes=self.config.profile.policy_windows.offer_validity_minutes)

        cat_code = "ADT"
        cat_name = "Adult"
        if pax:
            first = pax[0]
            if isinstance(first, dict):
                cat_code = str(first.get("category", "ADT")).upper()
            else:
                cat_code = str(first).upper()
            cat_name = _category_name(cat_code)

        outbound_arrive = dep_dt + timedelta(hours=3, minutes=10)
        outbound = _build_itinerary(frm, to_, dep_dt, outbound_arrive)
        itinerary_list = [outbound]

        if returnDate:
            try:
                ret_dt = _parse_dt(returnDate)
            except Exception:
                return _error(400, 32171, "Invalid input data", "Invalid returnDate.")
            if ret_dt <= dep_dt:
                return _error(400, 32171, "Invalid input data",
                              "returnDate must be after departDate.")
            ret_back = ret_dt + timedelta(hours=3, minutes=10)
            itinerary_list.append(_build_itinerary(to_, frm, ret_dt, ret_back))

        base = 99.0
        if len(itinerary_list) > 1:
            base *= 1.9
        taxes = round(base * 0.01, 2)
        grand = base + taxes

        oid = self._next_offer_id()
        offer = RailOffer(
            id=oid,
            type="rail-offer",
            offerType="RAIL_OFFER",
            exchangeableOnly=False,
            offerSearchId=f"OS{self.config.offer_seq}",
            itineraries=itinerary_list,
            passengers=[Passenger(id=cat_code, category=cat_code, name=cat_name,
                                  bookingFee={"amount": 0, "currency": CURRENCY},
                                  freeBaggage={})],
            price={"currency": CURRENCY, "total": base, "grandTotal": grand,
                   "billingCurrency": CURRENCY, "base": base, "taxes": taxes},
            payments=[],
            cardFees=[{"paymentMethod": "CARD", "fee": round(grand * 0.01, 2),
                       "currency": CURRENCY, "text": "Booking fee"}],
            refundable=True,
            refundInfo={"ticketRule": "TCC", "refundCharge": 0},
            exchangeInfo={"ticketRule": "", "exchangeCharge": 30},
            bookingParameters={"purchaseConditions": pc, "underAge": False,
                               "nonSmoking": True, "travelInsuranceInd": False},
            travelAgency={"name": self.config.profile.operator_name, "segment": "9500"},
            reservations=[],
            tickets=[{"uniqueIdentifier": f"NB{oid}", "type": delivery_type,
                      "scheduleNumber": "1", "itineraryNo": "1"}],
            services={"seatReservation": {"available": True,
                                          "fee": {"currency": CURRENCY, "total": _SEAT_CHARGE}},
                      "insurance": {"available": True,
                                    "fee": {"currency": CURRENCY, "total": 15.0}},
                      "catering": {"available": False,
                                   "fee": {"currency": CURRENCY, "total": 12.0}}},
            linkedOffers=[],
            expiresAt=expires_at.isoformat(),
            createdAt=searched_at.isoformat(),
            booked=False,
        )
        self.config.offers[oid] = offer
        self.config.offerSearches[offer.offerSearchId] = OfferSearch(
            offerSearchId=offer.offerSearchId, offers=[oid])
        self._log("offer_search_created", "offer", oid, offer.offerSearchId)

        return {"data": [offer.model_dump()],
                "meta": {"count": 1,
                         "links": {"self": "https://test.api.amadeus.com/v3/rail/offer-search"}}}

    # ---------- 5. list_offers ----------

    @tool
    def list_offers(self, offerSearchId: Optional[str] = None, sort: Optional[str] = None,
                    maxItineraries: Optional[int] = None, limit: int = 10,
                    cursor: Optional[str] = None) -> dict:
        """List offers from a search.

        Args:
            offerSearchId: Search id returned by create_offer_search.
            sort: Sort key (price_asc, dep_time).
            maxItineraries: Max itineraries per offer.
            limit: Page size.
            cursor: Pagination cursor.

        Returns:
            Dictionary with offers under "data".
        """
        offers = list(self.config.offers.values())
        if offerSearchId:
            offers = [o for o in offers if o.offerSearchId == offerSearchId]
        if maxItineraries is not None:
            offers = [o for o in offers if len(o.itineraries) <= maxItineraries]
        if sort == "price_asc":
            offers.sort(key=lambda o: o.price.get("total", 0.0))
        elif sort == "dep_time":
            offers.sort(key=lambda o: self._first_departure(o) or datetime.max)
        elif sort:
            return _error(400, 32171, "Invalid input data", f"Unknown sort '{sort}'.")
        else:
            offers.sort(key=lambda o: o.id)

        start = 0
        if cursor:
            try:
                start = int(cursor)
            except ValueError:
                start = 0
        page = offers[start:start + max(limit, 0)]
        out = [{"id": o.id, "type": o.type, "offerType": o.offerType,
                "offerSearchId": o.offerSearchId,
                "price": {k: o.price.get(k) for k in
                          ("currency", "total", "grandTotal", "billingCurrency", "base", "taxes")},
                "itineraries": [it.model_dump() for it in o.itineraries],
                "expiresAt": o.expiresAt, "createdAt": o.createdAt,
                "nextDeadline": self._offer_next_deadline(o).model_dump()
                if self._offer_next_deadline(o) else None}
               for o in page]
        return {"data": out, "meta": {"count": len(out),
                                      "links": {"self": "https://test.api.amadeus.com/v3/rail/offer-search"}}}

    # ---------- 6. get_offer ----------

    @tool
    def get_offer(self, offerId: str) -> dict:
        """Fetch a rail offer by id with its derived expiry and next deadline.

        Args:
            offerId: Offer id from create_offer_search/list_offers.

        Returns:
            Dictionary with the full offer under "data".
        """
        offer = self.config.offers.get(offerId)
        if offer is None:
            return _error(404, 38197, "Resource not found", "No such offer.")
        data = offer.model_dump()
        data["nextDeadline"] = self._offer_next_deadline(offer).model_dump() \
            if self._offer_next_deadline(offer) else None
        return {"data": data, "meta": {"count": 1}}

    # ---------- 7. get_seat_map ----------

    @tool
    def get_seat_map(self, offerId: str, userSegmentIds: Optional[list] = None,
                     departureDate: Optional[str] = None) -> dict:
        """Inspect seat availability and charges for an offer.

        Args:
            offerId: Offer id.
            userSegmentIds: List of user segment ids.
            departureDate: Departure date.

        Returns:
            Dictionary with seat maps under "data".
        """
        offer = self.config.offers.get(offerId)
        if offer is None:
            return _error(404, 38197, "Resource not found", "No such offer.")

        segs = userSegmentIds or []
        target_dates = []
        if departureDate:
            try:
                target_dates.append(_parse_dt(departureDate).date())
            except Exception:
                return _error(400, 32171, "Invalid input data",
                              f"Invalid departureDate '{departureDate}'.")
        else:
            first = self._first_departure(offer)
            if first:
                target_dates.append(first.date())

        idx = 0
        maps = []
        for it in offer.itineraries:
            for seg in it.segments:
                seg_date = self._parse_seg_date(seg).date() if seg.departure.get("date") else None
                if target_dates and seg_date not in target_dates:
                    continue
                if segs and seg.id not in segs:
                    continue
                idx += 1
                bid = seg.departure.get("date", "")
                dedate = seg.arrival.get("date", "")
                maps.append({
                    "id": f"SM{idx}",
                    "type": "seat-map",
                    "departure": {"location": seg.departure.get("location", ""), "date": bid},
                    "arrival": {"location": seg.arrival.get("location", ""), "date": dedate},
                    "carriages": [{
                        "type": "SEAT", "segment": seg.id,
                        "seats": [{
                            "seatNumber": "12A", "type": "SEAT",
                            "charges": {"amount": _SEAT_CHARGE, "currency": CURRENCY},
                            "position": "WINDOW", "bike": False, "table": False,
                            "wheelchair": False, "quietArea": True,
                        }]
                    }],
                    "userSegmentId": f"US{segs.index(seg.id) + 1 if seg.id in segs else idx}",
                    "bookingCode": next(iter(offer.bookingParameters.get("purchaseConditions") or ["TCC"]), "TCC"),
                    "serviceTypeCode": "SEAT",
                })
        if not maps:
            return _error(404, 38197, "Resource not found",
                          "No seat map for the given departure.")
        return {"data": maps, "meta": {"count": len(maps)}}

    # ---------- 8. list_offer_ancillary_services ----------

    @tool
    def list_offer_ancillary_services(self, offerId: str) -> dict:
        """Read the offer's embedded bookable ancillaries.

        Args:
            offerId: Offer id.

        Returns:
            Dictionary with AncillaryService objects under "data".
        """
        offer = self.config.offers.get(offerId)
        if offer is None:
            return _error(404, 38197, "Resource not found", "No such offer.")
        ancillaries = []
        for key in ("seatReservation", "catering", "lounge", "loyaltyPoint",
                    "insurance", "specialService"):
            anc = self._ancillary_from_offer(offer, key)
            if anc:
                ancillaries.append(anc)
        return {"data": [a.model_dump() for a in ancillaries], "meta": {"count": len(ancillaries)}}

    # ---------- 9. create_booking ----------

    @tool
    def create_booking(self, offerId: str, passengers: Optional[list] = None,
                       bookingParameters: Optional[dict] = None,
                       payment: Optional[dict] = None) -> dict:
        """Create a rail order from a valid, unexpired offer.

        Args:
            offerId: Offer id to book.
            passengers: Passengers with id/category and identityDocuments.
            bookingParameters: purchaseConditions, nonSmoking, travelInsuranceInd.
            payment: Card payment (number, expiry, cvc, name).

        Returns:
            Dictionary with the created order under "data".
        """
        offer = self.config.offers.get(offerId)
        if offer is None:
            return _error(404, 38197, "Resource not found", "No such offer.")
        if offer.booked:
            return _error(400, 1093, "Contradiction", "This offer has already been booked.")
        now = self._now()
        if self._is_offer_expired(offer):
            return _error(400, 39152, "Offer expired",
                          f"The rail offer {offerId} has expired. Run a new offer search before booking.")
        first = self._first_departure(offer)
        if self._is_carrier_down(first) or self._is_holiday(first):
            return _error(400, 32171, "Invalid input data",
                          "The journey falls within a scheduled carrier outage or holiday.")

        if not payment or not payment.get("number"):
            return _error(400, 32171, "Invalid input data", "A valid payment card is required.")
        if not _valid_card(payment):
            return _error(400, 32171, "Invalid input data", "Invalid card details.")

        # Build passenger list from request (passengers required with identity docs for booking)
        pax_out = []
        if passengers:
            for p in passengers:
                if isinstance(p, str):
                    pid, pname, identity_docs = p.upper(), "", []
                else:
                    pid, pname, identity_docs = (str(p.get("id", "")).upper(),
                                                 p.get("name", ""),
                                                 p.get("identityDocuments", []))
                if pid not in {"ADT", "CHD", "YTH", "MIL", "SEA", "GAG"}:
                    return _error(400, 32171, "Invalid input data",
                                  f"Unknown passenger category '{p}'.")
                pax_out.append(Passenger(
                    id=pid, category=pid,
                    name=pname or _category_name(pid),
                    bookingFee={"amount": 0, "currency": CURRENCY},
                    freeBaggage={},
                    identityDocuments=identity_docs,
                ))
        else:
            if not offer.passengers:
                return _error(400, 32171, "Invalid input data",
                              "Passenger details are required for booking.")
            for p in offer.passengers:
                pax_out.append(Passenger(
                    id=p.id, category=p.category, name=p.name,
                    bookingFee=p.bookingFee, freeBaggage=p.freeBaggage))

        # Validate bookingParameters purchaseConditions
        bp = dict(bookingParameters or {})
        pc = bp.get("purchaseConditions", offer.bookingParameters.get("purchaseConditions", ["TCC"]))
        for c in pc:
            if c not in {"ABE", "TCC"}:
                return _error(400, 32171, "Invalid input data", f"Unknown purchase condition '{c}'.")
        merged_bp = {
            "purchaseConditions": pc,
            "underAge": bp.get("underAge", offer.bookingParameters.get("underAge", False)),
            "nonSmoking": bp.get("nonSmoking", offer.bookingParameters.get("nonSmoking", True)),
            "travelInsuranceInd": bp.get("travelInsuranceInd",
                                         offer.bookingParameters.get("travelInsuranceInd", False)),
        }

        grand = offer.price.get("grandTotal", 0.0)
        card_fee = round(grand * (self.config.profile.card_fee_pct / 100.0), 2)
        total = round(grand + card_fee, 2)

        masked = self._mask_card(payment)

        # Determine delivery type: eTicket from offer preview unless offer tin has collections.
        delivery_type = "eTicket"
        for t in offer.tickets:
            ttype = t.get("type", "eTicket")
            if ttype in ("STATION_COLLECTION", "MAIL_COLLECTION", "HOME_DELIVERY"):
                delivery_type = ttype
                break

        oid = self._next_order_id()

        ticket_preview = offer.tickets[0] if offer.tickets else {"uniqueIdentifier": f"NB{oid}",
                                                                 "type": "eTicket"}
        ttype = ticket_preview.get("type", "eTicket")

        # Decide immediate confirmation: paid eTicket => CONFIRMED
        confirmed = (ttype == "eTicket")

        order = Order(
            id=oid, type="rail-order", offerId=offerId,
            status="CONFIRMED" if confirmed else "PENDING",
            passengers=pax_out,
            bookingParameters=merged_bp,
            tickets=[],
            travelAgency=offer.travelAgency,
            card=masked,
            totalAmount=Price(currency=CURRENCY, total=total),
            createdAt=now.isoformat(),
            updatedAt=now.isoformat(),
            confirmedAt=now.isoformat() if confirmed else None,
            cancelledAt=None,
            availableAncillaryOffers=[],
            validatedForPay=confirmed,
            refunded=False,
        )

        if confirmed:
            order.tickets = self._issue_tickets(offer, oid, ttype, now)

        # Attach post-booking ancillaries from offer.services that are available
        order.availableAncillaryOffers = [a for a in
            (self._ancillary_from_offer(offer, "seatReservation"),
             self._ancillary_from_offer(offer, "insurance"))
            if a is not None]

        offer.booked = True
        self.config.orders[oid] = order
        self._log("order_created", "order", oid, offerId)
        self._log("booking_confirmed", "order", oid, offerId) if confirmed \
            else self._log("booking_pending", "order", oid, offerId)

        return {"data": order.model_dump()}

    def _issue_tickets(self, offer: RailOffer, order_id: str, ttype: str, now: datetime) -> List[RailTicket]:
        """Issue tickets for an order."""
        tickets = []
        first = self._first_departure(offer)
        for idx, t in enumerate(offer.tickets):
            preview_type = t.get("type", ttype)
            if preview_type != ttype:
                preview_type = ttype
            unique = t.get("uniqueIdentifier", f"NB{order_id}")
            ticket_number = "".join(ch for ch in str(order_id) if ch.isdigit())
            ticket_number = (ticket_number + "0" * 10)[:10]
            col_by = None
            if ttype in ("STATION_COLLECTION", "MAIL_COLLECTION") and first:
                col_by = (first - timedelta(
                    minutes=self.config.profile.policy_windows.station_collect_advance_minutes)
                ).isoformat()
            tickets.append(RailTicket(
                uniqueIdentifier=unique,
                type=ttype,
                deliveryType=ttype,
                scheduleNumber=t.get("scheduleNumber", str(idx + 1)),
                ticketNumber=ticket_number,
                printing=False,
                itineraryNo=t.get("itineraryNo", str(idx + 1)),
                issueInstructions={},
                collectBy=col_by,
                collected=False,
                segmentRef=self._first_segment_ref(offer),
            ))
        return tickets if tickets else [
            RailTicket(
                uniqueIdentifier=f"NB{order_id}", type=ttype, deliveryType=ttype,
                scheduleNumber="1", ticketNumber=("".join(ch for ch in order_id if ch.isdigit()) + "0" * 10)[:10],
                printing=False, itineraryNo="1", issueInstructions={},
                collectBy=col_by if (ttype in ("STATION_COLLECTION", "MAIL_COLLECTION") and first)
                else None, collected=False,
                segmentRef=self._first_segment_ref(offer))
        ]

    # ---------- 10. get_order ----------

    @tool
    def get_order(self, orderId: str) -> dict:
        """Fetch a rail order by id with its derived next deadline.

        Args:
            orderId: Order id from create_booking/list_orders.

        Returns:
            Dictionary with the order under "data".
        """
        order = self.config.orders.get(orderId)
        if order is None:
            return _error(404, 38197, "Resource not found", "No such order.")
        data = order.model_dump()
        nd = self._order_next_deadline(order)
        data["nextDeadline"] = nd.model_dump() if nd else None
        return {"data": data, "meta": {"count": 1}}

    # ---------- 11. list_orders ----------

    @tool
    def list_orders(self, status: Optional[str] = None, from_: Optional[str] = None,
                    to: Optional[str] = None, passengerName: Optional[str] = None,
                    offerSearchId: Optional[str] = None, limit: int = 10,
                    cursor: Optional[str] = None) -> dict:
        """List the desk's rail orders as a work queue.

        Args:
            status: Order status filter (PENDING/CONFIRMED/CANCELLED/DELETED).
            from_: Created-after ISO datetime.
            to: Created-before ISO datetime.
            passengerName: Passenger name filter.
            offerSearchId: Search id filter.
            limit: Page size.
            cursor: Pagination cursor.

        Returns:
            Dictionary with orders under "data".
        """
        if status and status not in {"PENDING", "CONFIRMED", "CANCELLED", "DELETED"}:
            return _error(400, 32171, "Invalid input data", f"Unknown order status '{status}'.")
        orders = list(self.config.orders.values())
        if status:
            orders = [o for o in orders if o.status == status]
        if from_:
            try:
                f = _parse_dt(from_)
            except Exception:
                return _error(400, 32171, "Invalid input data", "Invalid from_ date.")
            orders = [o for o in orders if _parse_dt(o.createdAt) >= f]
        if to:
            try:
                t = _parse_dt(to)
            except Exception:
                return _error(400, 32171, "Invalid input data", "Invalid to date.")
            orders = [o for o in orders if _parse_dt(o.createdAt) <= t]
        if passengerName:
            pn = passengerName.lower()
            orders = [o for o in orders if any(pn in p.name.lower() for p in o.passengers)]
        if offerSearchId:
            relevant = [off.id for off in self.config.offers.values()
                        if off.offerSearchId == offerSearchId]
            orders = [o for o in orders if o.offerId in relevant]

        orders.sort(key=lambda o: o.createdAt)
        start = 0
        if cursor:
            try:
                start = int(cursor)
            except ValueError:
                start = 0
        page = orders[start:start + max(limit, 0)]
        out = []
        for o in page:
            d = o.model_dump()
            nd = self._order_next_deadline(o)
            d["nextDeadline"] = nd.model_dump() if nd else None
            out.append(d)
        return {"data": out, "meta": {"count": len(out),
                                      "links": {"self": "https://test.api.amadeus.com/v3/rail/orders"}}}

    # ---------- 12. pay_order ----------

    @tool
    def pay_order(self, orderId: str, payment: Optional[dict] = None) -> dict:
        """Capture payment and move a PENDING order to CONFIRMED.

        Args:
            orderId: PENDING order id.
            payment: Card payment (number, expiry, cvc, name).

        Returns:
            Dictionary with the updated order.
        """
        order = self.config.orders.get(orderId)
        if order is None:
            return _error(404, 38197, "Resource not found", "No such order.")
        if order.status != "PENDING":
            return _error(400, 1093, "Contradiction", "Order is not PENDING.")
        now = self._now()
        due = _parse_dt(_add_minutes(order.createdAt,
                                     self.config.profile.policy_windows.pending_payment_minutes))
        if now > due:
            return _error(400, 39152, "Offer expired",
                          "The PENDING_PAYMENT deadline has passed; the carrier released the seats.")
        if not payment or not payment.get("number"):
            return _error(400, 32171, "Invalid input data", "A valid payment card is required.")
        if not _valid_card(payment):
            return _error(400, 32171, "Invalid input data", "Invalid card details.")

        offer = self.config.offers.get(order.offerId)
        if offer is None:
            return _error(404, 38197, "Resource not found", "No such offer.")
        # Preserve the offer's delivery type so STATION_COLLECTION/MAIL_COLLECTION
        # tickets are issued with a collectBy deadline, not silently defaulted to eTicket.
        ttype = "eTicket"
        if offer.tickets:
            ttype = offer.tickets[0].get("type") or "eTicket"
        if not order.tickets:
            order.tickets = self._issue_tickets(offer, order.id, ttype, now)
        elif order.tickets and order.tickets[0].type != ttype:
            # Re-issue with the source offer's delivery type if it diverged.
            order.tickets = self._issue_tickets(offer, order.id, ttype, now)

        order.status = "CONFIRMED"
        order.validatedForPay = True
        order.confirmedAt = now.isoformat()
        order.card = self._mask_card(payment)
        order.updatedAt = now.isoformat()
        self.config.orders[orderId] = order
        self._log("order_confirmed", "order", orderId, order.offerId)
        return {"data": order.model_dump()}

    # ---------- 13. get_order_tickets ----------

    @tool
    def get_order_tickets(self, orderId: str) -> dict:
        """Read the issued tickets of an order.

        Args:
            orderId: Order id.

        Returns:
            Dictionary with tickets under "data".
        """
        order = self.config.orders.get(orderId)
        if order is None:
            return _error(404, 38197, "Resource not found", "No such order.")
        out = []
        for t in order.tickets:
            d = t.model_dump()
            out.append(d)
        return {"data": out, "meta": {"count": len(out)}}

    # ---------- 14. update_order ----------

    @tool
    def update_order(self, orderId: str, passenger: Optional[list] = None,
                     bookingParameters: Optional[dict] = None) -> dict:
        """Amend a not-yet-paid PENDING order's passengers or booking parameters.

        Args:
            orderId: PENDING order id.
            passenger: Passenger updates (id and identityDocuments).
            bookingParameters: Updated bookingParameters.

        Returns:
            Dictionary with the updated order.
        """
        order = self.config.orders.get(orderId)
        if order is None:
            return _error(404, 38197, "Resource not found", "No such order.")
        if order.status != "PENDING":
            return _error(400, 1093, "Contradiction", "Only PENDING orders can be updated.")
        if passenger:
            by_id = {p.id: p for p in order.passengers}
            for upd in passenger:
                if not isinstance(upd, dict):
                    return _error(400, 32171, "Invalid input data",
                                  "Each passenger update must be an object with 'id'.")
                pid = str(upd.get("id", "")).upper()
                if pid not in by_id:
                    return _error(400, 32171, "Invalid input data",
                                  f"No passenger '{pid}' on this order.")
                target = by_id[pid]
                if upd.get("identityDocuments") is not None:
                    target.identityDocuments = upd["identityDocuments"]
                if upd.get("name"):
                    target.name = upd["name"]
        if bookingParameters:
            pc = bookingParameters.get("purchaseConditions",
                                       order.bookingParameters.get("purchaseConditions", ["TCC"]))
            for c in pc:
                if c not in {"ABE", "TCC"}:
                    return _error(400, 32171, "Invalid input data",
                                  f"Unknown purchase condition '{c}'.")
            order.bookingParameters = {
                "purchaseConditions": pc,
                "underAge": bookingParameters.get("underAge",
                                                  order.bookingParameters.get("underAge", False)),
                "nonSmoking": bookingParameters.get("nonSmoking",
                                                    order.bookingParameters.get("nonSmoking", True)),
                "travelInsuranceInd": bookingParameters.get(
                    "travelInsuranceInd", order.bookingParameters.get("travelInsuranceInd", False)),
            }
        order.updatedAt = self._now().isoformat()
        self.config.orders[orderId] = order
        self._log("order_updated", "order", orderId, order.offerId)
        return {"data": order.model_dump()}

    # ---------- 15. cancel_order ----------

    @tool
    def cancel_order(self, orderId: str, reason: Optional[str] = None) -> dict:
        """Delete a PENDING (unpaid) order, releasing reserved seats.

        Args:
            orderId: PENDING order id.
            reason: Cancellation reason.

        Returns:
            Dictionary with the cancelled order.
        """
        order = self.config.orders.get(orderId)
        if order is None:
            return _error(404, 38197, "Resource not found", "No such order.")
        if order.status != "PENDING":
            return _error(400, 1093, "Contradiction",
                          "Only PENDING orders can be cancelled; use create_refund for a CONFIRMED order.")
        order.status = "DELETED"
        order.cancelledAt = self._now().isoformat()
        order.tickets = []
        order.updatedAt = self._now().isoformat()
        self.config.orders[orderId] = order
        self._log("order_cancelled", "order", orderId, reason or "")
        return {"data": order.model_dump()}

    # ---------- 16. book_ancillary ----------

    @tool
    def book_ancillary(self, orderId: str, ancillaryId: str, quantity: int = 1,
                       passengerIds: Optional[list] = None,
                       seatMapData: Optional[dict] = None) -> dict:
        """Sell a post-booking ancillary on a CONFIRMED order.

        Args:
            orderId: CONFIRMED order id.
            ancillaryId: Ancillary id from the order's availableAncillaryOffers.
            quantity: Number of units.
            passengerIds: Passenger ids to sell for.
            seatMapData: For seatReservation: seatNumber, carriage, bookingCode, serviceTypeCode.

        Returns:
            Dictionary with the updated order.
        """
        order = self.config.orders.get(orderId)
        if order is None:
            return _error(404, 38197, "Resource not found", "No such order.")
        if order.status != "CONFIRMED":
            return _error(400, 1093, "Contradiction", "Ancillaries require a CONFIRMED order.")
        anc = next((a for a in order.availableAncillaryOffers if a.id == ancillaryId), None)
        if anc is None:
            return _error(404, 38197, "Resource not found", "No such ancillary on this order.")
        now = self._now()
        if anc.bookBy and now > _parse_dt(anc.bookBy):
            return _error(400, 39153, "Past departure cutoff",
                          "This ancillary can no longer be booked for this departure.")
        if quantity <= 0:
            return _error(400, 32171, "Invalid input data", "quantity must be positive.")
        if anc.availability < quantity:
            return _error(400, 1092, "Invalid combination",
                          f"Only {anc.availability} units available for this ancillary.")

        anc.availability -= quantity
        order.totalAmount.total = round(order.totalAmount.total + anc.fee.total * quantity, 2)
        if anc.type == "seatReservation":
            # Record the reserved seat in the ancillary detail
            anc.description = f"Reserved seat {seatMapData.get('seatNumber', '12A')}" \
                if seatMapData else anc.description
        order.updatedAt = now.isoformat()
        self.config.orders[orderId] = order
        self._log("ancillary_booked", "order", orderId, ancillaryId)
        return {"data": order.model_dump()}

    # ---------- 17. create_refund ----------

    @tool
    def create_refund(self, orderId: str, confirmationContact: Optional[dict] = None,
                      reason: Optional[str] = None, passenger: Optional[list] = None,
                      residentCountry: Optional[str] = None, taxes: Optional[list] = None,
                      refunds: Optional[list] = None) -> dict:
        """Submit a refund of a refundable CONFIRMED order.

        Args:
            orderId: CONFIRMED order id.
            confirmationContact: Contact for refund confirmation.
            reason: Refund reason.
            passenger: Passenger ids being refunded.
            residentCountry: Resident country.
            taxes: Taxes to refund.
            refunds: Segment refs (tickets/segments) being refunded.

        Returns:
            Dictionary with the created Refund under "data".
        """
        order = self.config.orders.get(orderId)
        if order is None:
            return _error(404, 38197, "Resource not found", "No such order.")
        if order.status != "CONFIRMED":
            return _error(400, 1093, "Contradiction",
                          "Only CONFIRMED orders can be refunded.")
        if not order.tickets:
            return _error(400, 39151, "Eligibility",
                          "No issued tickets on this order to refund.")
        existing_pending = [r for r in self.config.refunds.values()
                            if r.orderId == orderId and r.refundStatus == "PENDING"]
        if existing_pending:
            return _error(400, 1093, "Contradiction",
                          "A PENDING refund already exists for this order.")

        offer = self.config.offers.get(order.offerId)
        if offer is None:
            return _error(404, 38197, "Resource not found", "No such offer.")
        if not offer.refundable:
            return _error(400, 39151, "Eligibility", "This ticket is non-refundable.")
        ticket_rule = offer.refundInfo.get("ticketRule", "")
        if ticket_rule not in {"TCC", "SABRE"}:
            return _error(400, 39151, "Eligibility",
                          f"Ticket rule '{ticket_rule}' is not refundable.")

        now = self._now()

        # Determine which segments/tickets are being refunded
        seg_refs = refunds or []
        segment_ids = set()
        for ref in seg_refs:
            if isinstance(ref, dict):
                sid = ref.get("sender") or ref.get("segmentId") or ref.get("id")
                if sid:
                    segment_ids.add(sid)
            elif ref:
                segment_ids.add(ref)

        # Refund-before-departure rule: no departure of refunded segments before now.
        seg_ids_of_interest = segment_ids or set(
            t.segmentRef for t in order.tickets)
        if seg_ids_of_interest:
            any_departed = False
            for it in offer.itineraries:
                for seg in it.segments:
                    if not segment_ids or seg.id in segment_ids:
                        dep = self._parse_seg_date(seg)
                        if dep and dep < now:
                            any_departed = True
                            break
                if any_departed:
                    break
            if any_departed:
                return _error(400, 39153, "Past departure cutoff",
                              "Refunds must be requested before the first departure.")

        refund_charge = offer.refundInfo.get("refundCharge", 0)
        refund_val = round(max(order.totalAmount.total - refund_charge, 0.0), 2)

        rid = self._next_refund_id()
        submitted = now.isoformat()
        decision_due = (now + timedelta(
            minutes=self.config.profile.policy_windows.decision_window_minutes)).isoformat()

        per_ticket = [RefundTicketDetail(ticketNumber=t.ticketNumber, status="PENDING")
                      for t in order.tickets]
        refund = Refund(
            id=rid, type="refund-response", orderId=orderId,
            refundAmount=Price(currency=CURRENCY, total=refund_val),
            refundStatus="PENDING",
            refundDate=submitted,
            paymentRefund={"amount": refund_val, "currency": CURRENCY,
                           "refundMethod": "CREDIT_CARD"},
            voucherRefund={},
            validity={},
            refunds=per_ticket,
            submittedAt=submitted,
            decisionDueAt=decision_due,
        )
        self.config.refunds[rid] = refund
        self._log("refund_created", "refund", rid, orderId)
        return {"data": refund.model_dump()}

    # ---------- 18. get_refund ----------

    @tool
    def get_refund(self, refundId: str) -> dict:
        """Fetch a refund by id.

        Args:
            refundId: Refund id from create_refund/list_refunds.

        Returns:
            Dictionary with the refund under "data".
        """
        refund = self.config.refunds.get(refundId)
        if refund is None:
            return _error(404, 38197, "Resource not found", "No such refund.")
        return {"data": refund.model_dump(), "meta": {"count": 1}}

    # ---------- 19. list_refunds ----------

    @tool
    def list_refunds(self, orderId: Optional[str] = None, status: Optional[str] = None,
                     from_: Optional[str] = None, to: Optional[str] = None,
                     limit: int = 10) -> dict:
        """List the refund ledger with derived decision deadlines.

        Args:
            orderId: Filter by order id.
            status: Refund status filter.
            from_: Submitted-after ISO datetime.
            to: Submitted-before ISO datetime.
            limit: Page size.

        Returns:
            Dictionary with refunds under "data".
        """
        if status and status not in {"PENDING", "ACCEPTED", "REFUNDED", "REJECTED",
                                     "CANCELLED", "EXPIRED"}:
            return _error(400, 32171, "Invalid input data", f"Unknown refund status '{status}'.")
        refunds = list(self.config.refunds.values())
        if orderId:
            refunds = [r for r in refunds if r.orderId == orderId]
        if status:
            refunds = [r for r in refunds if r.refundStatus == status]
        if from_:
            try:
                f = _parse_dt(from_)
            except Exception:
                return _error(400, 32171, "Invalid input data", "Invalid from_ date.")
            refunds = [r for r in refunds if _parse_dt(r.submittedAt) >= f]
        if to:
            try:
                t = _parse_dt(to)
            except Exception:
                return _error(400, 32171, "Invalid input data", "Invalid to date.")
            refunds = [r for r in refunds if _parse_dt(r.submittedAt) <= t]
        refunds.sort(key=lambda r: r.submittedAt)
        page = refunds[:max(limit, 0)]
        return {"data": [r.model_dump() for r in page],
                "meta": {"count": len(page), "links": {"self": "https://test.api.amadeus.com/v3/rail/refunds"}}}

    # ---------- 20. list_deadlines ----------

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_minutes: Optional[int] = None,
                       include_overdue: bool = True) -> dict:
        """List the derived obligation inventory against simulated_today.

        Args:
            kind: Deadline kind filter.
            subject_id: Subject id filter.
            horizon_minutes: Only deadlines due within this many minutes.
            include_overdue: Whether to include overdue deadlines.

        Returns:
            Dictionary with deadlines under "data".
        """
        allowed = {"OFFER_EXPIRY", "PENDING_PAYMENT", "TICKET_COLLECT", "REFUND_CUTOFF",
                   "ANCILLARY_CUTOFF", "REFUND_DECISION"}
        if kind and kind not in allowed:
            return _error(400, 32171, "Invalid input data", f"Unknown deadline kind '{kind}'.")
        now = self._now()
        deadlines = self._all_deadlines()
        out = []
        for d in deadlines:
            if kind and d.kind != kind:
                continue
            if subject_id and d.subject_id != subject_id:
                continue
            if not include_overdue and d.status == "OVERDUE":
                continue
            if horizon_minutes is not None and d.minutes_remaining > horizon_minutes:
                continue
            out.append(d)
        out.sort(key=lambda d: _parse_dt(d.due_at) if d.due_at else datetime.max)
        return {"data": [d.model_dump() for d in out], "meta": {"count": len(out)}}

    # ---------- 21. check_compliance ----------

    @tool
    def check_compliance(self, as_of_date: Optional[str] = None,
                         horizon_minutes: Optional[int] = None,
                         orderId: Optional[str] = None) -> dict:
        """Audit an order or the whole desk for compliance violations.

        Args:
            as_of_date: Audit as-of datetime (defaults to simulated_today).
            horizon_minutes: Look-ahead horizon in minutes.
            orderId: Audit a single order (all when omitted).

        Returns:
            Dictionary with compliance findings under "data".
        """
        if as_of_date:
            try:
                as_of = _parse_dt(as_of_date)
            except Exception:
                return _error(400, 32171, "Invalid input data",
                              f"Invalid as_of_date '{as_of_date}'.")
        else:
            as_of = self._now()
        findings = []
        orders = list(self.config.orders.values())
        if orderId:
            if orderId not in self.config.orders:
                return _error(404, 38197, "Resource not found", "No such order.")
            orders = [self.config.orders[orderId]]

        for o in orders:
            offer = self.config.offers.get(o.offerId)

            # 1. Expired offer booked
            if offer is not None and offer.createdAt:
                if as_of >= _parse_dt(offer.expiresAt) and offer.booked:
                    findings.append({
                        "orderId": o.id, "status": "VIOLATION",
                        "deadlineKind": "OFFER_EXPIRY",
                        "detail": f"Offer {o.offerId} was already expired when booked."})

            # 2. PENDING order past due
            if o.status == "PENDING":
                due = _parse_dt(_add_minutes(o.createdAt,
                                             self.config.profile.policy_windows.pending_payment_minutes))
                if as_of > due:
                    findings.append({
                        "orderId": o.id, "status": "VIOLATION",
                        "deadlineKind": "PENDING_PAYMENT",
                        "detail": "PENDING order past its payment deadline; carrier may release seats."})

            # 3. CONFIRMED with zero tickets
            if o.status == "CONFIRMED" and not o.tickets:
                findings.append({
                    "orderId": o.id, "status": "VIOLATION",
                    "deadlineKind": "TICKET_COLLECT",
                    "detail": "CONFIRMED order has zero issued tickets."})

            # 4. STATION_COLLECTION / MAIL_COLLECTION uncollected
            for t in o.tickets:
                if t.collectBy and not t.collected and as_of > _parse_dt(t.collectBy):
                    findings.append({
                        "orderId": o.id, "status": "VIOLATION",
                        "deadlineKind": "TICKET_COLLECT",
                        "detail": f"Ticket {t.ticketNumber} uncollected by its collect deadline."})

            # 5. Refund after departure
            for r in self.config.refunds.values():
                if r.orderId == o.id and offer is not None:
                    first = self._first_departure(offer)
                    if first and _parse_dt(r.submittedAt) > first:
                        findings.append({
                            "orderId": o.id, "status": "VIOLATION",
                            "deadlineKind": "REFUND_CUTOFF",
                            "detail": f"Refund {r.id} submitted after departure."})

        # Warnings from open deadlines within horizon
        if horizon_minutes is not None:
            now = self._now()
            for d in self._all_deadlines():
                if d.status == "OPEN" and d.kind in ("PENDING_PAYMENT", "TICKET_COLLECT",
                                                     "ANCILLARY_CUTOFF", "REFUND_DECISION",
                                                     "OFFER_EXPIRY"):
                    if d.minutes_remaining <= horizon_minutes:
                        findings.append({
                            "orderId": d.subject_id, "status": "WARNING",
                            "deadlineKind": d.kind,
                            "detail": d.obligation})

        # OK entries for audited orders with no violations
        orders_with_findings = {f["orderId"] for f in findings}
        for o in orders:
            if o.id not in orders_with_findings:
                findings.append({
                    "orderId": o.id, "status": "OK", "deadlineKind": None,
                    "detail": "No compliance violations found."})

        findings.sort(key=lambda f: (f["status"] != "VIOLATION", f["orderId"]))
        return {"data": findings, "meta": {"count": len(findings)}}

    @tool
    def advance_desk_time(self, days: int = 0, hours: int = 0, minutes: int = 0) -> dict:
        """Advance the desk clock and apply time-driven transitions (refund expiry).

        Args:
            days: Full days to advance.
            hours: Hours to advance.
            minutes: Minutes to advance.

        Returns:
            Dictionary with the new simulated_today and any newly expired refunds.
        """
        delta = timedelta(days=days, hours=hours, minutes=minutes)
        if delta.total_seconds() <= 0:
            return _error(400, 32171, "Invalid input data", "advance must be positive.")
        new_now = self._now() + delta
        iso = new_now.isoformat()
        self.config.current_time = iso
        self.config.profile.simulated_today = iso
        expired = []
        for rid, refund in self.config.refunds.items():
            if refund.refundStatus == "PENDING" and new_now >= _parse_dt(refund.decisionDueAt):
                refund.refundStatus = "EXPIRED"
                self.config.refunds[rid] = refund
                expired.append(rid)
                self._log("refund_expired", "refund", rid, refund.orderId)
        self._log("clock_advanced", "", "", iso)
        return {"data": {"simulated_today": iso, "expired_refunds": expired}}

    @tool
    def decide_refund(self, refundId: str, decision: str) -> dict:
        """Adjudicate a PENDING refund as ACCEPTED or REJECTED.

        Args:
            refundId: PENDING refund id.
            decision: ACCEPT (approve) or REJECT (decline).

        Returns:
            Dictionary with the updated refund.
        """
        if decision not in {"ACCEPT", "REJECT"}:
            return _error(400, 32171, "Invalid input data",
                          "decision must be ACCEPT or REJECT.")
        refund = self.config.refunds.get(refundId)
        if refund is None:
            return _error(404, 38197, "Resource not found", "No such refund.")
        if refund.refundStatus != "PENDING":
            return _error(400, 1093, "Contradiction",
                          f"Refund is not PENDING (status={refund.refundStatus}).")
        refund.refundStatus = "ACCEPTED" if decision == "ACCEPT" else "REJECTED"
        self.config.refunds[refundId] = refund
        self._log("refund_adjudicated", "refund", refundId, refund.orderId)
        return {"data": refund.model_dump()}


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

def _parse_dt(s: str) -> datetime:
    """Parse an ISO datetime string, ensuring timezone-aware."""
    if not s:
        raise ValueError("empty datetime")
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        try:
            dt = datetime.fromisoformat(s)
        except Exception:
            raise ValueError(f"bad datetime {s}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=__import__("datetime").timezone.utc)
    return dt


def _add_minutes(iso: str, minutes: int) -> str:
    return (_parse_dt(iso) + timedelta(minutes=minutes)).isoformat()


def _error(status: int, code: int, title: str, detail: str) -> dict:
    return {"errors": [{"status": status, "code": code, "title": title, "detail": detail}]}


def _category_name(code: str) -> str:
    for c in PASSENGER_CATEGORIES:
        if c["code"] == code:
            return c["name"]
    return code


def _build_itinerary(frm: str, to_: str, dep: datetime, arr: datetime) -> Itinerary:
    """Build a single-leg itinerary object from station codes and datetimes."""
    dep_iso = dep.isoformat()
    arr_iso = arr.isoformat()
    seg = Segment(
        train=SegmentTrain(id="S1", carrierCompanyCode="2C", carrierCompanyName="SNCF",
                           number="9168", type="TGV", name="Thalys"),
        cabin={"bed": False, "compartment": False, "restaurant": True},
        operatingCompany={"code": "2C", "name": "SNCF"},
        marketingCompany={"code": "2C", "name": "SNCF"},
        terminal={"departure": "1", "arrival": "2"},
        stopOvers=[],
        duration="PT3H10M",
        departure={"location": frm, "date": dep_iso},
        arrival={"location": to_, "date": arr_iso},
        id="S1",
    )
    return Itinerary(
        departure={"location": frm, "date": dep_iso},
        arrival={"location": to_, "date": arr_iso},
        duration="PT3H10M",
        segments=[seg],
    )


def _valid_card(payment: dict) -> bool:
    """Basic card validation: presence of number/expiry/cvc/name."""
    if not payment:
        return False
    n = str(payment.get("number", "")).replace(" ", "")
    if not n or len(n) < 8:
        return False
    expiry = str(payment.get("expiry", ""))
    if expiry:
        try:
            mm, yy = expiry.split("/")
            mm = int(mm); yy = int(yy)
            if not (1 <= mm <= 12):
                return False
        except Exception:
            return False
    if not str(payment.get("name", "")):
        return False
    return True


TOOL_CLASS = RailTravelBookingFulfillmentDesk